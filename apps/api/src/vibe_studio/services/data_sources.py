"""Dados escolhidos pelo usuário (DataSource) e a seção `data` do vibe.project.json (gerida pela plataforma)."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio import hooks
from vibe_studio.api.serializers import iso
from vibe_studio.auth import CurrentUser
from vibe_studio.databricks import uc
from vibe_studio.databricks.client import user_client
from vibe_studio.db.models import Activity, Area, DataSource, Project
from vibe_studio.errors import ApiError, validation_error
from vibe_studio.journey.view import compute_actions
from vibe_studio.services.versions import create_version, load_files
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)
DATA_FILE = "config/data-sources.json"


def data_sources_out(session: Session, project: Project) -> dict[str, Any]:
    rows = session.scalars(select(DataSource).where(DataSource.project_id == project.id)
                           .order_by(DataSource.table_full_name)).all()
    wh = next((r.warehouse_id for r in rows if r.warehouse_id), None)
    if wh is None:
        area = session.get(Area, project.area_id)
        wh = (area.default_warehouse_id if area else None) or get_settings().default_warehouse_id
    return {"warehouseId": wh, "tables": [
        {"fullName": r.table_full_name, "addedBy": r.added_by, "addedAt": iso(r.added_at),
         "columns": [{"name": c.get("name"), "type": c.get("type")} for c in (r.columns_snapshot or [])]}
        for r in rows]}


def project_warehouse(session: Session, project: Project) -> str | None:
    return data_sources_out(session, project)["warehouseId"]


def _require_select_data(session: Session, user: CurrentUser, project: Project, roles: set[str]) -> None:
    action = next((a for a in compute_actions(session, project, roles, user.email) if a.id == "select_data"), None)
    if action is None:
        raise ApiError(409, "invalid_transition", "Ação indisponível neste momento",
                       "Não é possível escolher dados agora.")
    if not action.enabled:
        status, code = (403, "forbidden_role") if "Disponível para" in (action.disabled_reason or "") \
            else (409, "invalid_transition")
        raise ApiError(status, code, "Ação indisponível", action.disabled_reason)


def replace(session: Session, user: CurrentUser, project: Project, roles: set[str], *, tables: list[str],
            warehouse_id: str | None) -> dict[str, Any]:
    _require_select_data(session, user, project, roles)
    names = []
    for t in tables:
        t = t.strip()
        if not uc.FULL_NAME_RE.match(t):
            raise validation_error(f"Use o nome completo catalogo.schema.tabela: {t}", "tables")
        if t.lower() not in {n.lower() for n in names}:
            names.append(t)
    w = user_client(user)
    existing = {r.table_full_name: r for r in session.scalars(
        select(DataSource).where(DataSource.project_id == project.id))}
    if warehouse_id is None:
        warehouse_id = project_warehouse(session, project) or (uc.pick_warehouse(w) if names else None)
    snapshots: dict[str, list[dict[str, Any]]] = {}
    missing_cols = []
    for name in names:  # o usuário precisa conseguir ler cada tabela (OBO)
        info = uc.get_table(w, name)
        if not info["columns"]:  # BUG-K: resposta sem colunas (transitório/escopo): tenta de novo uma vez
            info = uc.get_table(w, name)
        full_name = info["fullName"] or name
        if not info["columns"]:
            missing_cols.append(full_name)
        snapshots[full_name] = [{"name": c["name"], "type": c["type"], "comment": c["comment"]}
                                for c in info["columns"]]
    for full, row in existing.items():
        if full not in snapshots:
            session.delete(row)
    for full, cols in snapshots.items():
        if full in existing:
            existing[full].columns_snapshot = cols
            existing[full].warehouse_id = warehouse_id
        else:
            session.add(DataSource(project_id=project.id, table_full_name=full, warehouse_id=warehouse_id,
                                   columns_snapshot=cols, added_by=user.email))
    session.flush()
    if missing_cols:
        session.add(Activity(project_id=project.id, actor="system", kind="data_schema_pending",
                             title="Não conseguimos ler as colunas de uma tabela; tentaremos de novo no próximo pedido",
                             details={"tables": missing_cols}))
    added = sorted(set(snapshots) - set(existing))
    removed = sorted(set(existing) - set(snapshots))
    if added or removed:
        session.add(Activity(project_id=project.id, actor=user.email, kind="data_selected",
                             title="Dados do app atualizados",
                             details={"added": added, "removed": removed, "warehouseId": warehouse_id}))
    version_id = sync_manifest(session, project, sorted(snapshots), warehouse_id, user.email)
    if version_id:
        for fn in hooks.preview_hooks:
            fn(session, project, version_id, user.email)
    return data_sources_out(session, project)


def sync_manifest(session: Session, project: Project, tables: list[str], warehouse_id: str | None,
                  actor: str) -> str | None:
    """Grava config/data-sources.json no rascunho (nova versão source=platform) se mudou (§9).

    O arquivo é protegido para o agente e gerido só pela plataforma; vibe.project.json não é alterado.
    """
    if not project.draft_version_id:
        return None
    files = load_files(session, project.draft_version_id)
    content = data_file_content(tables, warehouse_id)
    if files.get(DATA_FILE) == content:
        return None
    files[DATA_FILE] = content
    summary = "Dados do app atualizados: " + (", ".join(tables) if tables else "nenhuma tabela")
    v = create_version(session, project, files, source="platform", created_by=actor, summary=summary[:2000])
    return v.id


def data_file_content(tables: list[str], warehouse_id: str | None) -> bytes:
    doc = {"schemaVersion": 1, "warehouseId": warehouse_id or "", "tables": sorted(tables)}
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode()


def refresh_missing_columns(project_id: str, token: str | None) -> int:
    """BUG-K: no início de um turn, relê com o OBO de quem pediu as colunas das tabelas que ficaram vazias."""
    from vibe_studio.databricks.client import user_client_for_token
    from vibe_studio.db import session as dbs

    if not token and get_settings().auth_mode != "dev":
        return 0
    with dbs.session_scope() as s:
        rows = [r.table_full_name for r in s.scalars(select(DataSource).where(DataSource.project_id == project_id))
                if not r.columns_snapshot]
    if not rows:
        return 0
    w = user_client_for_token(token)
    fixed = {}
    for name in rows:
        try:
            info = uc.get_table(w, name)
        except Exception as e:  # noqa: BLE001 - tenta de novo no próximo turn
            log.info("colunas de %s ainda indisponíveis: %s", name, str(e)[:120])
            continue
        if info["columns"]:
            fixed[name] = [{"name": c["name"], "type": c["type"], "comment": c["comment"]} for c in info["columns"]]
    if fixed:
        with dbs.session_scope() as s:
            for r in s.scalars(select(DataSource).where(DataSource.project_id == project_id)):
                if r.table_full_name in fixed:
                    r.columns_snapshot = fixed[r.table_full_name]
    return len(fixed)


def sample_for_agent(project_id: str, full_name: str, limit: int, token: str | None) -> dict[str, Any] | None:
    """Hook do agente (T6): amostra com o token OBO de quem iniciou o turn (R4: sem token → None)."""
    from vibe_studio.databricks.client import user_client_for_token
    from vibe_studio.db import session as dbs

    if not token and get_settings().auth_mode != "dev":
        return None
    with dbs.session_scope() as s:
        p = s.get(Project, project_id)
        if p is None:
            return None
        allowed = {r.table_full_name.lower() for r in s.scalars(select(DataSource).where(DataSource.project_id == p.id))}
        if full_name.lower() not in allowed:
            return None
        warehouse = project_warehouse(s, p)
    w = user_client_for_token(token)
    return uc.sample_rows(w, full_name, uc.pick_warehouse(w, warehouse), limit=limit)
