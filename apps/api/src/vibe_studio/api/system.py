from __future__ import annotations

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


@router.get("/health", operation_id="getHealth")
def health() -> dict:
    ok = dbs.ping()
    checks = {"database": "ok" if ok else "error", "oboApps": _obo_check()}
    return {"status": "ok" if ok and checks["oboApps"] != "error" else "degraded", "version": __version__,
            "checks": checks}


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
