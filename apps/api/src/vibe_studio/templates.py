"""Catálogo de templates de app (GET /templates). O repo vem de VS_TEMPLATE_REPO (T2/devops)."""

from __future__ import annotations

from typing import Any

from vibe_studio.errors import validation_error
from vibe_studio.settings import get_settings

DEFAULT_TEMPLATE_ID = "appkit-default"


def list_templates() -> list[dict[str, Any]]:
    repo = get_settings().template_repo or "vibe-studio-app-template"
    return [{
        "id": DEFAULT_TEMPLATE_ID,
        "name": "App de dados padrão",
        "description": "App web com páginas, tabelas e gráficos sobre dados do Unity Catalog, no padrão "
                       "visual da empresa, com testes e publicação automática.",
        "repo": repo,
        "options": [
            {"key": "style.theme", "label": "Visual", "type": "select", "default": "databricks",
             "choices": [{"value": "databricks", "label": "Padrão Databricks"},
                         {"value": "light", "label": "Claro"},
                         {"value": "dark", "label": "Escuro"}]},
            {"key": "database", "label": "Guardar dados do próprio app", "type": "select", "default": "none",
             "choices": [{"value": "none", "label": "Não, só ler dados do Unity Catalog"},
                         {"value": "lakebase", "label": "Sim, com banco Lakebase (Postgres)"}]},
            {"key": "tests.e2e", "label": "Testes automáticos de tela", "type": "boolean", "default": True},
        ],
    }]


def get_template(template_id: str) -> dict[str, Any] | None:
    return next((t for t in list_templates() if t["id"] == template_id), None)


def resolve_options(template: dict[str, Any], given: dict[str, Any] | None) -> dict[str, Any]:
    """Valida as opções contra o template e preenche os padrões. Chaves planas (`style.theme`)."""
    given = dict(given or {})
    out: dict[str, Any] = {}
    known = {o["key"]: o for o in template["options"]}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise validation_error(f"Opção desconhecida: {', '.join(unknown)}", "options")
    for key, opt in known.items():
        value = given.get(key, opt.get("default"))
        if opt["type"] == "select" and value not in {c["value"] for c in opt.get("choices", [])}:
            raise validation_error(f"Valor inválido para \"{opt['label']}\"", f"options.{key}")
        if opt["type"] == "boolean" and not isinstance(value, bool):
            raise validation_error(f"\"{opt['label']}\" deve ser sim/não", f"options.{key}")
        if opt["type"] == "text" and value is not None and (not isinstance(value, str) or len(value) > 200):
            raise validation_error(f"\"{opt['label']}\" inválido", f"options.{key}")
        out[key] = value
    return out
