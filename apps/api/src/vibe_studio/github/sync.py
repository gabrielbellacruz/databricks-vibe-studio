"""Status Syncer (§3, §7.5–7.6): webhooks não chegam no Databricks Apps → polling.

Lê PRs, reviews, checks e workflow runs e aplica eventos na state machine com `try_fire` (idempotente).
Roda sob demanda (`POST /sync`, hook) e a cada `VS_SYNC_INTERVAL_SECONDS` para projetos aguardando o GitHub.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.db import session as dbs
from vibe_studio.db.models import Activity, Approval, Deployment, Message, Project, PullRequest, Release
from vibe_studio.db.types import utcnow
from vibe_studio.github import gitdata
from vibe_studio.github.client import GitHubError, github
from vibe_studio.github.publishing import repo_of, upsert_pr
from vibe_studio.journey import machine as sm
from vibe_studio.redaction import redact_text
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)
SYNC_STATES = ("in_tech_review", "changes_requested", "deploying_staging", "staging_failed", "promoting",
               "deploying_prod")
CREDENTIAL_MARKER = "VS_ERR_DEPLOY_CREDENTIAL"
CREDENTIAL_MESSAGE = "A TI ainda não liberou a credencial de publicação deste app"


def sync_project(session: Session, project: Project, actor: str = "github") -> None:
    if not project.repo_name or project.state == "creating_repo":
        return
    try:
        if project.state in SYNC_STATES:
            _sync(session, project)
        audit_main(session, project)
        audit_governance_switches(session, project)
        audit_workflows(session, project)
        check_deploy_credentials(session, project)
        _fill_missing_urls(session, github(), repo_of(project), project)
        ensure_protections(session, project)
    except GitHubError as e:
        log.warning("sync de %s falhou: %s %s", project.id, e.status, e.message[:120])
    _theme_fix(session, project)


_theme_checked: dict[str, float] = {}


def _theme_fix(session: Session, project: Project) -> None:
    """Correções da plataforma (services/platform_fixes.py) para projetos antigos: nova versão no rascunho."""
    import time

    from vibe_studio.services import platform_fixes

    now = time.monotonic()
    if now - _theme_checked.get(project.id, float("-inf")) < SWITCH_CHECK_SECONDS:
        return
    _theme_checked[project.id] = now
    try:
        platform_fixes.apply(session, project)
    except Exception as e:  # noqa: BLE001 - nunca derruba o sync do GitHub
        log.warning("platform_fixes de %s falhou: %s", project.id, str(e)[:120])


GOVERNANCE_TITLE = "Alteração em produção sem aprovação do negócio"


def ensure_protections(db: Session, p: Project) -> bool:
    """Repos criados antes da versão atual das proteções recebem o sync de proteção (idempotente, uma vez)."""
    from vibe_studio.github.setup import PROTECTION_VERSION, reapply_protections

    if p.state in ("creating_repo", "setup_failed") or (p.protection_version or 0) >= PROTECTION_VERSION:
        return False
    from vibe_studio.db.models import Area

    full = repo_of(p)
    evidence = reapply_protections(github(), full, db.get(Area, p.area_id))
    p.protection_version = PROTECTION_VERSION
    db.add(Activity(project_id=p.id, actor="system", kind="protection_updated",
                    title="Proteções do repositório atualizadas",
                    details={"version": PROTECTION_VERSION, **evidence}))
    log.info("proteções v%s reaplicadas em %s", PROTECTION_VERSION, full)
    return True


def check_deploy_credentials(db: Session, p: Project) -> bool:
    """C5b pendente: a TI marca cada Environment com VS_DEPLOY_CREDENTIALS=ready ao criar as policies."""
    from vibe_studio.databricks.federation import is_pending

    if not is_pending(p.deploy_identities):
        return False
    gh = github()
    full = repo_of(p)
    ids = {k: dict(v) for k, v in (p.deploy_identities or {}).items()}
    for env, ident in ids.items():
        if not ident.get("pending"):
            continue
        try:
            v = gh.get(f"/repos/{full}/environments/{env}/variables/VS_DEPLOY_CREDENTIALS")
        except GitHubError as e:
            if e.status == 404:
                continue
            raise
        if str((v or {}).get("value", "")).strip().lower() == "ready":
            ident["pending"] = False
    p.deploy_identities = ids
    if not is_pending(ids):
        details: dict[str, Any] = {"environments": sorted(ids)}
        rerun = _auto_rerun_staging(db, gh, p)
        if rerun:
            details["stagingRerun"] = rerun
        db.add(Activity(project_id=p.id, actor="github", kind="deploy_credentials_ready",
                        title="Publicação liberada pela equipe de tecnologia", details=details))
        return True
    return False


def _auto_rerun_staging(db: Session, gh: Any, p: Project) -> int | None:
    """C5b: uma única vez, re-executa o deploy-staging que falhou por falta de credencial (marcador)."""
    from vibe_studio.github.publishing import rerun_staging

    if p.state != "staging_failed":
        return None
    dep = db.scalar(select(Deployment).where(Deployment.project_id == p.id, Deployment.environment == "staging")
                    .order_by(Deployment.created_at.desc()).limit(1))
    if dep is None or dep.status != "failed" or dep.message != CREDENTIAL_MESSAGE:
        return None  # só a falha marcada; depois do re-run a mensagem muda (garante "uma vez")
    try:
        return rerun_staging(gh, db, p)
    except (GitHubError, Exception) as e:  # noqa: BLE001
        log.warning("re-run automático de staging falhou em %s: %s", p.id, str(e)[:120])
        return None


SWITCH_TITLES = {
    "is_template": "O repositório foi marcado como modelo no GitHub e as verificações obrigatórias deixam de rodar",
    "protected_paths_enforce": "A verificação de arquivos protegidos foi desligada no GitHub",
}
SWITCH_RESTORED = "Verificação obrigatória restabelecida no GitHub"
SWITCH_CHECK_SECONDS = 600  # 1–2 chamadas por projeto a cada 10 min (o sync roda a cada 30 s; limite da API)
_switch_checked: dict[str, float] = {}


def _switches_off(gh: Any, full: str) -> dict[str, bool]:
    """D2 (desafio do QA): interruptores que desligam C3b/C3c sem mexer nos rulesets."""
    from vibe_studio.settings import get_settings

    off = {"is_template": bool((gh.get(f"/repos/{full}") or {}).get("is_template"))}
    if get_settings().release_required_reviews == 0:  # só aí a plataforma liga PROTECTED_PATHS_ENFORCE (C3b)
        try:
            value = (gh.get(f"/repos/{full}/actions/variables/PROTECTED_PATHS_ENFORCE") or {}).get("value")
        except GitHubError as e:
            if e.status != 404:
                raise
            value = None
        off["protected_paths_enforce"] = str(value).strip().lower() != "true"
    return off


def audit_governance_switches(db: Session, p: Project) -> int:
    """`governance_alert` quando um repo de projeto tem `is_template=true` ou `PROTECTED_PATHS_ENFORCE≠true`.

    Um alerta por transição (desligou → alerta; religou → registro), deduplicado pelas próprias Activities,
    então reinícios não repetem o alerta. Só detecta: a TI pode ter desligado de propósito numa manutenção.
    """
    import time

    if p.state in ("creating_repo", "setup_failed"):
        return 0
    now = time.monotonic()
    if now - _switch_checked.get(p.id, float("-inf")) < SWITCH_CHECK_SECONDS:
        return 0
    _switch_checked[p.id] = now
    full = repo_of(p)
    off = _switches_off(github(), full)
    recent = db.scalars(select(Activity).where(Activity.project_id == p.id,
                                               Activity.kind.in_(("governance_alert", "protection_updated")))
                        .order_by(Activity.at.desc(), Activity.id.desc()).limit(100)).all()
    last: dict[str, bool] = {}
    for a in recent:  # mais recente primeiro
        sw = (a.details or {}).get("switch")
        if sw and sw not in last:
            last[sw] = bool((a.details or {}).get("off"))
    alerts = 0
    for sw, is_off in off.items():
        if is_off and not last.get(sw, False):
            alerts += 1
            db.add(Activity(project_id=p.id, actor="github", kind="governance_alert", title=SWITCH_TITLES[sw],
                            details={"switch": sw, "off": True, "url": f"https://github.com/{full}/settings"}))
            log.warning("governance_alert: %s desligado em %s", sw, full)
        elif not is_off and last.get(sw, False):
            db.add(Activity(project_id=p.id, actor="github", kind="protection_updated", title=SWITCH_RESTORED,
                            details={"switch": sw, "off": False}))
    return alerts


GOVERNANCE_FILES = (
    ".github/workflows/ci.yml",
    ".github/workflows/protected-paths.yml",
    ".github/workflows/promotion-source.yml",
    ".github/workflows/deploy-staging.yml",
    ".github/workflows/deploy-prod.yml",
    ".github/actions/databricks-deploy/action.yml",
)
WORKFLOWS_TITLE = "Regras de proteção desatualizadas — peça à TI para atualizar pelo fluxo normal"
WORKFLOWS_RESTORED = "Regras de proteção iguais às do modelo"
_workflow_checked: dict[str, float] = {}
_template_cache: dict[str, Any] = {}


def _governance_blobs(gh: Any, repo: str) -> dict[str, str] | None:
    """Blob SHA dos arquivos de governança em main (None se o repo/branch não existir)."""
    head = gitdata.ref_sha(gh, repo, "main")
    if not head:
        return None
    entries = gitdata.tree_entries(gh, repo, head)
    return {path: entries[path]["sha"] for path in GOVERNANCE_FILES if path in entries}


def _template_blobs(gh: Any) -> dict[str, str] | None:
    import time

    from vibe_studio.github.setup import template_repo

    tpl = template_repo()
    if not tpl:
        return None
    now = time.monotonic()
    cached = _template_cache.get(tpl)
    if cached and now - cached[0] < SWITCH_CHECK_SECONDS:
        return cached[1]
    blobs = _governance_blobs(gh, tpl)
    _template_cache[tpl] = (now, blobs)
    return blobs


def audit_workflows(db: Session, p: Project) -> int:
    """Workflows/action de governança em main iguais (blob SHA) aos do main do template (VS_TEMPLATE_REPO).

    A personalização do setup não toca em `.github/**`, então qualquer diferença é edição local ou template mais
    novo. Divergiu → `governance_alert` com os arquivos em `details.files` (de novo só se a lista mudar);
    igualou → `protection_updated`. Só detecta (o PR automático de atualização fica para a v1.1).
    """
    import time

    if p.state in ("creating_repo", "setup_failed"):
        return 0
    now = time.monotonic()
    if now - _workflow_checked.get(p.id, float("-inf")) < SWITCH_CHECK_SECONDS:
        return 0
    _workflow_checked[p.id] = now
    gh = github()
    expected = _template_blobs(gh)
    if not expected:
        return 0  # sem template configurado/legível: nada a comparar
    actual = _governance_blobs(gh, repo_of(p)) or {}
    diverged = sorted(path for path, sha in expected.items() if actual.get(path) != sha)
    last = db.scalars(select(Activity).where(Activity.project_id == p.id,
                                             Activity.kind.in_(("governance_alert", "protection_updated")))
                      .order_by(Activity.at.desc(), Activity.id.desc()).limit(100)).all()
    prev = next((a.details for a in last if (a.details or {}).get("switch") == "workflows"), None) or {}
    prev_files = sorted(prev.get("files") or []) if prev.get("off") else []
    if diverged and diverged != prev_files:
        db.add(Activity(project_id=p.id, actor="github", kind="governance_alert", title=WORKFLOWS_TITLE,
                        details={"switch": "workflows", "off": True, "files": diverged}))
        log.warning("governance_alert: workflows divergentes do template em %s: %s", repo_of(p), diverged)
        return 1
    if not diverged and prev.get("off"):
        db.add(Activity(project_id=p.id, actor="github", kind="protection_updated", title=WORKFLOWS_RESTORED,
                        details={"switch": "workflows", "off": False, "files": []}))
    return 0


def audit_main(db: Session, p: Project) -> int:
    """C3c: todo commit novo em main (1º pai) deve ser o merge de um PR release→main de release aprovada.

    Caso contrário: Activity `governance_alert` + `lastError`, sem transição de estado. Retorna nº de alertas.
    """
    if p.state == "promoting" or p.active_operation_id:
        return 0  # merge da promoção em andamento: o PR ainda não foi registrado
    gh = github()
    full = repo_of(p)
    head = gitdata.ref_sha(gh, full, "main")
    if not head or head == p.main_seen_sha:
        return 0
    if p.main_seen_sha is None:
        p.main_seen_sha = head
        return 0
    approved_releases = {a.release_id for a in db.scalars(select(Approval).where(
        Approval.project_id == p.id, Approval.decision == "approved"))}
    allowed = {pr.merge_sha for pr in db.scalars(select(PullRequest).where(
        PullRequest.project_id == p.id, PullRequest.kind == "release_to_main", PullRequest.merge_sha.is_not(None)))
        if pr.release_id in approved_releases}
    sha, alerts = head, 0
    for _ in range(50):
        if sha is None or sha == p.main_seen_sha:
            break
        commit = gitdata.commit_info(gh, full, sha)
        if sha not in allowed:
            alerts += 1
            msg = (commit.get("message") or "").splitlines()[0][:120]
            db.add(Activity(project_id=p.id, actor="github", kind="governance_alert", title=GOVERNANCE_TITLE,
                            details={"commit": sha, "message": msg,
                                     "url": f"https://github.com/{full}/commit/{sha}"}))
        parents = commit.get("parents") or []
        sha = parents[0]["sha"] if parents else None
    if alerts:
        sm.set_error(p, GOVERNANCE_TITLE, f"{alerts} alteração(ões) chegaram ao ambiente oficial sem passar pela "
                     "aprovação do negócio. Avise a equipe de tecnologia.")
        log.warning("governance_alert: %d commit(s) em main sem aprovação em %s", alerts, full)
    p.main_seen_sha = head
    return alerts


def _sync(db: Session, p: Project) -> None:
    gh = github()
    full = repo_of(p)
    rel = sm.current_release(db, p)
    if rel is None:
        return
    if p.state in ("in_tech_review", "changes_requested"):
        _sync_feature_pr(db, gh, full, p, rel)
    if p.state in ("deploying_staging", "staging_failed"):  # staging_failed: re-run verde após a TI liberar
        _sync_deploy(db, gh, full, p, rel, "staging")
    if p.state == "promoting":
        pr = _latest_pr(db, rel, "release_to_main")
        if pr is not None:
            data = gh.get(f"/repos/{full}/pulls/{pr.number}")
            upsert_pr(db, p, rel, "release_to_main", data)
            if data.get("merged") and not p.active_operation_id:
                sm.try_fire(db, p, "release_pr_merged", actor="github")
    if p.state == "deploying_prod":
        _sync_deploy(db, gh, full, p, rel, "prod")


def _fill_missing_urls(db: Session, gh: Any, full: str, p: Project) -> None:
    """Deploys prontos sem URL (ex.: prod em outro workspace antes desta correção) ganham a URL no próximo sync."""
    for env in ("staging", "prod"):
        dep = db.scalar(select(Deployment).where(Deployment.project_id == p.id, Deployment.environment == env)
                        .order_by(Deployment.created_at.desc()).limit(1))
        if dep is not None and dep.status == "ready" and not dep.url:
            dep.url = app_url(db, gh, full, p, env, dep.commit_sha, dep.app_name)


def _latest_pr(db: Session, rel: Release, kind: str) -> PullRequest | None:
    return db.scalar(select(PullRequest).where(PullRequest.release_id == rel.id, PullRequest.kind == kind)
                     .order_by(PullRequest.number.desc()).limit(1))


def _sync_feature_pr(db: Session, gh: Any, full: str, p: Project, rel: Release) -> None:
    pr = _latest_pr(db, rel, "feature_to_release")
    if pr is None:
        return
    data = gh.get(f"/repos/{full}/pulls/{pr.number}")
    upsert_pr(db, p, rel, "feature_to_release", data)
    reviews = gh.get(f"/repos/{full}/pulls/{pr.number}/reviews") or []
    decisive = [r for r in reviews if r.get("state") in ("APPROVED", "CHANGES_REQUESTED")]
    pr.reviewers = sorted({(r.get("user") or {}).get("login", "") for r in reviews} - {""})
    if decisive:
        last = decisive[-1]
        pr.review_state = "approved" if last["state"] == "APPROVED" else "changes_requested"
        pr.last_review_comment = (last.get("body") or None)
    try:
        runs = (gh.get(f"/repos/{full}/commits/{data['head']['sha']}/check-runs") or {}).get("check_runs") or []
        ci = [r for r in runs if r.get("name") == "ci"]
        pr.checks_state = "none" if not ci else (
            "success" if ci[-1].get("conclusion") == "success" else
            "failure" if ci[-1].get("conclusion") in ("failure", "cancelled", "timed_out") else "pending")
    except GitHubError:
        pass
    if data.get("merged"):
        if sm.try_fire(db, p, "feature_pr_merged", actor="github", details={"pullRequest": pr.number}):
            rel.state = "in_staging"
            db.add(Deployment(project_id=p.id, environment="staging", release_number=rel.number,
                              version_id=rel.version_id, commit_sha=data.get("merge_commit_sha"), status="deploying",
                              app_name=p.app_name_staging, started_at=utcnow(),
                              message="Instalando no ambiente de teste…"))
        return
    if data.get("state") == "closed":
        sm.try_fire(db, p, "feature_pr_closed", actor="github", details={"pullRequest": pr.number})
        return
    if decisive and decisive[-1]["state"] == "CHANGES_REQUESTED" and decisive[-1].get("id") != pr.last_review_id:
        pr.last_review_id = decisive[-1].get("id")
        if sm.try_fire(db, p, "review_changes_requested", actor="github", details={"pullRequest": pr.number}):
            who = (decisive[-1].get("user") or {}).get("login", "tecnologia")
            body = (decisive[-1].get("body") or "").strip() or "(sem comentário)"
            db.add(Message(project_id=p.id, role="system", author=f"revisão técnica ({who})",
                           content=redact_text(f"A tecnologia pediu ajustes na revisão: {body}")))


def _sync_deploy(db: Session, gh: Any, full: str, p: Project, rel: Release, env: str) -> None:
    kind = "feature_to_release" if env == "staging" else "release_to_main"
    pr = _latest_pr(db, rel, kind)
    sha = pr.merge_sha if pr else None
    if not sha:
        return
    workflow = "deploy-staging.yml" if env == "staging" else "deploy-prod.yml"
    runs = (gh.get(f"/repos/{full}/actions/workflows/{workflow}/runs", params={"head_sha": sha}) or {}) \
        .get("workflow_runs") or []
    dep = db.scalar(select(Deployment).where(Deployment.project_id == p.id, Deployment.environment == env)
                    .order_by(Deployment.created_at.desc()).limit(1))
    if dep is None:
        dep = Deployment(project_id=p.id, environment=env, release_number=rel.number, version_id=rel.version_id,
                         commit_sha=sha, status="deploying", app_name=p.app_name_staging if env == "staging" else p.app_name_prod)
        db.add(dep)
    if not runs:
        return
    run = runs[0]
    dep.workflow_run_url, dep.workflow_run_id = run.get("html_url"), run.get("id")
    if run.get("status") != "completed":
        if p.state != "staging_failed":
            dep.status, dep.message = "deploying", "Instalando…" if env == "staging" else "Publicando no ambiente oficial…"
        return
    dep.finished_at = utcnow()
    if run.get("conclusion") == "success":
        dep.status, dep.url = "ready", dep.url or app_url(db, gh, full, p, env, sha, dep.app_name)
        if env == "staging":
            dep.message = "Disponível no ambiente de teste"
            sm.try_fire(db, p, "staging_deployed", actor="github", details={"workflowRun": run.get("html_url")})
        else:
            dep.message = "No ar no ambiente oficial"
            if not gitdata.tag_exists(gh, full, f"v{rel.number}"):
                log.warning("tag v%s ainda não existe em %s (o deploy-prod a cria)", rel.number, full)
            sm.try_fire(db, p, "prod_deployed", actor="github", details={"workflowRun": run.get("html_url")})
    else:
        dep.status = "failed"
        credential = _credential_missing(gh, full, run)
        where = "no ambiente de teste" if env == "staging" else "no ambiente oficial"
        dep.message = CREDENTIAL_MESSAGE if credential else \
            f"A instalação {where} falhou. Veja os detalhes técnicos no link da execução."
        event = "staging_deploy_failed" if env == "staging" else "prod_deploy_failed"
        if sm.try_fire(db, p, event, actor="github", details={"workflowRun": run.get("html_url"),
                                                              "credentialPending": credential}):
            if credential:
                sm.set_error(p, CREDENTIAL_MESSAGE, "Quando a equipe de tecnologia liberar, a instalação será refeita.")
            else:
                sm.set_error(p, "Falha ao instalar no ambiente de teste" if env == "staging" else
                             "Falha na publicação oficial", f"Veja o log da execução: {run.get('html_url')}")


def _credential_missing(gh: Any, full: str, run: dict[str, Any]) -> bool:
    """O workflow marca a falha por falta de credencial (C5b) com uma anotação `VS_ERR_DEPLOY_CREDENTIAL`."""
    try:
        jobs = (gh.get(f"/repos/{full}/actions/runs/{run['id']}/jobs") or {}).get("jobs") or []
        for job in jobs:
            if job.get("conclusion") != "failure":
                continue
            for a in gh.get(f"/repos/{full}/check-runs/{job['id']}/annotations") or []:
                if CREDENTIAL_MARKER in f"{a.get('title', '')} {a.get('message', '')}":
                    return True
            # o template imprime o marcador no log do job (step "Identidade usada no deploy")
            if CREDENTIAL_MARKER in gh.text(f"/repos/{full}/actions/jobs/{job['id']}/logs"):
                return True
    except GitHubError as e:
        log.info("não foi possível ler as anotações do run %s: %s", run.get("id"), e.message[:120])
    return False


def app_url(db: Session, gh: Any, full: str, p: Project, env: str, sha: str | None,
            app_name: str | None) -> str | None:
    """BUG-L: URL do app de staging/prod, também quando está em OUTRO workspace.

    1º a URL publicada pelo workflow no deployment do GitHub (environment_url; não precisa de credencial Databricks);
    2º `apps get` no host do ambiente (workspace da plataforma ou outro via OAuth M2M do SP, com timeout curto).
    """
    if not app_name:
        return None
    if get_settings().simulate_integrations:
        return f"https://{app_name}.example.databricksapps.com"
    try:
        deps = gh.get(f"/repos/{full}/deployments", params={"environment": env, "sha": sha, "per_page": 5}) or []
        for d in deps:
            for st in gh.get(f"/repos/{full}/deployments/{d['id']}/statuses", params={"per_page": 10}) or []:
                if st.get("state") == "success" and st.get("environment_url"):
                    return st["environment_url"]
    except GitHubError as e:
        log.info("deployments do GitHub indisponíveis (%s): %s", full, e.message[:120])
    from vibe_studio.databricks.preflight import client_for_host, with_deadline
    from vibe_studio.db.models import Area

    area = db.get(Area, p.area_id)
    host = getattr(area, f"{env}_workspace_host", None) if area else None
    try:
        def lookup() -> str | None:
            if host:
                w = client_for_host(host)
            else:
                from vibe_studio.databricks.client import platform_client

                w = platform_client()
            return w.apps.get(name=app_name).url if w is not None else None

        return with_deadline(lookup)
    except Exception as e:  # noqa: BLE001
        log.info("URL do app %s indisponível: %s", app_name, str(e)[:120])
        return None


def sync_all() -> int:
    """Rodada periódica: transições dos projetos aguardando GitHub/CI e auditoria de main (C3c) de todos."""
    with dbs.session_scope() as s:
        ids = list(s.scalars(select(Project.id).where(Project.repo_name.is_not(None), Project.archived_at.is_(None))))
    n = 0
    for pid in ids:
        try:
            with dbs.session_scope() as s:
                p = s.get(Project, pid)
                before = p.state
                sync_project(s, p)
                n += int(p.state != before)
        except Exception:
            log.exception("sync do projeto %s falhou", pid)
    return n
