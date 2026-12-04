"""Unity Catalog e warehouses: navegação com a permissão do usuário e amostras de tabela (via SQL warehouse)."""

from __future__ import annotations

import re
from typing import Any

from vibe_studio.databricks.client import call
from vibe_studio.errors import ApiError, validation_error

FULL_NAME_RE = re.compile(r"^[^.\s`]+\.[^.\s`]+\.[^.\s`]+$")
SAMPLE_MAX = 20


def quote_ident(part: str) -> str:
    return "`" + part.replace("`", "``") + "`"


def quote_full_name(full_name: str) -> str:
    if not FULL_NAME_RE.match(full_name):
        raise validation_error("Use o nome completo catalogo.schema.tabela", "fullName")
    return ".".join(quote_ident(p) for p in full_name.split("."))


def list_warehouses(w: Any) -> list[dict[str, Any]]:
    out = []
    for wh in call(lambda: list(w.warehouses.list()), "os SQL warehouses"):
        out.append({"id": wh.id, "name": wh.name, "state": str(getattr(wh.state, "value", wh.state) or "UNKNOWN"),
                    "serverless": bool(wh.enable_serverless_compute)})
    return sorted(out, key=lambda x: (not x["serverless"], x["state"] != "RUNNING", x["name"].lower()))


def pick_warehouse(w: Any, preferred: str | None = None) -> str:
    """Escolha: informado → VS_DEFAULT_WAREHOUSE_ID → primeiro serverless (ligado primeiro) visível."""
    from vibe_studio.settings import get_settings

    if preferred:
        return preferred
    if get_settings().default_warehouse_id:
        return get_settings().default_warehouse_id
    whs = list_warehouses(w)
    if not whs:
        raise ApiError(409, "no_warehouse", "Nenhum SQL warehouse disponível",
                       "Peça à equipe de tecnologia acesso a um SQL warehouse.")
    return whs[0]["id"]


def list_catalogs(w: Any) -> list[dict[str, Any]]:
    cats = call(lambda: list(w.catalogs.list(include_browse=False)), "os catálogos")
    return sorted(({"name": c.name, "fullName": c.full_name or c.name, "comment": c.comment} for c in cats
                   if c.name and c.name not in ("__databricks_internal",)), key=lambda x: x["name"])


def list_schemas(w: Any, catalog: str) -> list[dict[str, Any]]:
    schemas = call(lambda: list(w.schemas.list(catalog_name=catalog)), f"o catálogo {catalog}")
    return sorted(({"name": s.name, "fullName": s.full_name or f"{catalog}.{s.name}", "comment": s.comment}
                   for s in schemas if s.name != "information_schema"), key=lambda x: x["name"])


def list_tables(w: Any, catalog: str, schema: str) -> list[dict[str, Any]]:
    tables = call(lambda: list(w.tables.list(catalog_name=catalog, schema_name=schema, omit_columns=True,
                                             omit_properties=True)), f"o schema {catalog}.{schema}")
    return sorted(({"name": t.name, "fullName": t.full_name, "comment": t.comment,
                    "tableType": str(getattr(t.table_type, "value", t.table_type) or "TABLE")} for t in tables),
                  key=lambda x: x["name"])


def get_table(w: Any, full_name: str) -> dict[str, Any]:
    quote_full_name(full_name)
    t = call(lambda: w.tables.get(full_name=full_name), f"a tabela {full_name}")
    cols = [{"name": c.name, "type": (c.type_text or str(getattr(c.type_name, "value", c.type_name) or "")).upper(),
             "comment": c.comment, "nullable": bool(c.nullable) if c.nullable is not None else True}
            for c in (t.columns or [])]
    return {"name": t.name, "fullName": t.full_name, "comment": t.comment,
            "tableType": str(getattr(t.table_type, "value", t.table_type) or "TABLE"), "columns": cols}


def sample_rows(w: Any, full_name: str, warehouse_id: str, limit: int = 10) -> dict[str, Any]:
    """Até `limit` linhas (≤20) via Statement Execution, com o cliente informado (OBO na API)."""
    from databricks.sdk.service.sql import Disposition, Format, StatementState

    limit = max(1, min(SAMPLE_MAX, int(limit)))
    stmt = f"SELECT * FROM {quote_full_name(full_name)} LIMIT {limit}"
    res = call(lambda: w.statement_execution.execute_statement(
        statement=stmt, warehouse_id=warehouse_id, wait_timeout="30s", row_limit=limit,
        disposition=Disposition.INLINE, format=Format.JSON_ARRAY), f"a tabela {full_name}")
    state = res.status.state if res.status else None
    if state != StatementState.SUCCEEDED:
        msg = res.status.error.message if res.status and res.status.error else str(state)
        if "PERMISSION" in (msg or "").upper() or "INSUFFICIENT" in (msg or "").upper():
            raise ApiError(403, "forbidden_data", "Sem acesso a estes dados",
                           f"Você não tem permissão para ler {full_name}.")
        raise ApiError(502, "databricks_error", "Não foi possível ler a amostra",
                       "O warehouse não concluiu a leitura a tempo. Tente novamente.")
    columns = [c.name for c in (res.manifest.schema.columns or [])] if res.manifest and res.manifest.schema else []
    rows = (res.result.data_array or []) if res.result else []
    return {"columns": columns, "rows": rows[:limit]}
