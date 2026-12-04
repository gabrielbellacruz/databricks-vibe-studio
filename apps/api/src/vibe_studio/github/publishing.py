"""Publicar (§7.4), aprovação do negócio (§7.6) e promoção para prod.

- `start_publish`: valida ação, recusa mudanças em arquivos protegidos (409 `protected_path_changed`, C3b),
  aplica `publish_requested`, registra quem publicou (C4) e agenda a operação `publish`.
- `run_publish`: garante `release/vN` (a partir de `main`), grava a árvore completa do rascunho em `feature/vN`
  (Git Data API) com proteção contra sobrescrita (merge de 3 vias com o que a TI mudou no GitHub; 409
  `git_conflict` se o mesmo arquivo mudou dos dois lados) e abre/reutiliza o PR `feature/vN → release/vN`.
- `decide`: aprovação/reprovação com segregação de funções (403 `segregation_of_duties`; `adminOverride` só
  para admin com comentário, auditado). Aprovado → operação `promote` (PR `release/vN → main` + merge).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import operations
from vibe_studio.agent.paths import WritePolicy
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import (
    Activity,
    Approval,
    AppVersion,
    Deployment,
    Message,
    Operation,
    Project,
    PullRequest,
    Release,
)
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError, validation_error
from vibe_studio.github import gitdata
from vibe_studio.github.client import GitHubError, github
from vibe_studio.journey import machine as sm
from vibe_studio.journey.view import compute_actions
from vibe_studio.operations import OpContext
from vibe_studio.redaction import redact_text
from vibe_studio.services.versions import create_version, load_files
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)
DATA_FILE = "config/data-sources.json"


def repo_of(p: Project) -> str:
    if not (p.repo_owner and p.repo_name):
        raise ApiError(409, "invalid_transition", "Projeto sem repositório", "O repositório ainda não foi criado.")
    return f"{p.repo_owner}/{p.repo_name}"


def _gh_fail(e: GitHubError, title: str) -> ApiError:
    from vibe_studio.github.client import business_detail

    log.warning("GitHub %s: %s", e.status, e.message[:200])
    return ApiError(502 if e.status >= 500 else 409, "github_error", title, business_detail(e))


def _require_action(session: Session, user: CurrentUser, project: Project, roles: set[str], action_id: str) -> None:
    action = next((a for a in compute_actions(session, project, roles, user.email) if a.id == action_id), None)
    if action is None:
        raise sm.invalid_transition(sm.get_machine(), project, {"publish": "publish_requested"}.get(action_id, action_id))
    if not action.enabled:
        if "Disponível para" in (action.disabled_reason or ""):
            raise ApiError(403, "forbidden_role", "Sem permissão", action.disabled_reason)
        code = "operation_in_progress" if "Aguarde" in (action.disabled_reason or "") else (
            "turn_in_progress" if "assistente" in (action.disabled_reason or "") else "invalid_transition")
        raise ApiError(409, code, "Ação indisponível neste momento", action.disabled_reason)


def ensure_release(session: Session, project: Project) -> Release:
    m = sm.get_machine()
    n = project.current_release_number
    rel = sm.current_release(session, project)
    if rel is None:
        rel = Release(project_id=project.id, number=n, feature_branch=m.branch("feature", n),
                      release_branch=m.branch("release", n), state="open", publishers=[])
        session.add(rel)
        session.flush()
    return rel


def protected_changes(base: dict[str, bytes], draft: dict[str, bytes]) -> list[str]:
    """Caminhos não graváveis pelo agente que diferem entre `release/vN` e o rascunho (exceto data-sources)."""
    policy = WritePolicy.from_manifest(base.get("vibe.project.json"))
    changed = {p for p in set(base) | set(draft) if base.get(p) != draft.get(p)}
    return sorted(p for p in changed if p != DATA_FILE and not policy.can_write(p))


# --- publicar ----------------------------------------------------------------------------------------

def start_publish(session: Session, user: CurrentUser, project: Project, roles: set[str],
                  summary: str | None) -> Operation:
    _require_action(session, user, project, roles, "publish")
    full = repo_of(project)
    gh = github()
    rel_branch = sm.get_machine().branch("release", project.current_release_number)
    try:
        base_sha = gitdata.ref_sha(gh, full, rel_branch) or gitdata.ref_sha(gh, full, "main")
        draft = load_files(session, project.draft_version_id)
        base = gitdata.read_files(gh, full, base_sha, known=draft)
    except GitHubError as e:
        raise _gh_fail(e, "Não foi possível ler o repositório") from e
    blocked = protected_changes(base, draft)
    if blocked:
        raise ApiError(409, "protected_path_changed", "Há mudanças em arquivos protegidos",
                       "Arquivos de governança só mudam por revisão da equipe de tecnologia: " + ", ".join(blocked[:10]),
                       extra={"paths": blocked})
    sm.fire(session, project, "publish_requested", actor=user.email, roles=roles)
    rel = ensure_release(session, project)
    if user.email not in (rel.publishers or []):
        rel.publishers = [*(rel.publishers or []), user.email]
    return operations.start(session, kind="publish", actor=user.email, project=project,
                            params={"summary": (summary or "")[:2000], "author": user.display_name},
                            step="Salvando sua versão no repositório")


def three_way(base: dict[str, bytes], theirs: dict[str, bytes], ours: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
    """Merge por arquivo. `base` = último push da plataforma; `theirs` = branch no GitHub; `ours` = rascunho."""
    merged: dict[str, bytes] = {}
    conflicts = []
    for p in sorted(set(base) | set(theirs) | set(ours)):
        b, t, o = base.get(p), theirs.get(p), ours.get(p)
        if o == b:
            result = t
        elif t == b or t == o:
            result = o
        else:
            conflicts.append(p)
            continue
        if result is not None:
            merged[p] = result
    return merged, conflicts


def run_publish(ctx: OpContext) -> dict[str, Any]:
    gh = github()
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        rel = ensure_release(db, p)
        full = repo_of(p)
        draft_id = p.draft_version_id
        draft = load_files(db, draft_id)
        version = db.get(AppVersion, draft_id)
        n, feature, release = rel.number, rel.feature_branch, rel.release_branch
        last_pushed = rel.last_pushed_sha
        summary = ctx.params.get("summary") or version.summary or f"Versão {version.number}"
        vnum = version.number
        tables = _tables(draft)
    try:
        ctx.progress(15, "Preparando a versão para revisão")
        rsha = gitdata.ref_sha(gh, full, release)
        if rsha is None:
            ctx.progress(20, "Aguardando as verificações automáticas do modelo do app")
            _create_release_branch(gh, full, release)
            rsha = gitdata.ref_sha(gh, full, release)
        fsha = gitdata.ref_sha(gh, full, feature)
        files = draft
        if fsha and last_pushed and fsha != last_pushed:
            ctx.progress(30, "Incorporando ajustes feitos pela tecnologia")
            theirs = gitdata.read_files(gh, full, fsha, known=draft)
            base = gitdata.read_files(gh, full, last_pushed, known=draft)
            files, conflicts = three_way(base, theirs, draft)
            if conflicts:
                raise ApiError(409, "git_conflict", "A tecnologia alterou os mesmos arquivos",
                               "Os mesmos arquivos foram alterados no GitHub e aqui: " + ", ".join(conflicts[:10])
                               + ". Peça à tecnologia para combinar as mudanças.", extra={"paths": conflicts})
            with ctx.session() as db:
                pp = db.get(Project, ctx.project_id)
                v = create_version(db, pp, files, source="github_sync", created_by="github",
                                   summary="Incorporados os ajustes feitos pela tecnologia no GitHub")
                draft_id, vnum = v.id, v.number
        parent = fsha or rsha
        ctx.progress(50, "Salvando os arquivos no repositório")
        author = ctx.params.get("author") or ctx.actor
        message = (f"{summary.strip().splitlines()[0][:72] if summary.strip() else f'Versão {vnum}'}\n\n{summary.strip()}"
                   f"\n\nVibe-Studio-Version: {vnum}\nVibe-Studio-Project: {ctx.project_id}\n"
                   f"Co-authored-by: {author} <{ctx.actor}>")
        sha, _changed = gitdata.write_commit(gh, full, files, parent, message)
        if fsha is None:
            gitdata.create_branch(gh, full, feature, sha)
        elif sha != fsha:
            gitdata.update_branch(gh, full, feature, sha)
        ctx.progress(75, "Abrindo o pedido de revisão para a tecnologia")
        pr = _ensure_pr(gh, full, feature, release, f"v{n}: {summary.strip().splitlines()[0][:80] if summary.strip() else 'nova versão'}",
                        pr_body(summary, tables, vnum, n), comment=f"Nova versão enviada pelo Vibe Studio (versão {vnum}).")
    except GitHubError as e:
        raise _gh_fail(e, "Não foi possível salvar no GitHub") from e
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        rel = ensure_release(db, p)
        rel.last_pushed_sha, rel.version_id = sha, draft_id
        v = db.get(AppVersion, draft_id)
        v.commit_sha = sha
        p.published_version_id = draft_id
        upsert_pr(db, p, rel, "feature_to_release", pr)
    return {"pullRequestUrl": pr["html_url"], "pullRequestNumber": pr["number"], "commitSha": sha}


def _create_release_branch(gh: Any, full: str, release: str, timeout: float = 600, wait: float = 15) -> None:
    """Cria release/vN a partir de main. O ruleset de release/** pode exigir o check `ci` verde no commit (422
    'Reference update failed' enquanto o CI de main roda): tenta de novo com espera."""
    end = time.monotonic() + timeout
    while True:
        try:
            gitdata.create_branch(gh, full, release, gitdata.ref_sha(gh, full, "main"))
            return
        except GitHubError as e:
            if e.status != 422 or time.monotonic() > end:
                raise
            log.info("release %s ainda não pode ser criada (%s); aguardando CI de main", release, e.message[:80])
            time.sleep(wait)


def _tables(files: dict[str, bytes]) -> list[str]:
    try:
        return list(json.loads(files.get(DATA_FILE, b"{}")).get("tables") or [])
    except ValueError:
        return []


def pr_body(summary: str, tables: list[str], vnum: int, n: int) -> str:
    lines = ["## O que mudou (em linguagem de negócio)", "", summary.strip() or f"Versão {vnum} do app.", "",
             "## Dados usados", ""]
    lines += [f"- `{t}`" for t in tables] or ["- Nenhuma tabela escolhida (dados de exemplo)."]
    lines += ["", "## Checklist da revisão técnica", "",
              "- [ ] Consultas em `config/queries/` são somente leitura e usam só as tabelas listadas",
              "- [ ] Sem segredos, URLs externas ou dependências novas",
              "- [ ] Testes e CI (`ci`) verdes",
              "- [ ] Mudanças fazem sentido para o pedido do negócio", "",
              f"_Publicado pelo Databricks Vibe Studio — release v{n}, versão {vnum}._"]
    if get_settings().release_required_reviews == 0:
        lines += ["", "> **Atenção: revisão obrigatória desativada nesta instalação.**"]
    from vibe_studio.github.setup import token_mode_deviation

    deviation = token_mode_deviation(github())
    if deviation:
        lines += ["", f"> {deviation}"]
    return "\n".join(lines)


def _ensure_pr(gh: Any, full: str, head: str, base: str, title: str, body: str, comment: str | None = None) -> dict[str, Any]:
    owner = full.split("/")[0]
    open_prs = gh.get(f"/repos/{full}/pulls", params={"head": f"{owner}:{head}", "base": base, "state": "open"}) or []
    if open_prs:
        pr = open_prs[0]
        if comment:
            gh.post(f"/repos/{full}/issues/{pr['number']}/comments", {"body": comment})
        return pr
    return gh.post(f"/repos/{full}/pulls", {"title": title, "head": head, "base": base, "body": body})


def upsert_pr(db: Session, p: Project, rel: Release, kind: str, pr: dict[str, Any]) -> PullRequest:
    row = db.scalar(select(PullRequest).where(PullRequest.release_id == rel.id, PullRequest.kind == kind,
                                              PullRequest.number == pr["number"]))
    if row is None:
        row = PullRequest(project_id=p.id, release_id=rel.id, kind=kind, number=pr["number"], url=pr["html_url"],
                          head=pr["head"]["ref"], base=pr["base"]["ref"])
        db.add(row)
    row.title = pr.get("title")
    row.head_sha = (pr.get("head") or {}).get("sha") or row.head_sha
    row.state = "merged" if pr.get("merged") else ("closed" if pr.get("state") == "closed" else "open")
    row.merge_sha = pr.get("merge_commit_sha") if pr.get("merged") else row.merge_sha
    row.updated_at = utcnow()
    db.flush()
    return row


def _publish_succeeded(db: Session, p: Project | None, ctx: OpContext, result: dict[str, Any] | None) -> None:
    if p is None:
        return
    sm.fire(db, p, "publish_succeeded", actor=sm.SYSTEM, details={"pullRequestUrl": (result or {}).get("pullRequestUrl"),
                                                                   "commitSha": (result or {}).get("commitSha")})


def _publish_failed(db: Session, p: Project | None, ctx: OpContext, problem: dict[str, Any]) -> None:
    if p is None:
        return
    if sm.get_machine().accepts(p.state, "publish_failed"):
        sm.fire(db, p, "publish_failed", actor=sm.SYSTEM, details={"code": problem.get("code")})
    sm.set_error(p, problem.get("title") or "Não foi possível enviar para revisão", problem.get("detail"))


# --- aprovação do negócio e promoção -----------------------------------------------------------------

OVERRIDE_MIN_CHARS = 10  # justificativa da aprovação excepcional (auditoria)


def decide(session: Session, user: CurrentUser, project: Project, roles: set[str], *, decision: str,
           comment: str | None, admin_override: bool) -> tuple[Approval, Operation | None]:
    event = "business_approved" if decision == "approved" else "business_rejected"
    m = sm.get_machine()
    if not m.accepts(project.state, event):
        raise sm.invalid_transition(m, project, event)
    if not m.role_allows("approve" if decision == "approved" else "reject", roles):
        raise ApiError(403, "forbidden_role", "Sem permissão", "Disponível para quem aprova pelo negócio.")
    comment = (comment or "").strip() or None
    if decision == "rejected" and not comment:
        raise validation_error("Explique o que precisa ser ajustado.", "comment")
    rel = sm.current_release(session, project)
    if rel is None:
        raise ApiError(409, "invalid_transition", "Nenhuma versão em validação")
    override_used = False
    if decision == "approved" and user.email in (rel.publishers or []):
        if not admin_override:
            raise ApiError(403, "segregation_of_duties", "Quem enviou esta versão não pode aprová-la",
                           "Peça a outra pessoa que aprova pelo negócio. Administradores da área podem aprovar em "
                           "caráter excepcional com justificativa.")
        if "admin" not in roles:
            raise ApiError(403, "forbidden_role", "Sem permissão",
                           "Só administradores da área podem aprovar em caráter excepcional.")
        if len(comment or "") < OVERRIDE_MIN_CHARS:  # mesmo mínimo da UI (NowPanel); comment já vem com strip
            raise validation_error(f"Justifique a aprovação excepcional (pelo menos {OVERRIDE_MIN_CHARS} caracteres).",
                                   "comment")
        override_used = True
    elif admin_override and "admin" not in roles:
        raise ApiError(403, "forbidden_role", "Sem permissão",
                       "Só administradores da área podem aprovar em caráter excepcional.")
    comment = redact_text(comment) if comment else comment
    approval = Approval(project_id=project.id, release_id=rel.id, release_number=rel.number, decision=decision,
                        comment=comment, admin_override=override_used, approver_email=user.email)
    session.add(approval)
    session.flush()
    sm.fire(session, project, event, actor=user.email, roles=roles,
            details={"releaseNumber": rel.number, "adminOverride": override_used, "comment": comment},
            title=("Negócio aprovou a versão (aprovação excepcional por administrador)" if override_used else None))
    op = None
    if decision == "approved":
        rel.state = "approved"
        op = operations.start(session, kind="promote", actor=user.email, project=project,
                              params={"approvalId": approval.id}, step="Preparando a publicação oficial")
    else:
        session.add(Message(project_id=project.id, role="system", author="negócio",
                            content=redact_text(f"O negócio pediu ajustes na versão {rel.number}: {comment}")))
        _comment_pr(session, project, rel, f"❌ Ajustes pedidos pelo negócio ({user.email}): {comment}")
    return approval, op


def _comment_pr(db: Session, p: Project, rel: Release, text: str) -> None:
    pr = db.scalar(select(PullRequest).where(PullRequest.release_id == rel.id, PullRequest.kind == "feature_to_release")
                   .order_by(PullRequest.number.desc()).limit(1))
    if pr is None or not p.repo_name:
        return
    try:
        github().post(f"/repos/{repo_of(p)}/issues/{pr.number}/comments", {"body": text})
    except GitHubError as e:
        log.warning("comentário no PR falhou: %s", e.message[:120])


def run_promote(ctx: OpContext, merge_timeout: float = 900) -> dict[str, Any]:
    gh = github()
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        rel = sm.current_release(db, p)
        full = repo_of(p)
        approval = db.get(Approval, ctx.params.get("approvalId")) if ctx.params.get("approvalId") else None
        note = (f"✅ Aprovado pelo negócio por {approval.approver_email}"
                + (" (aprovação excepcional de administrador)" if approval and approval.admin_override else "")
                + (f": {approval.comment}" if approval and approval.comment else ".")) if approval else None
        n, release = rel.number, rel.release_branch
    try:
        if note:
            with ctx.session() as db:
                p = db.get(Project, ctx.project_id)
                _comment_pr(db, p, sm.current_release(db, p), note)
        ctx.progress(30, "Abrindo a publicação oficial")
        pr = _ensure_pr(gh, full, release, "main", f"Release v{n}",
                        f"Publicação oficial da versão {n}, aprovada pelo negócio.\n\n{note or ''}\n\n"
                        "_Aberto pelo Databricks Vibe Studio._")
        if note:
            gh.post(f"/repos/{full}/issues/{pr['number']}/comments", {"body": note})
        if getattr(gh, "is_app", False):  # C3c (b): só o App publica o status exigido no ruleset de main
            from vibe_studio.github.setup import APPROVAL_STATUS

            head = gitdata.ref_sha(gh, full, release)
            gh.post(f"/repos/{full}/statuses/{head}", {
                "state": "success", "context": APPROVAL_STATUS,
                "description": f"Aprovado pelo negócio ({approval.approver_email})"[:140] if approval else "Aprovado"})
        ctx.progress(60, "Aguardando as verificações automáticas")
        end = time.monotonic() + merge_timeout
        while True:
            try:
                res = gh.put(f"/repos/{full}/pulls/{pr['number']}/merge",
                             {"merge_method": "merge", "commit_title": f"Release v{n}"})
                break
            except GitHubError as e:
                waiting = e.status in (405, 409) and any(k in e.message.lower() for k in ("status check", "expected",
                                                                                           "pending", "in progress"))
                if not waiting or time.monotonic() > end:
                    raise
                time.sleep(10)
        pr = gh.get(f"/repos/{full}/pulls/{pr['number']}")
    except GitHubError as e:
        raise _gh_fail(e, "Não foi possível levar a versão ao ambiente oficial") from e
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        rel = sm.current_release(db, p)
        upsert_pr(db, p, rel, "release_to_main", pr)
    return {"merged": True, "mergeSha": res.get("sha") if isinstance(res, dict) else None,
            "pullRequestUrl": pr["html_url"]}


def _promote_succeeded(db: Session, p: Project | None, ctx: OpContext, result: dict[str, Any] | None) -> None:
    if p is None:
        return
    rel = sm.current_release(db, p)
    sm.fire(db, p, "release_pr_merged", actor=sm.SYSTEM, details=result)
    db.add(Deployment(project_id=p.id, environment="prod", release_number=rel.number if rel else None,
                      version_id=rel.version_id if rel else None, commit_sha=(result or {}).get("mergeSha"),
                      status="deploying", app_name=p.app_name_prod, started_at=utcnow(),
                      message="Publicando no ambiente oficial…"))


def _promote_failed(db: Session, p: Project | None, ctx: OpContext, problem: dict[str, Any]) -> None:
    if p is None:
        return
    if sm.get_machine().accepts(p.state, "promotion_failed"):
        sm.fire(db, p, "promotion_failed", actor=sm.SYSTEM, details={"code": problem.get("code")})
    sm.set_error(p, problem.get("title") or "Não foi possível publicar", problem.get("detail"))


def start_retry_promotion(session: Session, user: CurrentUser, project: Project, roles: set[str]) -> Operation:
    sm.fire(session, project, "retry_promotion", actor=user.email, roles=roles)
    return operations.start(session, kind="retry_promotion", actor=user.email, project=project,
                            step="Tentando publicar de novo")


def run_retry_promotion(ctx: OpContext) -> dict[str, Any]:
    gh = github()
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        full = repo_of(p)
        dep = db.scalar(select(Deployment).where(Deployment.project_id == p.id, Deployment.environment == "prod")
                        .order_by(Deployment.created_at.desc()).limit(1))
        run_id = dep.workflow_run_id if dep else None
    if not run_id:
        raise ApiError(409, "github_error", "Não encontramos a publicação anterior", "Fale com a equipe de tecnologia.")
    try:
        gh.post(f"/repos/{full}/actions/runs/{run_id}/rerun-failed-jobs")
    except GitHubError as e:
        raise _gh_fail(e, "Não foi possível tentar de novo") from e
    with ctx.session() as db:
        d = db.scalar(select(Deployment).where(Deployment.project_id == ctx.project_id, Deployment.environment == "prod")
                      .order_by(Deployment.created_at.desc()).limit(1))
        if d is not None:
            d.status, d.message, d.finished_at = "deploying", "Publicando no ambiente oficial (nova tentativa)…", None
    return {"rerunOf": run_id}


def _retry_failed(db: Session, p: Project | None, ctx: OpContext, problem: dict[str, Any]) -> None:
    if p is not None and sm.get_machine().accepts(p.state, "prod_deploy_failed"):
        sm.fire(db, p, "prod_deploy_failed", actor=sm.SYSTEM)
        sm.set_error(p, problem.get("title") or "Falha na publicação oficial", problem.get("detail"))


def start_retry_staging(session: Session, user: CurrentUser, project: Project, roles: set[str]) -> Operation:
    sm.fire(session, project, "retry_staging", actor=user.email, roles=roles)
    return operations.start(session, kind="retry_staging", actor=user.email, project=project,
                            step="Tentando instalar no ambiente de teste de novo")


def rerun_staging(gh: Any, db: Session, p: Project) -> int:
    """Re-executa o último run com falha de deploy-staging (mesmo sha). Retorna o id do run."""
    full = repo_of(p)
    dep = db.scalar(select(Deployment).where(Deployment.project_id == p.id, Deployment.environment == "staging")
                    .order_by(Deployment.created_at.desc()).limit(1))
    run_id = dep.workflow_run_id if dep else None
    if not run_id:
        raise ApiError(409, "github_error", "Não encontramos a instalação anterior", "Fale com a equipe de tecnologia.")
    gh.post(f"/repos/{full}/actions/runs/{run_id}/rerun-failed-jobs")
    dep.status, dep.message, dep.finished_at = "deploying", "Instalando no ambiente de teste de novo…", None
    return run_id


def run_retry_staging(ctx: OpContext) -> dict[str, Any]:
    try:
        with ctx.session() as db:
            p = db.get(Project, ctx.project_id)
            run_id = rerun_staging(github(), db, p)
    except GitHubError as e:
        raise _gh_fail(e, "Não foi possível tentar de novo") from e
    return {"rerunOf": run_id}


def _retry_staging_failed(db: Session, p: Project | None, ctx: OpContext, problem: dict[str, Any]) -> None:
    if p is not None and sm.get_machine().accepts(p.state, "staging_deploy_failed"):
        sm.fire(db, p, "staging_deploy_failed", actor=sm.SYSTEM)
        sm.set_error(p, problem.get("title") or "Falha ao instalar no ambiente de teste", problem.get("detail"))


def register_operations() -> None:
    operations.register("retry_staging", run_retry_staging, on_failure=_retry_staging_failed)
    operations.register("publish", run_publish, on_success=_publish_succeeded, on_failure=_publish_failed)
    operations.register("promote", run_promote, on_success=_promote_succeeded, on_failure=_promote_failed)
    operations.register("retry_promotion", run_retry_promotion, on_failure=_retry_failed)


def activity(db: Session, p: Project, actor: str, kind: str, title: str, details: dict | None = None) -> None:
    db.add(Activity(project_id=p.id, actor=actor, kind=kind, title=title, details=details))
