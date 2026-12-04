"""Criação de projeto (etapa 1), retry de setup, arquivamento e a operação `create_project`."""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks, operations
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Activity, Area, Operation, Project
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError, conflict, validation_error
from vibe_studio.journey import machine as sm
from vibe_studio.operations import OpContext
from vibe_studio.services.access import require, roles_in_area
from vibe_studio.templates import DEFAULT_TEMPLATE_ID, get_template, resolve_options

log = logging.getLogger(__name__)

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,19}$")


def slugify(name: str, max_len: int = 20) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    if not s or not s[0].isalpha():
        s = "app-" + s
    s = s[:max_len].rstrip("-")
    if len(s) < 2:
        s = (s + "-app")[:max_len]
    return s


def _slug_taken(session: Session, slug: str) -> bool:
    return session.scalar(select(Project.id).where(Project.slug == slug)) is not None


def unique_slug(session: Session, base: str) -> str:
    if not _slug_taken(session, base):
        return base
    for i in range(2, 1000):
        suffix = f"-{i}"
        cand = base[: 20 - len(suffix)].rstrip("-") + suffix
        if not _slug_taken(session, cand):
            return cand
    raise conflict("slug_taken", "Nome já em uso", "Escolha outro nome para o projeto.", field="slug")


def app_names(slug: str) -> dict[str, str]:
    return {"dev": f"{slug}-dev", "staging": f"{slug}-stg", "prod": slug}


def create_project(session: Session, user: CurrentUser, *, area_id: str, name: str, slug: str | None,
                   description: str | None, template_id: str | None, options: dict[str, Any] | None,
                   repo_visibility: str | None) -> tuple[Project, Operation]:
    area = session.get(Area, area_id)
    if area is not None and area.archived_at is not None:
        area = None
    roles = roles_in_area(session, user, area_id) if area else set()
    if area is None or not roles:
        raise validation_error("Área não encontrada", "areaId")
    require(roles, "maker", "admin", detail="Só quem constrói apps (ou administra a área) pode criar projetos.")

    template = get_template(template_id or DEFAULT_TEMPLATE_ID)
    if template is None:
        raise validation_error("Modelo de app desconhecido", "templateId")
    opts = resolve_options(template, options)

    if slug:
        if not SLUG_RE.match(slug):
            raise validation_error("Use de 2 a 20 letras minúsculas, números ou hífen, começando por letra",
                                   "slug")
        if _slug_taken(session, slug):
            raise conflict("slug_taken", "Nome já em uso",
                           f"Já existe um projeto com o identificador \"{slug}\". Escolha outro.", field="slug")
    else:
        slug = unique_slug(session, slugify(name))

    from vibe_studio.settings import get_settings

    visibility = repo_visibility or get_settings().default_repo_visibility
    _precheck_github(area, visibility)
    m = sm.get_machine()
    names = app_names(slug)
    p = Project(area_id=area.id, name=name.strip(), slug=slug, description=description,
                template_id=template["id"], options=opts, repo_visibility=visibility,
                app_name_dev=names["dev"], app_name_staging=names["staging"], app_name_prod=names["prod"],
                state=m.initial_state, current_release_number=1, created_by=user.email,
                stage_completed_at={})
    session.add(p)
    session.flush()
    session.add(Activity(project_id=p.id, actor=user.email, kind="project_created",
                         title=f"Projeto \"{p.name}\" criado", details={"areaId": area.id}))
    op = operations.start(session, kind="create_project", actor=user.email, project=p,
                          step="Preparando o repositório")
    return p, op


def _precheck_github(area: Area, visibility: str) -> None:
    """R9 (síncrono): repo privado em plano free → 422 repoVisibility; org sem time de revisão → 422."""
    from vibe_studio.github.client import GitHubError
    from vibe_studio.github.setup import owner_info, precheck_visibility, review_team, warehouse_precheck

    warehouse_precheck(area)
    from vibe_studio.databricks.preflight import Unreachable, with_deadline

    try:
        with_deadline(lambda: precheck_visibility(area.github_owner, visibility))
        info = with_deadline(lambda: owner_info(area.github_owner))
    except Unreachable:
        log.warning("GitHub lento na pré-checagem de %s; o setup valida de novo", area.github_owner)
        return
    except ApiError:
        raise
    except GitHubError:
        return
    except Exception:  # noqa: BLE001 - GitHub não configurado: o setup falhará com mensagem clara
        return
    review_team(area.tech_review_team, area.github_owner, (info or {}).get("type"))


def retry_setup(session: Session, user: CurrentUser, project: Project, roles: set[str]) -> Operation:
    if project.active_operation_id:
        active = session.get(Operation, project.active_operation_id)
        if active is not None and active.status in ("pending", "running"):
            raise ApiError(409, "operation_in_progress", "Já existe uma ação em andamento",
                           "Aguarde a ação atual terminar.", extra={"operationId": active.id})
    from vibe_studio.github.setup import warehouse_precheck

    warehouse_precheck(session.get(Area, project.area_id))  # BUG-F: retry só depois de a área ser corrigida
    sm.fire(session, project, "retry_setup", actor=user.email, roles=roles)
    return operations.start(session, kind="retry_setup", actor=user.email, project=project,
                            step="Preparando o repositório")


def archive(session: Session, user: CurrentUser, project: Project, roles: set[str]) -> None:
    if not ("admin" in roles or (project.created_by == user.email and "maker" in roles)):
        raise ApiError(403, "forbidden_role", "Sem permissão",
                       "Só quem criou o projeto ou administra a área pode arquivá-lo.")
    project.archived_at = utcnow()
    session.add(Activity(project_id=project.id, actor=user.email, kind="project_archived",
                         title="Projeto arquivado"))
    hooks.on_archive(session, project)


# --- operação create_project / retry_setup ---------------------------------------------------------

def _run_setup(ctx: OpContext) -> dict[str, Any] | None:
    return hooks.setup_project(ctx)


def _setup_succeeded(session: Session, project: Project | None, ctx: OpContext,
                     result: dict[str, Any] | None) -> None:
    if project is None:
        return
    sm.fire(session, project, "repo_ready", actor=sm.SYSTEM,
            details={"repo": project.repo_url} if project.repo_url else None)
    from vibe_studio.databricks.federation import PENDING_TITLE, is_pending

    if is_pending(project.deploy_identities):
        session.add(Activity(project_id=project.id, actor=sm.SYSTEM, kind="deploy_credentials_pending",
                             title=PENDING_TITLE, details={"identities": project.deploy_identities}))
    if project.draft_version_id:  # primeira prévia (§7.1 passo 6)
        for fn in hooks.preview_hooks:
            fn(session, project, project.draft_version_id, project.created_by)
    _start_initial_turn(session, project)


def _start_initial_turn(session: Session, project: Project) -> None:
    """A ideia inicial (description) vira a primeira mensagem do chat e dispara o assistente."""
    from vibe_studio.agent.llm import llm_available
    from vibe_studio.agent.turns import start_turn
    from vibe_studio.db.models import Message
    from vibe_studio.settings import get_settings

    if not (project.description or "").strip() or not llm_available(get_settings()):
        return
    if session.scalar(select(Message.id).where(Message.project_id == project.id).limit(1)):
        return  # retry de setup: não repete a primeira mensagem
    creator = CurrentUser(email=project.created_by, display_name=project.created_by)
    try:
        start_turn(session, creator, project, set(), project.description.strip()[:8000], check_actions=False)
    except ApiError as e:
        log.warning("turn inicial não iniciado: %s", e.code)


def _schedule_initial_turn(ctx: OpContext) -> None:
    from vibe_studio.agent.turns import schedule
    from vibe_studio.db.models import Turn

    with ctx.session() as s:
        p = s.get(Project, ctx.project_id)
        turn = s.get(Turn, p.active_turn_id) if p and p.active_turn_id else None
        turn_id = turn.id if turn is not None and turn.status == "queued" else None
    if turn_id:
        schedule(turn_id)


def _setup_failed(session: Session, project: Project | None, ctx: OpContext, problem: dict[str, Any]) -> None:
    if project is None:
        return
    if sm.get_machine().accepts(project.state, "repo_failed"):
        sm.fire(session, project, "repo_failed", actor=sm.SYSTEM, details={"code": problem.get("code")})
    sm.set_error(project, problem.get("title") or "Falha ao preparar o projeto", problem.get("detail"))


def register_operations() -> None:
    for kind in ("create_project", "retry_setup"):
        operations.register(kind, _run_setup, on_success=_setup_succeeded, on_failure=_setup_failed,
                            after_commit=_schedule_initial_turn)


_IGNORED_DIRS = {"node_modules", "dist", "build", ".databricks", ".terraform", ".git", "test-results",
                 "playwright-report", ".smoke-test", ".vscode", ".idea"}
_IGNORED_FILES = {".DS_Store", ".env", ".databricks-bundle-schema.json"}


def load_template_dir(root: Path) -> dict[str, bytes]:
    """Lê um diretório de template como o git o veria (ignora node_modules, dist, .env, tfstate...)."""
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in _IGNORED_DIRS for part in rel.parts[:-1]) or not path.is_file() or path.is_symlink():
            continue
        name = rel.name
        if name in _IGNORED_FILES or name.endswith((".tsbuildinfo", ".pem")) or ".tfstate" in name \
                or (name.endswith(".tfvars") and not name.endswith(".example")):
            continue
        if rel.as_posix() == "shared/appkit-types/serving.d.ts":
            continue
        data = path.read_bytes()
        if len(data) <= 1024 * 1024:
            files[rel.as_posix()] = data
    return files
