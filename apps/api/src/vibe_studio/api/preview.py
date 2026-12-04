from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.api.deps import DB, User
from vibe_studio.api.serializers import iso
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import AppVersion, Deployment, Turn
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError, not_found
from vibe_studio.journey.view import compute_actions
from vibe_studio.preview import provisioner
from vibe_studio.services.access import get_project

router = APIRouter(tags=["preview"])


def deployment_out(session: Session, d: Deployment) -> dict:
    number = session.scalar(select(AppVersion.number).where(AppVersion.id == d.version_id)) if d.version_id else None
    return {"id": d.id, "environment": d.environment, "label": provisioner.ENV_LABELS[d.environment],
            "status": d.status, "statusLabel": provisioner.status_label(d.environment, d.status),
            "appName": d.app_name, "url": d.url, "versionId": d.version_id, "versionNumber": number,
            "releaseNumber": d.release_number, "commitSha": d.commit_sha, "workflowRunUrl": d.workflow_run_url,
            "message": d.message, "startedAt": iso(d.started_at), "finishedAt": iso(d.finished_at)}


def _latest(session: Session, project_id: str, env: str) -> Deployment | None:
    return session.scalar(select(Deployment).where(Deployment.project_id == project_id,
                                                   Deployment.environment == env)
                          .order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(1))


@router.get("/projects/{projectId}/environments", operation_id="listEnvironments")
def environments(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    names = {"dev": p.app_name_dev, "staging": p.app_name_staging, "prod": p.app_name_prod}
    items = []
    for env in ("dev", "staging", "prod"):
        d = _latest(db, p.id, env)
        if d is not None:
            items.append(deployment_out(db, d))
        else:
            rel = p.live_version_number if env == "prod" else None
            items.append({"environment": env, "label": provisioner.ENV_LABELS[env], "status": "not_deployed",
                          "statusLabel": provisioner.status_label(env, "not_deployed"), "appName": names[env],
                          "url": None, "versionId": None, "versionNumber": None, "releaseNumber": rel})
    return {"items": items}


@router.get("/projects/{projectId}/preview", operation_id="getPreview")
def get_preview(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    d = _latest(db, p.id, "dev")
    if d is None:
        raise not_found("Prévia")
    d.last_viewed_at = utcnow()
    db.commit()
    return deployment_out(db, d)


@router.post("/projects/{projectId}/preview", operation_id="refreshPreview", status_code=202)
def refresh_preview(projectId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    if p.active_turn_id:
        t = db.get(Turn, p.active_turn_id)
        if t is not None and t.status in ("queued", "running"):
            raise ApiError(409, "turn_in_progress", "O assistente ainda está trabalhando",
                           "A prévia será atualizada quando ele terminar.")
    action = next((a for a in compute_actions(db, p, roles, user.email) if a.id == "refresh_preview"), None)
    if action is None or not action.enabled:
        forbidden = action is not None and "Disponível para" in (action.disabled_reason or "")
        raise ApiError(403 if forbidden else 409, "forbidden_role" if forbidden else "invalid_transition",
                       "Ação indisponível", action.disabled_reason if action else "Não é possível atualizar a "
                       "prévia agora.")
    dep_id, _ = provisioner.request_preview(db, p, p.draft_version_id, user.email)
    db.commit()
    return JSONResponse(deployment_out(db, db.get(Deployment, dep_id)), status_code=202)
