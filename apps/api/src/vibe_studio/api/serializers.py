"""Modelos ORM -> JSON do contrato (camelCase, datas ISO-8601 UTC)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vibe_studio.db.models import Activity, Area, AreaMember, Operation, Project
from vibe_studio.journey.machine import get_machine
from vibe_studio.journey.view import allowed_actions


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def area_out(session: Session, a: Area, my_roles: set[str]) -> dict[str, Any]:
    count = session.scalar(select(func.count()).select_from(Project)
                           .where(Project.area_id == a.id, Project.archived_at.is_(None))) or 0
    d = {"id": a.id, "name": a.name, "slug": a.slug, "description": a.description, "githubOwner": a.github_owner,
         "defaultCatalog": a.default_catalog, "defaultSchema": a.default_schema,
         "defaultWarehouseId": a.default_warehouse_id, "stagingWorkspaceHost": a.staging_workspace_host,
         "prodWorkspaceHost": a.prod_workspace_host, "stagingWarehouseId": a.staging_warehouse_id,
         "prodWarehouseId": a.prod_warehouse_id, "techReviewTeam": a.tech_review_team, "myRoles": sorted(my_roles), "projectCount": count,
         "createdBy": a.created_by, "createdAt": iso(a.created_at)}
    return {k: v for k, v in d.items() if v is not None or k == "techReviewTeam"}


def member_out(m: AreaMember) -> dict[str, Any]:
    d = {"email": m.user_email, "roles": list(m.roles or [])}
    if m.display_name:
        d["displayName"] = m.display_name
    return d


def project_out(session: Session, p: Project, roles: set[str], user_email: str) -> dict[str, Any]:
    m = get_machine()
    repo = None
    if p.repo_owner and p.repo_name:
        repo = {"owner": p.repo_owner, "name": p.repo_name, "url": p.repo_url,
                "defaultBranch": p.repo_default_branch or "main", "id": p.repo_github_id,
                "ownerId": p.repo_owner_github_id}
        repo = {k: v for k, v in repo.items() if v is not None}
    d = {
        "id": p.id, "areaId": p.area_id, "name": p.name, "slug": p.slug, "templateId": p.template_id,
        "options": p.options or {}, "state": p.state, "stage": m.stage_of(p.state),
        "allowedActions": allowed_actions(session, p, roles, user_email),
        "repo": repo,
        "appNames": {"dev": p.app_name_dev, "staging": p.app_name_staging, "prod": p.app_name_prod},
        "currentReleaseNumber": p.current_release_number, "draftVersionId": p.draft_version_id,
        "liveVersionNumber": p.live_version_number, "activeTurnId": p.active_turn_id,
        "activeOperationId": p.active_operation_id, "createdBy": p.created_by,
        "createdAt": iso(p.created_at), "updatedAt": iso(p.updated_at),
    }
    if p.description is not None:
        d["description"] = p.description
    return d


def operation_out(o: Operation) -> dict[str, Any]:
    d = {"id": o.id, "projectId": o.project_id, "kind": o.kind, "status": o.status, "progress": o.progress,
         "result": o.result, "error": o.error, "createdAt": iso(o.created_at), "finishedAt": iso(o.finished_at)}
    if o.step:
        d["step"] = o.step
    return d


def activity_out(a: Activity) -> dict[str, Any]:
    d = {"id": a.id, "at": iso(a.at), "actor": a.actor, "kind": a.kind, "title": a.title}
    if a.details:
        d["details"] = a.details
    return d
