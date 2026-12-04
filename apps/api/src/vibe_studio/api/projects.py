from __future__ import annotations

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks, operations
from vibe_studio.api.deps import DB, User
from vibe_studio.api.pagination import paginate
from vibe_studio.api.schemas import ProjectCreate, ProjectUpdate
from vibe_studio.api.serializers import activity_out, operation_out, project_out
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Activity, Operation, Project
from vibe_studio.errors import not_found, validation_error
from vibe_studio.journey.machine import get_machine
from vibe_studio.journey.view import build_journey
from vibe_studio.services import projects as svc
from vibe_studio.services.access import get_project, memberships, require

router = APIRouter(tags=["projects"])

LIMIT = Query(50, ge=1, le=200)


def _accepted(body: dict, op_id: str) -> JSONResponse:
    return JSONResponse(body, status_code=202, headers={"Location": f"/api/operations/{op_id}"})


@router.get("/projects", operation_id="listProjects")
def list_projects(areaId: str | None = None, state: str | None = None, cursor: str | None = None,
                  limit: int = LIMIT, repo: str | None = Query(None, pattern=r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$"),
                  user: CurrentUser = User, db: Session = DB) -> dict:
    mine = memberships(db, user)
    if state is not None and state not in get_machine().states:
        raise validation_error("Estado desconhecido", "state")
    area_ids = set(mine)
    if areaId is not None:
        area_ids &= {areaId}
    if not area_ids:
        return {"items": [], "nextCursor": None}
    stmt = select(Project).where(Project.area_id.in_(area_ids), Project.archived_at.is_(None))
    if state:
        stmt = stmt.where(Project.state == state)
    if repo:  # filtro exato owner/name (script de credenciais da TI, C5b); GitHub não diferencia maiúsculas
        from sqlalchemy import func

        owner, name = repo.split("/", 1)
        stmt = stmt.where(func.lower(Project.repo_owner) == owner.lower(), func.lower(Project.repo_name) == name.lower())
    rows, nxt = paginate(db, stmt, Project.id, cursor=cursor, limit=limit)
    return {"items": [project_out(db, p, mine[p.area_id], user.email) for p in rows], "nextCursor": nxt}


@router.post("/projects", operation_id="createProject", status_code=202)
def create_project(body: ProjectCreate, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, op = svc.create_project(db, user, area_id=body.area_id, name=body.name, slug=body.slug,
                               description=body.description, template_id=body.template_id,
                               options=body.options, repo_visibility=body.repo_visibility)
    db.commit()
    operations.schedule(op.id)
    roles = memberships(db, user).get(p.area_id, set())
    return _accepted({"project": project_out(db, p, roles, user.email), "operation": operation_out(op)}, op.id)


@router.get("/projects/{projectId}", operation_id="getProject")
def get_project_route(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, roles = get_project(db, user, projectId)
    return project_out(db, p, roles, user.email)


@router.patch("/projects/{projectId}", operation_id="updateProject")
def update_project(projectId: str, body: ProjectUpdate, user: CurrentUser = User, db: Session = DB) -> dict:
    p, roles = get_project(db, user, projectId)
    require(roles, "maker", "admin", detail="Só quem constrói o app ou administra a área pode editá-lo.")
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        p.name = data["name"]
    if "description" in data:
        p.description = data["description"]
    db.commit()
    return project_out(db, p, roles, user.email)


@router.delete("/projects/{projectId}", operation_id="archiveProject", status_code=204)
def archive_project(projectId: str, user: CurrentUser = User, db: Session = DB) -> Response:
    p, roles = get_project(db, user, projectId)
    svc.archive(db, user, p, roles)
    db.commit()
    return Response(status_code=204)


@router.post("/projects/{projectId}/retry-setup", operation_id="retryProjectSetup", status_code=202)
def retry_setup(projectId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    op = svc.retry_setup(db, user, p, roles)
    db.commit()
    operations.schedule(op.id)
    return _accepted(operation_out(op), op.id)


@router.get("/projects/{projectId}/journey", operation_id="getJourney")
def journey(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, roles = get_project(db, user, projectId)
    return build_journey(db, p, roles, user.email)


@router.get("/projects/{projectId}/activity", operation_id="listActivity")
def activity(projectId: str, cursor: str | None = None, limit: int = LIMIT,
             user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    rows, nxt = paginate(db, select(Activity).where(Activity.project_id == p.id), Activity.id,
                         cursor=cursor, limit=limit)
    return {"items": [activity_out(a) for a in rows], "nextCursor": nxt}


@router.post("/projects/{projectId}/sync", operation_id="syncProject")
def sync(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, roles = get_project(db, user, projectId)
    hooks.sync_project(db, p, user.email)
    db.commit()
    return project_out(db, p, roles, user.email)


@router.get("/operations/{operationId}", operation_id="getOperation", tags=["operations"])
def get_operation(operationId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    op = db.get(Operation, operationId)
    if op is None:
        raise not_found("Operação")
    if op.project_id:
        get_project(db, user, op.project_id)  # 404 se não visível
    elif op.created_by != user.email:
        raise not_found("Operação")
    return operation_out(op)
