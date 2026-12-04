"""Criação do repositório do projeto (§7.1): generate → personalização em main → proteções → v1.

Idempotente (retry_setup): reaproveita o repo `owner/slug` gerado do nosso template; não recomita a
personalização se `main` já tem o trailer `Vibe-Studio-Setup: <projectId>`; rulesets/environments/variáveis
são criados ou atualizados. Falha em proteção (ex.: plano Free + privado, R9) → erro e `setup_failed`.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from vibe_studio.errors import ApiError
from vibe_studio.github import gitdata
from vibe_studio.github.client import GitHubError, github
from vibe_studio.operations import OpContext
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)

PLACEHOLDER = "@OWNER/TECH-TEAM"
GITHUB_ACTIONS_APP_ID = 15368
# 2 = Environments sem bypass de admin + rulesets de PR sem bypass (QA BUG-A/B)
# 3 = C8 explícito: Dependabot alerts ON e security updates OFF (PRs para main ficariam presos no promotion-source)
PROTECTION_VERSION = 3
RULESET_MAIN = "vibe-studio-main"
RULESET_RELEASE = "vibe-studio-release"
RULESET_RELEASE_CREATION = "vibe-studio-release-creation"
APPROVAL_STATUS = "vibe-studio/business-approval"
FREE_PLAN_TITLE = ("Sua conta GitHub não permite proteger repositórios privados; peça à TI para usar um plano pago "
                   "ou repositórios públicos")


DEFAULT_SIM_TEMPLATE = "vibe-studio/vibe-studio-app-template"


def template_repo() -> str | None:
    s = get_settings()
    return s.template_repo or (DEFAULT_SIM_TEMPLATE if s.simulate_integrations else None)


def gh_error(e: GitHubError, title: str = "O GitHub recusou a operação") -> ApiError:
    from vibe_studio.github.client import business_detail

    log.warning("GitHub %s: %s", e.status, e.message[:200])
    return ApiError(502 if e.status >= 500 else 409, "github_error", title, business_detail(e))


# --- checagens síncronas ------------------------------------------------------------------------------

def owner_info(owner: str) -> dict[str, Any] | None:
    try:
        return github().get(f"/users/{owner}")
    except GitHubError as e:
        if e.status == 404:
            return None
        raise


def owner_plan(owner: str) -> str | None:
    """plan.name do owner, se legível pelo token/App (senão None = desconhecido)."""
    gh = github()
    info = owner_info(owner)
    try:
        if info and info.get("type") == "Organization":
            return ((gh.get(f"/orgs/{owner}") or {}).get("plan") or {}).get("name")
        if (gh.authenticated_login() or "").lower() == owner.lower():
            return ((gh.get("/user") or {}).get("plan") or {}).get("name")
    except GitHubError:
        return None
    return None


def precheck_visibility(owner: str, visibility: str) -> None:
    """R9: repo privado em plano free não tem rulesets/Environments → 422 antes de criar qualquer coisa."""
    if visibility != "private":
        return
    if owner_plan(owner) == "free":
        raise ApiError(422, "validation_error", "Dados inválidos", FREE_PLAN_TITLE,
                       errors=[{"field": "repoVisibility", "message": FREE_PLAN_TITLE}])


def review_team(area_team: str | None, owner: str, owner_type: str | None) -> str:
    team = area_team or get_settings().tech_review_team
    if team:
        return team
    if owner_type == "Organization":
        raise ApiError(422, "validation_error", "Dados inválidos",
                       "Informe o time de revisão técnica (ex.: @minha-org/time-ti) para áreas de organização.",
                       errors=[{"field": "techReviewTeam",
                                "message": "Obrigatório quando o dono no GitHub é uma organização."}])
    return f"@{owner}"


# --- operação -----------------------------------------------------------------------------------------

def setup_project(ctx: OpContext) -> dict[str, Any]:
    from vibe_studio.db.models import Area, Project
    from vibe_studio.services.versions import create_version

    s = get_settings()
    gh = github()
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        a = db.get(Area, p.area_id)
        info = {"id": p.id, "name": p.name, "slug": p.slug, "description": p.description, "options": dict(p.options),
                "visibility": p.repo_visibility, "apps": (p.app_name_dev, p.app_name_staging, p.app_name_prod),
                "owner": a.github_owner, "area_slug": a.slug, "warehouse": a.default_warehouse_id or s.default_warehouse_id,
                "team": a.tech_review_team, "staging_host": a.staging_workspace_host, "prod_host": a.prod_workspace_host,
                "staging_warehouse": a.staging_warehouse_id, "prod_warehouse": a.prod_warehouse_id}
    owner, slug = info["owner"], info["slug"]
    full = f"{owner}/{slug}"
    template = template_repo()
    if not template:
        raise ApiError(503, "github_error", "Modelo de app não configurado",
                       "Defina VS_TEMPLATE_REPO com o repositório template.")

    ctx.progress(10, "Criando o repositório a partir do modelo padrão")
    repo = _ensure_repo(gh, template, owner, slug, info)
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        p.repo_owner, p.repo_name, p.repo_url = owner, slug, repo["html_url"]
        p.repo_github_id, p.repo_owner_github_id = repo.get("id"), (repo.get("owner") or {}).get("id")
    owner_type = (repo.get("owner") or {}).get("type")
    team = review_team(info["team"], owner, owner_type)

    ctx.progress(35, "Personalizando o projeto")
    main_sha = _wait_main(gh, full)
    main_sha = _personalize(gh, full, main_sha, info, repo, team)

    ctx.progress(55, "Protegendo o repositório")
    _grant_team(gh, full, team, owner)
    identities = _federation(ctx, info, repo)
    try:
        _rulesets(gh, full)
        _environments(gh, full, info, identities)
    except GitHubError as e:
        if e.status == 403 or "upgrade" in e.message.lower():
            log.warning("GitHub %s ao proteger %s: %s", e.status, full, e.message[:200])
            raise ApiError(409, "github_plan", FREE_PLAN_TITLE,
                           "Use repositórios públicos ou um plano pago do GitHub (Team, Pro ou Enterprise).") from e
        raise gh_error(e, "Não foi possível proteger o repositório") from e
    _security(gh, full)
    _topic(gh, full)
    actions_policy(gh, full)
    _check_codeowners(gh, full)

    ctx.progress(80, "Importando a primeira versão")
    files = gitdata.read_files(gh, full, gitdata.ref_sha(gh, full, "main"))
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        p.repo_owner, p.repo_name = owner, slug
        p.repo_url, p.repo_default_branch = repo["html_url"], "main"
        p.repo_github_id = repo.get("id")
        p.repo_owner_github_id = (repo.get("owner") or {}).get("id")
        if not p.draft_version_id:
            create_version(db, p, files, source="template", created_by="system",
                           summary="Versão inicial a partir do modelo padrão", commit_sha=main_sha)
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        p.main_seen_sha = gitdata.ref_sha(gh, full, "main")
        p.protection_version = PROTECTION_VERSION
    if s.release_required_reviews == 0:
        log.warning("VS_RELEASE_REQUIRED_REVIEWS=0: revisão obrigatória desativada (somente ambiente de teste)")
    if token_mode_deviation(gh):
        log.warning("%s Repo %s.", token_mode_deviation(gh), full)
    return {"repo": repo["html_url"], "mainSha": main_sha}


def _ensure_repo(gh: Any, template: str, owner: str, slug: str, info: dict[str, Any]) -> dict[str, Any]:
    full = f"{owner}/{slug}"
    try:
        repo = gh.get(f"/repos/{full}")
    except GitHubError as e:
        if e.status != 404:
            raise gh_error(e) from e
        repo = None
    if repo is not None:
        tpl = ((repo.get("template_repository") or {}).get("full_name") or "").lower()
        if tpl != template.lower():
            detail = f"O repositório {full} já existe e não foi criado pelo Vibe Studio. Escolha outro nome."
            raise ApiError(409, "slug_taken", "Já existe um repositório com esse nome", detail,
                           errors=[{"field": "slug", "message": detail}])
        return repo  # retry: reaproveita
    body = {"owner": owner, "name": slug, "private": info["visibility"] != "public", "include_all_branches": False,
            "description": f"{info['name']} — app criado com o Databricks Vibe Studio"[:350]}
    try:
        repo = gh.post(f"/repos/{template}/generate", body)
    except GitHubError as e:
        raise gh_error(e, "Não foi possível criar o repositório") from e
    if info["visibility"] == "internal":
        repo = gh.patch(f"/repos/{full}", {"visibility": "internal"})
    return repo


def _wait_main(gh: Any, full: str, timeout: float = 90) -> str:
    end = time.monotonic() + timeout
    while True:
        try:
            sha = gitdata.ref_sha(gh, full, "main")
        except GitHubError as e:  # logo após o generate: 409 "Git Repository is empty"
            if e.status != 409:
                raise gh_error(e) from e
            sha = None
        if sha:
            return sha
        if time.monotonic() > end:
            raise ApiError(504, "github_error", "O GitHub demorou para preparar o repositório", "Tente novamente.")
        time.sleep(2)


def _personalize(gh: Any, full: str, main_sha: str, info: dict[str, Any], repo: dict[str, Any], team: str) -> str:
    trailer = f"Vibe-Studio-Setup: {info['id']}"
    head = gitdata.commit_info(gh, full, main_sha)
    if trailer in head.get("message", ""):
        return main_sha  # já personalizado (retry)
    files = gitdata.read_files(gh, full, main_sha)
    new = personalize_files(files, info, repo, team)
    sha, changed = gitdata.write_commit(gh, full, new, main_sha,
                                        f"Vibe Studio: prepara o projeto {info['name']}\n\n{trailer}")
    if changed:
        gitdata.update_branch(gh, full, "main", sha)
    return sha


def personalize_files(files: dict[str, bytes], info: dict[str, Any], repo: dict[str, Any], team: str) -> dict[str, bytes]:
    """Aplica os valores do projeto aos arquivos do template (contrato do devops, §7.1)."""
    out = dict(files)
    name, slug = info["name"], info["slug"]
    dev, stg, prd = info["apps"]
    theme = info["options"].get("style.theme", "databricks")

    def edit(path: str, fn) -> None:
        if path in out:
            out[path] = fn(out[path].decode("utf-8")).encode("utf-8")

    def manifest(text: str) -> str:
        m = json.loads(text)
        m["project"] = {"name": name, "slug": slug, "area": info["area_slug"]}
        m["apps"] = {"dev": dev, "staging": stg, "prod": prd}
        m.setdefault("style", {})["theme"] = theme
        m.pop("data", None)
        return json.dumps(m, ensure_ascii=False, indent=2) + "\n"

    edit("vibe.project.json", manifest)

    def bundle(text: str) -> str:
        text = re.sub(r"(?m)^(bundle:\n(?:[ \t]+.*\n)*?[ \t]+name:[ \t]*).*$", lambda m: m.group(1) + slug, text, count=1)
        text = re.sub(r"(?m)^([ \t]+app_slug:\n(?:[ \t]+.*\n)*?[ \t]+default:[ \t]*).*$",
                      lambda m: m.group(1) + slug, text, count=1)
        if info["warehouse"]:
            text = re.sub(r"(?m)^([ \t]+warehouse_id:\n(?:[ \t]+.*\n)*?[ \t]+default:[ \t]*).*$",
                          lambda m: m.group(1) + f"'{info['warehouse']}'", text, count=1)
        return text

    edit("databricks.yml", bundle)

    def package(text: str) -> str:
        pj = json.loads(text)
        pj["name"] = slug
        return json.dumps(pj, ensure_ascii=False, indent=2) + "\n"

    edit("package.json", package)
    safe = name.replace("\\", "\\\\").replace("'", "\\'")
    edit("client/src/App.tsx", lambda t: re.sub(r"export const NOME_DO_APP = '.*?';",
                                                lambda _: f"export const NOME_DO_APP = '{safe}';", t, count=1))
    html_name = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def index(t: str) -> str:
        t = re.sub(r"<title>.*?</title>", lambda _: f"<title>{html_name}</title>", t, count=1)
        cls = "" if theme == "databricks" else f' class="{theme}"'
        return re.sub(r'<html lang="pt-BR"[^>]*>', f'<html lang="pt-BR"{cls}>', t, count=1)

    edit("client/index.html", index)
    color = info["options"].get("style.primaryColor")
    if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        edit("client/src/theme.css", lambda t: re.sub(r"--brand-primary:\s*#[0-9a-fA-F]{6};",
                                                       f"--brand-primary: {color};", t, count=1))
    edit("CODEOWNERS", lambda t: t.replace(PLACEHOLDER, team))
    edit("README.md", lambda t: re.sub(r"(?m)^# .*$", lambda _: f"# {name}", t, count=1)
         + (f"\n{info['description']}\n" if info.get("description") else ""))
    out["config/data-sources.json"] = (json.dumps({"schemaVersion": 1, "warehouseId": info["warehouse"] or "",
                                                   "tables": []}, indent=2) + "\n").encode()
    owner = repo.get("owner") or {}
    if repo.get("id") and owner.get("id"):
        out["terraform/vibe-studio.auto.tfvars.json"] = (json.dumps({
            "github_owner": owner.get("login"), "github_repository": slug,
            "github_oidc_ids": {"owner_id": owner["id"], "repo_id": repo["id"]}}, indent=2) + "\n").encode()
    return out


def _grant_team(gh: Any, full: str, team: str, owner: str) -> None:
    name = team.lstrip("@")
    try:
        if "/" in name:
            org, slug = name.split("/", 1)
            gh.put(f"/orgs/{org}/teams/{slug}/repos/{full}", {"permission": "push"})
        elif name.lower() != owner.lower():
            gh.put(f"/repos/{full}/collaborators/{name}", {"permission": "push"})
    except GitHubError as e:
        raise gh_error(e, "Não foi possível dar acesso ao time de revisão técnica") from e


def _bypass(gh: Any, mode: str = "pull_request") -> list[dict[str, Any]]:
    """Ator de bypass da plataforma: o GitHub App; em modo token (E2E), o papel admin do repositório (desvio)."""
    if getattr(gh, "is_app", False) and getattr(gh, "app_id", None):
        return [{"actor_id": gh.app_id, "actor_type": "Integration", "bypass_mode": mode}]
    return [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": mode}]


def token_mode_deviation(gh: Any) -> str | None:
    if getattr(gh, "is_app", False):
        return None
    return ("Atenção: instalação em modo token — a criação de release/** usa o papel admin do repositório como "
            "bypass, não um GitHub App dedicado.")


def ruleset_bodies(gh: Any) -> dict[str, dict[str, Any]]:
    """C3/C3b/C3c: checks do GitHub Actions (integration_id 15368) para que status forjados não valham."""
    reviews = get_settings().release_required_reviews

    def check(ctx: str, integration: int = GITHUB_ACTIONS_APP_ID) -> dict[str, Any]:
        return {"context": ctx, "integration_id": integration}

    release_checks = [check("ci")]
    main_checks = [check("ci"), check("promotion-source")]
    if reviews == 0:
        release_checks.append(check("protected-paths"))
        main_checks.append(check("protected-paths"))
    if getattr(gh, "is_app", False) and getattr(gh, "app_id", None):
        main_checks.append(check(APPROVAL_STATUS, gh.app_id))  # só o App publica a aprovação do negócio
    common = [{"type": "deletion"}, {"type": "non_fast_forward"}]

    def status(cs: list[dict[str, Any]]) -> dict[str, Any]:
        return {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": False, "do_not_enforce_on_create": True,
            "required_status_checks": cs}}

    def pr_rule(n: int) -> dict[str, Any]:
        return {"type": "pull_request", "parameters": {
            "required_approving_review_count": n, "require_code_owner_review": True,
            "dismiss_stale_reviews_on_push": True, "require_last_push_approval": False,
            "required_review_thread_resolution": False}}

    return {
        # Sem bypass em main (QA BUG-B): o merge release→main da plataforma passa por ci + promotion-source
        # (+ protected-paths, + business-approval do App); bypass anularia o C3c.
        RULESET_MAIN: {"name": RULESET_MAIN, "target": "branch", "enforcement": "active", "bypass_actors": [],
                       "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                       "rules": common + [pr_rule(0), status(main_checks)]},
        RULESET_RELEASE: {"name": RULESET_RELEASE, "target": "branch", "enforcement": "active", "bypass_actors": [],
                          "conditions": {"ref_name": {"include": ["refs/heads/release/**"], "exclude": []}},
                          "rules": common + [pr_rule(reviews), status(release_checks)]},
        # C3c: só a plataforma cria release/vN (a partir de main, na primeira publicação)
        RULESET_RELEASE_CREATION: {"name": RULESET_RELEASE_CREATION, "target": "branch", "enforcement": "active",
                                   "bypass_actors": _bypass(gh, "always"),
                                   "conditions": {"ref_name": {"include": ["refs/heads/release/**"], "exclude": []}},
                                   "rules": [{"type": "creation"}]},
    }


def _dependabot(gh: Any, full: str) -> None:
    """C8: alertas de vulnerabilidade ligados; security updates automáticos desligados (abririam PR para main)."""
    gh.put(f"/repos/{full}/vulnerability-alerts")
    gh.delete(f"/repos/{full}/automated-security-fixes")


def _dependabot_state(gh: Any, full: str) -> dict[str, Any]:
    try:
        gh.get(f"/repos/{full}/vulnerability-alerts")  # 204 = ligado
        alerts: bool | None = True
    except GitHubError as e:
        alerts = False if e.status == 404 else None
    try:
        fixes = (gh.get(f"/repos/{full}/automated-security-fixes") or {}).get("enabled")
    except GitHubError:
        fixes = None
    return {"vulnerabilityAlerts": alerts, "automatedSecurityFixes": fixes}


ENV_VARS_SYNCED = ("DATABRICKS_HOST", "DATABRICKS_WAREHOUSE_ID")


def _env_vars(gh: Any, full: str) -> dict[str, dict[str, str | None]]:
    out: dict[str, dict[str, str | None]] = {}
    for env in ("staging", "prod"):
        out[env] = {}
        for name in ENV_VARS_SYNCED:
            try:
                out[env][name] = (gh.get(f"/repos/{full}/environments/{env}/variables/{name}") or {}).get("value")
            except GitHubError:
                out[env][name] = None
    return out


def protection_summary(gh: Any, full: str) -> dict[str, Any]:
    """Resumo auditável: bypass de cada ruleset da plataforma e can_admins_bypass de cada Environment."""
    rulesets = {}
    for r in gh.get(f"/repos/{full}/rulesets") or []:
        if str(r.get("name", "")).startswith("vibe-studio"):
            d = gh.get(f"/repos/{full}/rulesets/{r['id']}") or {}
            rulesets[r["name"]] = sorted(f"{b.get('actor_type')}:{b.get('actor_id')}:{b.get('bypass_mode')}"
                                         for b in d.get("bypass_actors") or [])
    envs = {}
    for env in ("staging", "prod"):
        try:
            envs[env] = (gh.get(f"/repos/{full}/environments/{env}") or {}).get("can_admins_bypass")
        except GitHubError:
            envs[env] = None
    return {"rulesetBypass": rulesets, "canAdminsBypass": envs, **_dependabot_state(gh, full),
            "envVars": _env_vars(gh, full)}


def reapply_protections(gh: Any, full: str, area: Any | None = None) -> dict[str, Any]:
    """Sync de proteção idempotente para repos já criados: rulesets (PR/checks sem bypass; criação separada) e
    Environments existentes com can_admins_bypass=false, preservando branch policies e variáveis.

    Retorna {"before", "after"} (resumo) como evidência."""
    before = protection_summary(gh, full)
    _rulesets(gh, full)
    try:
        _dependabot(gh, full)
    except GitHubError as e:
        log.warning("Dependabot (C8) não ajustado em %s: %s", full, e.message[:120])
    targets = env_targets(area) if area is not None else {}
    for env in ("staging", "prod"):
        gh.put(f"/repos/{full}/environments/{env}",
               {"can_admins_bypass": False,
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}})
        for name, value in (targets.get(env) or {}).items():  # host/warehouse vêm da área (PATCH /areas)
            if value:
                _set_variable(gh, f"/repos/{full}/environments/{env}/variables", name, value)
    return {"before": before, "after": protection_summary(gh, full)}


def _rulesets(gh: Any, full: str) -> None:
    existing = {r["name"]: r["id"] for r in gh.get(f"/repos/{full}/rulesets") or []}
    for name, body in ruleset_bodies(gh).items():
        if name in existing:
            gh.put(f"/repos/{full}/rulesets/{existing[name]}", body)
        else:
            gh.post(f"/repos/{full}/rulesets", body)


def _federation(ctx: OpContext, info: dict[str, Any], repo: dict[str, Any]) -> dict[str, Any]:
    """C5b: escolhe o SP de deploy por ambiente (contagem no banco) e grava no projeto (pending até a TI liberar)."""
    from vibe_studio.databricks import federation
    from vibe_studio.db.models import Project

    if not federation.enabled():
        return {}
    owner = repo.get("owner") or {}
    with ctx.session() as db:
        p = db.get(Project, ctx.project_id)
        p.deploy_identities = federation.choose(db, p.id, owner.get("login"), int(owner["id"]), repo["name"],
                                                int(repo["id"]), info["slug"], p.deploy_identities)
        return dict(p.deploy_identities)


def _environments(gh: Any, full: str, info: dict[str, Any], identities: dict[str, Any] | None = None) -> None:
    s = get_settings()
    import os

    platform_host = os.environ.get("DATABRICKS_HOST", "")
    if platform_host and not platform_host.startswith("http"):
        platform_host = "https://" + platform_host
    envs = {
        "staging": {"policy": "release/*", "host": info["staging_host"] or platform_host,
                    "client_id": ((identities or {}).get("staging") or {}).get("clientId") or s.staging_deploy_client_id},
        "prod": {"policy": "main", "host": info["prod_host"] or platform_host,
                 "client_id": ((identities or {}).get("prod") or {}).get("clientId") or s.prod_deploy_client_id},
    }
    for env, cfg in envs.items():
        # can_admins_bypass=false: senão o admin do repo roda job `environment: prod` de qualquer branch e o token
        # OIDC casa com a federation policy de prod (QA BUG-A)
        gh.put(f"/repos/{full}/environments/{env}",
               {"can_admins_bypass": False,
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}})
        names = {b["name"] for b in (gh.get(f"/repos/{full}/environments/{env}/deployment-branch-policies") or {})
                 .get("branch_policies", [])}
        if cfg["policy"] not in names:
            gh.post(f"/repos/{full}/environments/{env}/deployment-branch-policies",
                    {"name": cfg["policy"], "type": "branch"})
        app_name = info["apps"][1] if env == "staging" else info["apps"][2]
        # §7.1/§9: o deploy usa SÓ vars.DATABRICKS_WAREHOUSE_ID (sem fallback). Workspace da plataforma → warehouse
        # da área, depois VS_DEFAULT_WAREHOUSE_ID; outro workspace → Area.staging|prodWarehouseId.
        same_ws = _host(cfg["host"]) == _host(platform_host) or not platform_host
        warehouse = info["warehouse"] if same_ws else info[f"{env}_warehouse"]
        if not warehouse and s.simulate_integrations:
            warehouse = "simulated-warehouse"  # só no modo simulado (UI local sem Databricks)
        if not warehouse:
            log.warning("setup de %s sem warehouse para %s", full, env)
            raise ApiError(409, "validation_error", "A área ainda não está pronta para novos apps",
                           f"Peça ao administrador da área para configurar {ENV_NAMES[env]}. Depois, tente novamente.")
        variables = {"VS_APP_NAME": app_name, "DATABRICKS_HOST": cfg["host"], "DATABRICKS_CLIENT_ID": cfg["client_id"],
                     "DATABRICKS_WAREHOUSE_ID": warehouse}
        for k, v in variables.items():
            if v:
                _set_variable(gh, f"/repos/{full}/environments/{env}/variables", k, str(v))
    _set_variable(gh, f"/repos/{full}/actions/variables", "VS_PROJECT_ID", info["id"])  # script da TI (C5b)
    if info["options"].get("tests.e2e") is False:
        _set_variable(gh, f"/repos/{full}/actions/variables", "SMOKE_TEST", "false")
    if s.release_required_reviews == 0:  # C3b: sem review humano, o check protected-paths bloqueia de verdade
        _set_variable(gh, f"/repos/{full}/actions/variables", "PROTECTED_PATHS_ENFORCE", "true")


ENV_NAMES = {"staging": "o ambiente de teste", "prod": "o ambiente oficial"}


def env_targets(area: Any) -> dict[str, dict[str, str | None]]:
    """Estado desejado por Environment a partir da área: DATABRICKS_HOST e DATABRICKS_WAREHOUSE_ID (§7.1/§9)."""
    import os

    s = get_settings()
    platform = os.environ.get("DATABRICKS_HOST", "")
    if platform and not platform.startswith("http"):
        platform = "https://" + platform
    out: dict[str, dict[str, str | None]] = {}
    for env in ("staging", "prod"):
        host = getattr(area, f"{env}_workspace_host") or platform
        same = _host(host) == _host(platform) or not platform
        wh = (area.default_warehouse_id or s.default_warehouse_id) if same else getattr(area, f"{env}_warehouse_id")
        if not wh and s.simulate_integrations:
            wh = "simulated-warehouse"
        out[env] = {"DATABRICKS_HOST": host or None, "DATABRICKS_WAREHOUSE_ID": wh or None}
    return out


def missing_warehouses(area: Any) -> list[str]:
    """Ambientes da área sem SQL warehouse resolvível (§7.1/§9: o deploy não tem fallback).

    Workspace da plataforma → warehouse da área ou VS_DEFAULT_WAREHOUSE_ID; outro workspace → Area.<env>WarehouseId.
    """
    import os

    s = get_settings()
    if s.simulate_integrations:
        return []
    platform = os.environ.get("DATABRICKS_HOST", "")
    out = []
    for env in ("staging", "prod"):
        host = getattr(area, f"{env}_workspace_host") or platform
        same = _host(host) == _host(platform) or not platform
        wh = (area.default_warehouse_id or s.default_warehouse_id) if same else getattr(area, f"{env}_warehouse_id")
        if not wh:
            out.append(env)
    return out


def warehouse_precheck(area: Any) -> None:
    """BUG-E (QA): falta de warehouse é recusada ANTES de criar o repo (422 field=areaId), em linguagem de negócio."""
    missing = missing_warehouses(area)
    if missing:
        what = " e ".join(ENV_NAMES[e] for e in missing)
        log.warning("área %s sem warehouse para %s (defaultWarehouseId/VS_DEFAULT_WAREHOUSE_ID ou "
                    "stagingWarehouseId/prodWarehouseId)", getattr(area, "slug", "?"), ",".join(missing))
        raise ApiError(422, "validation_error", "A área ainda não está pronta para novos apps",
                       f"Peça ao administrador da área para configurar {what}.",
                       errors=[{"field": "areaId", "message": f"Peça ao administrador da área para configurar {what}."}])


def _host(h: str | None) -> str:
    return (h or "").strip().rstrip("/").removeprefix("https://").removeprefix("http://").lower()


def _set_variable(gh: Any, base: str, name: str, value: str) -> None:
    try:
        gh.post(base, {"name": name, "value": value})
    except GitHubError as e:
        if e.status != 409:
            raise
        gh.patch(f"{base}/{name}", {"name": name, "value": value})


def _security(gh: Any, full: str) -> None:
    """C8 (quando disponível no plano): secret scanning + push protection, Dependabot, aprovação de forks."""
    for fn in (
        lambda: gh.patch(f"/repos/{full}", {"security_and_analysis": {
            "secret_scanning": {"status": "enabled"}, "secret_scanning_push_protection": {"status": "enabled"}}}),
        lambda: _dependabot(gh, full),
        lambda: gh.put(f"/repos/{full}/actions/permissions/fork-pr-contributor-approval",
                       {"approval_policy": "all_external_contributors"}),
    ):
        try:
            fn()
        except GitHubError as e:
            log.warning("recurso de segurança indisponível em %s: %s", full, e.message[:120])


ACTIONS_POLICY = "vibe-studio-protected-paths"
POLICY_WORKFLOWS = [".github/workflows/protected-paths.yml", ".github/workflows/promotion-source.yml"]
ACTIONS_API_VERSION = "2026-03-10"


def actions_policy(gh: Any, full: str) -> None:
    """Desde 02/12/2026 o GitHub bloqueia `pull_request_target` em repos públicos por padrão; o check
    `protected-paths` (C3b) depende dele. Libera o evento só para `.github/workflows/protected-paths.yml`.

    Falha → setup_failed (como nos rulesets, §4.4 C3b): nunca segue sem a policy.
    """
    body = {"name": ACTIONS_POLICY, "enforcement": "active",
            "conditions": {"workflow_path": {"include": POLICY_WORKFLOWS, "exclude": []}},
            "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}]}
    try:
        existing = gh.request("GET", f"/repos/{full}/actions/policies", api_version=ACTIONS_API_VERSION) or []
        items = existing.get("policies", existing) if isinstance(existing, dict) else existing
        current = next((p for p in items if (p or {}).get("name") == ACTIONS_POLICY), None)
        if current is None:
            gh.request("POST", f"/repos/{full}/actions/policies", json=body, api_version=ACTIONS_API_VERSION)
        else:  # garante a lista de workflows atual (idempotente)
            gh.request("PUT", f"/repos/{full}/actions/policies/{current['id']}", json=body,
                       api_version=ACTIONS_API_VERSION)
    except GitHubError as e:
        log.warning("policy de Actions recusada em %s: %s %s", full, e.status, e.message[:200])
        raise ApiError(409, "github_error", "Não foi possível liberar a verificação de arquivos protegidos",
                       "O GitHub não aceitou a configuração que libera essa verificação automática. "
                       "Fale com a equipe de tecnologia.") from e


def _topic(gh: Any, full: str) -> None:
    """Topics `vibe-studio` (+ `vibe-studio-<installId>`): o reconciliador independente da TI (R11) só aceita
    federation policies que apontam para repos com esse topic. Falha → setup_failed (fail-closed)."""
    install = get_settings().installation_id
    wanted = ["vibe-studio"] + ([f"vibe-studio-{install}".lower()[:50]] if install else [])
    try:
        names = (gh.get(f"/repos/{full}/topics") or {}).get("names") or []
        missing = [t for t in wanted if t not in names]
        if missing:
            gh.put(f"/repos/{full}/topics", {"names": [*names, *missing]})
    except GitHubError as e:
        raise gh_error(e, "Não foi possível marcar o repositório da plataforma") from e


def _check_codeowners(gh: Any, full: str) -> None:
    """CODEOWNERS inválido é ignorado pelo GitHub e a exigência de code owner some: falha o setup."""
    sha = gitdata.ref_sha(gh, full, "main")
    files = gitdata.read_files(gh, full, sha)
    text = files.get("CODEOWNERS", files.get(".github/CODEOWNERS", b"")).decode("utf-8", errors="replace")
    if not text.strip() or "@OWNER/" in text:
        raise ApiError(409, "github_error", "CODEOWNERS sem dono de revisão",
                       "O arquivo CODEOWNERS não foi configurado com o time de revisão técnica.")
    try:
        errors = (gh.get(f"/repos/{full}/codeowners/errors", params={"ref": "main"}) or {}).get("errors") or []
    except GitHubError as e:
        log.warning("não foi possível validar CODEOWNERS de %s: %s", full, e.message[:120])
        return
    if errors:
        first = errors[0]
        raise ApiError(409, "github_error", "CODEOWNERS com erro",
                       f"Linha {first.get('line')}: {first.get('kind')} ({first.get('source', '')[:80]}).")
