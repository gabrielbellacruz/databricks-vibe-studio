from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.api.deps import DB, User
from vibe_studio.api.schemas import AreaCreate, AreaMembersIn, AreaUpdate
from vibe_studio.api.serializers import area_out, member_out
from vibe_studio.auth import CurrentUser
from vibe_studio.databricks.preflight import check_area_hosts, check_area_warehouses, check_warehouses_exist
from vibe_studio.db.models import Area, AreaMember, Project
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError, conflict, validation_error
from vibe_studio.services.access import get_area, memberships, require

router = APIRouter(prefix="/areas", tags=["areas"])


@router.get("", operation_id="listAreas")
def list_areas(user: CurrentUser = User, db: Session = DB) -> dict:
    mine = memberships(db, user)
    if not mine:
        return {"items": []}
    areas = db.scalars(select(Area).where(Area.id.in_(mine)).order_by(Area.name)).all()
    return {"items": [area_out(db, a, mine[a.id]) for a in areas]}


@router.post("", operation_id="createArea", status_code=201)
def create_area(body: AreaCreate, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    if not user.is_platform_admin:
        raise ApiError(403, "forbidden_role", "Sem permissão",
                       "Só administradores da plataforma podem criar áreas.")
    if db.scalar(select(Area.id).where(Area.slug == body.slug)):
        raise conflict("slug_taken", "Identificador já em uso", f"Já existe uma área \"{body.slug}\".", field="slug")
    _check_review_team(body.github_owner, body.tech_review_team)
    warnings = check_area_hosts(body.staging_workspace_host, body.prod_workspace_host)
    check_area_warehouses(body.staging_workspace_host, body.staging_warehouse_id, body.prod_workspace_host,
                          body.prod_warehouse_id)
    warnings += check_warehouses_exist([("defaultWarehouseId", None, body.default_warehouse_id),
                                        ("stagingWarehouseId", body.staging_workspace_host, body.staging_warehouse_id),
                                        ("prodWarehouseId", body.prod_workspace_host, body.prod_warehouse_id)])
    a = Area(name=body.name, slug=body.slug, description=body.description, github_owner=body.github_owner,
             default_catalog=body.default_catalog, default_schema=body.default_schema,
             default_warehouse_id=body.default_warehouse_id, staging_workspace_host=body.staging_workspace_host,
             prod_workspace_host=body.prod_workspace_host, tech_review_team=body.tech_review_team,
             staging_warehouse_id=body.staging_warehouse_id, prod_warehouse_id=body.prod_warehouse_id,
             created_by=user.email)
    db.add(a)
    db.flush()
    db.add(AreaMember(area_id=a.id, user_email=user.email, display_name=user.display_name, roles=["admin"]))
    db.commit()
    out = area_out(db, a, {"admin"})
    if warnings:  # avisos não bloqueantes para o admin (ex.: host não verificável a partir da plataforma)
        out["warnings"] = warnings
    return JSONResponse(out, status_code=201, headers={"Location": f"/api/areas/{a.id}"})


@router.get("/{areaId}", operation_id="getArea")
def get_area_route(areaId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    a, roles = get_area(db, user, areaId)
    return area_out(db, a, roles)


@router.patch("/{areaId}", operation_id="updateArea")
def update_area(areaId: str, body: AreaUpdate, user: CurrentUser = User, db: Session = DB) -> dict:
    a, roles = get_area(db, user, areaId)
    require(roles, "admin", detail="Só administradores da área podem alterá-la.")
    data = body.model_dump(exclude_unset=True)
    if "tech_review_team" in data:
        _check_review_team(a.github_owner, data["tech_review_team"])
    keys = ("staging_workspace_host", "prod_workspace_host", "staging_warehouse_id", "prod_warehouse_id")
    if any(k in data for k in keys):
        check_area_warehouses(data.get("staging_workspace_host", a.staging_workspace_host),
                              data.get("staging_warehouse_id", a.staging_warehouse_id),
                              data.get("prod_workspace_host", a.prod_workspace_host),
                              data.get("prod_warehouse_id", a.prod_warehouse_id))
    wh_warnings = check_warehouses_exist([(f, data.get(h, getattr(a, h)) if h else None, data[k]) for f, h, k in (
        ("defaultWarehouseId", None, "default_warehouse_id"),
        ("stagingWarehouseId", "staging_workspace_host", "staging_warehouse_id"),
        ("prodWarehouseId", "prod_workspace_host", "prod_warehouse_id")) if data.get(k)])
    warnings: list[dict[str, str]] = []
    if "staging_workspace_host" in data or "prod_workspace_host" in data:
        warnings = check_area_hosts(data.get("staging_workspace_host", a.staging_workspace_host),
                                    data.get("prod_workspace_host", a.prod_workspace_host))
    before = {k: getattr(a, k) for k in ("staging_workspace_host", "prod_workspace_host", "default_warehouse_id",
                                         "staging_warehouse_id", "prod_warehouse_id")}
    for field, value in data.items():
        if field == "name" and value is None:
            continue
        setattr(a, field, value)
    if any(getattr(a, k) != v for k, v in before.items()):
        # host/warehouse mudou: o Syncer reaplica DATABRICKS_HOST/WAREHOUSE_ID nos Environments dos projetos
        for p in db.scalars(select(Project).where(Project.area_id == a.id, Project.archived_at.is_(None),
                                                  Project.repo_name.is_not(None))):
            p.protection_version = 0
    db.commit()
    out = area_out(db, a, roles)
    warnings += wh_warnings
    if warnings:
        out["warnings"] = warnings
    return out


@router.get("/{areaId}/members", operation_id="listAreaMembers")
def list_members(areaId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    a, _ = get_area(db, user, areaId)
    rows = db.scalars(select(AreaMember).where(AreaMember.area_id == a.id).order_by(AreaMember.user_email)).all()
    return {"items": [member_out(m) for m in rows]}


@router.put("/{areaId}/members", operation_id="replaceAreaMembers")
def replace_members(areaId: str, body: AreaMembersIn, user: CurrentUser = User, db: Session = DB) -> dict:
    a, roles = get_area(db, user, areaId)
    require(roles, "admin", detail="Só administradores da área podem gerenciar membros.")
    wanted: dict[str, AreaMember] = {}
    for item in body.items:
        email = str(item.email).strip().lower()
        if email in wanted:
            raise validation_error(f"E-mail repetido: {email}", "items")
        wanted[email] = AreaMember(area_id=a.id, user_email=email, display_name=item.display_name,
                                   roles=sorted(set(item.roles)))
    if not any("admin" in m.roles for m in wanted.values()):
        raise validation_error("A área precisa de pelo menos um administrador.", "items")
    existing = {m.user_email: m for m in db.scalars(select(AreaMember).where(AreaMember.area_id == a.id))}
    for email, m in existing.items():
        if email not in wanted:
            db.delete(m)
    for email, m in wanted.items():
        if email in existing:
            existing[email].roles = m.roles
            existing[email].display_name = m.display_name or existing[email].display_name
        else:
            db.add(m)
    db.commit()
    rows = db.scalars(select(AreaMember).where(AreaMember.area_id == a.id).order_by(AreaMember.user_email)).all()
    return {"items": [member_out(m) for m in rows]}


def _check_review_team(owner: str, team: str | None) -> None:
    """§7.1: dono de org exige time de revisão (área ou VS_TECH_REVIEW_TEAM) → 422 field=techReviewTeam."""
    from vibe_studio.databricks.preflight import Unreachable, with_deadline
    from vibe_studio.github.client import GitHubError
    from vibe_studio.github.setup import owner_info, review_team

    try:
        info = with_deadline(lambda: owner_info(owner))
    except Unreachable:
        return  # GitHub lento: a criação do repo valida de novo
    except GitHubError:
        return  # GitHub indisponível: a criação do repo valida de novo
    except Exception:  # noqa: BLE001 - GitHub não configurado
        return
    review_team(team, owner, (info or {}).get("type"))


@router.delete("/{areaId}", operation_id="deleteArea", status_code=204)
def delete_area(areaId: str, user: CurrentUser = User, db: Session = DB):
    """Só admin da plataforma; 409 area_not_empty com projeto não arquivado. Soft delete (auditoria preservada)."""
    from fastapi import Response

    if not user.is_platform_admin:
        raise ApiError(403, "forbidden_role", "Sem permissão", "Só administradores da plataforma removem áreas.")
    a, _ = get_area(db, user, areaId)
    active = db.scalar(select(Project.id).where(Project.area_id == a.id, Project.archived_at.is_(None)).limit(1))
    if active:
        raise ApiError(409, "area_not_empty", "A área ainda tem projetos",
                       "Arquive os projetos da área antes de removê-la.")
    a.archived_at = utcnow()
    db.commit()
    return Response(status_code=204)
