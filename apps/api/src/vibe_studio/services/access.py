"""Papéis por área (§4.1) e visibilidade de áreas/projetos."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Area, AreaMember, Project
from vibe_studio.errors import forbidden_role, not_found


def roles_in_area(session: Session, user: CurrentUser, area_id: str) -> set[str]:
    m = session.get(AreaMember, (area_id, user.email))
    roles = set(m.roles or []) if m else set()
    if user.is_platform_admin:
        roles.add("admin")  # admins da plataforma administram todas as áreas
    return roles


def memberships(session: Session, user: CurrentUser) -> dict[str, set[str]]:
    active = set(session.scalars(select(Area.id).where(Area.archived_at.is_(None))).all())
    rows = session.scalars(select(AreaMember).where(AreaMember.user_email == user.email)).all()
    out = {r.area_id: set(r.roles or []) for r in rows if r.area_id in active}
    if user.is_platform_admin:
        for area_id in active:
            out.setdefault(area_id, set()).add("admin")
    return out


def get_area(session: Session, user: CurrentUser, area_id: str) -> tuple[Area, set[str]]:
    area = session.get(Area, area_id)
    if area is None or area.archived_at is not None:
        raise not_found("Área")
    roles = roles_in_area(session, user, area_id)
    if not roles:
        raise not_found("Área")  # não revela áreas de que o usuário não participa
    return area, roles


def get_project(session: Session, user: CurrentUser, project_id: str) -> tuple[Project, set[str]]:
    p = session.get(Project, project_id)
    if p is None or p.archived_at is not None:
        raise not_found("Projeto")
    roles = roles_in_area(session, user, p.area_id)
    if not roles:
        raise not_found("Projeto")
    return p, roles


def require(roles: set[str], *allowed: str, detail: str | None = None) -> None:
    if not roles & set(allowed):
        raise forbidden_role(detail or "Você não tem permissão para esta ação nesta área.")
