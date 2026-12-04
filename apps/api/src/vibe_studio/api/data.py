from __future__ import annotations

from fastapi import APIRouter, Path, Query
from pydantic import Field
from sqlalchemy.orm import Session

from vibe_studio.api.deps import DB, User
from vibe_studio.api.schemas import ApiModel
from vibe_studio.auth import CurrentUser
from vibe_studio.databricks import uc
from vibe_studio.databricks.client import user_client
from vibe_studio.services import data_sources as svc
from vibe_studio.services.access import get_project

router = APIRouter(tags=["data"])
FULL = r"^[^.]+\.[^.]+\.[^.]+$"


class DataSourcesUpdate(ApiModel):
    warehouse_id: str | None = Field(default=None, max_length=64)
    tables: list[str] = Field(max_length=20)


@router.get("/data/warehouses", operation_id="listWarehouses")
def warehouses(user: CurrentUser = User) -> dict:
    return {"items": uc.list_warehouses(user_client(user))}


@router.get("/data/catalogs", operation_id="listCatalogs")
def catalogs(user: CurrentUser = User) -> dict:
    return {"items": uc.list_catalogs(user_client(user))}


@router.get("/data/catalogs/{catalog}/schemas", operation_id="listSchemas")
def schemas(catalog: str, user: CurrentUser = User) -> dict:
    return {"items": uc.list_schemas(user_client(user), catalog)}


@router.get("/data/catalogs/{catalog}/schemas/{schema}/tables", operation_id="listTables")
def tables(catalog: str, schema: str, user: CurrentUser = User) -> dict:
    return {"items": uc.list_tables(user_client(user), catalog, schema)}


@router.get("/data/tables/{fullName}", operation_id="getTable")
def table(fullName: str = Path(pattern=FULL), sample: bool = False,
          warehouseId: str | None = Query(None, max_length=64), user: CurrentUser = User) -> dict:
    w = user_client(user)
    out = uc.get_table(w, fullName)
    out["sample"] = None
    if sample:
        out["sample"] = uc.sample_rows(w, out["fullName"], uc.pick_warehouse(w, warehouseId), limit=10)
    return out


@router.get("/projects/{projectId}/data-sources", operation_id="listDataSources")
def list_sources(projectId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    return svc.data_sources_out(db, p)


@router.put("/projects/{projectId}/data-sources", operation_id="replaceDataSources")
def replace_sources(projectId: str, body: DataSourcesUpdate, user: CurrentUser = User,
                    db: Session = DB) -> dict:
    p, roles = get_project(db, user, projectId)
    out = svc.replace(db, user, p, roles, tables=body.tables, warehouse_id=body.warehouse_id)
    db.commit()
    return out
