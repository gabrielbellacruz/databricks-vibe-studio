from __future__ import annotations

import logging

from fastapi import APIRouter
from sqlalchemy.orm import Session

from vibe_studio import __version__
from vibe_studio.agent.llm import llm_available
from vibe_studio.api.deps import DB, User
from vibe_studio.auth import CurrentUser
from vibe_studio.db import session as dbs
from vibe_studio.services.access import memberships
from vibe_studio.settings import get_settings
from vibe_studio.templates import list_templates

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/health", operation_id="getHealth")
def health() -> dict:
    ok = dbs.ping()
    checks = {"database": "ok" if ok else "error", "oboApps": _obo_check(), "workspaceRoot": _root_check()}
    degraded = not ok or "error" in (checks["oboApps"], checks["workspaceRoot"])
    return {"status": "degraded" if degraded else "ok", "version": __version__, "checks": checks}


_root_cache: dict[str, object] = {}


def _root_check() -> str:
    """D3: a raiz das prévias não pode dar acesso a `users`/`account users` (`error` → health degraded + log)."""
    import time

    if get_settings().simulate_integrations:
        return "skipped"
    now = time.monotonic()
    if _root_cache.get("at") and now - float(_root_cache["at"]) < 600:
        return str(_root_cache["value"])
    try:
        from vibe_studio.preview import provisioner

        exposed = provisioner.workspace_root_exposure()
        value = "error" if exposed else "ok"
        if exposed:
            log.error("D3: a pasta das prévias %s dá acesso a %s; mova VS_WORKSPACE_ROOT para fora de "
                      "/Workspace/Shared (ex.: home do SP da plataforma)", provisioner.workspace_root(),
                      ", ".join(exposed))
    except Exception as e:  # noqa: BLE001 - sem permissão de ler a ACL: não derruba o health
        log.info("não foi possível conferir a ACL da pasta das prévias: %s", str(e)[:120])
        value = "skipped"
    _root_cache.update(at=now, value=value)
    return value


_obo_cache: dict[str, object] = {}


def _obo_check() -> str:
    """Workspace da plataforma aceita apps com OBO? (cache de 10 min; `skipped` se não der para ler)."""
    import time

    s = get_settings()
    if s.simulate_integrations:
        return "skipped"
    now = time.monotonic()
    if _obo_cache.get("at") and now - float(_obo_cache["at"]) < 600:
        return str(_obo_cache["value"])
    try:
        from vibe_studio.databricks.client import platform_client
        from vibe_studio.databricks.preflight import obo_apps_enabled

        v = obo_apps_enabled(platform_client())
        value = "skipped" if v is None else ("ok" if v else "error")
    except Exception:  # noqa: BLE001
        value = "skipped"
    _obo_cache.update(at=now, value=value)
    return value


@router.get("/me", operation_id="getMe")
def me(user: CurrentUser = User, db: Session = DB) -> dict:
    areas = [{"areaId": a, "roles": sorted(r)} for a, r in sorted(memberships(db, user).items())]
    return {"email": user.email, "displayName": user.display_name, "isPlatformAdmin": user.is_platform_admin,
            "areas": areas}


@router.get("/config", operation_id="getConfig")
def config() -> dict:
    import os

    s = get_settings()
    out = {
        "authMode": s.auth_mode,
        "llmAvailable": llm_available(s),
        "githubConfigured": (s.github_configured and bool(s.template_repo)) or s.simulate_integrations,
        "limits": {"maxMessageChars": 8000, "maxFileBytes": 1024 * 1024, "turnPollIntervalMs": 1000,
                   "operationPollIntervalMs": 2000},
    }
    host = os.environ.get("DATABRICKS_HOST")
    if host:
        out["workspaceHost"] = host if host.startswith("http") else f"https://{host}"
    return out


@router.get("/templates", operation_id="listTemplates")
def templates(_: CurrentUser = User) -> dict:
    return {"items": list_templates()}
