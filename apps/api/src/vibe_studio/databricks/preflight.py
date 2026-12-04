"""Pré-requisitos de workspace para os apps gerados (OBO: `enable_obo_user_apps`, visto pelo devops em prod).

Sem o setting, `POST /api/2.0/apps` com `user_api_scopes` falha com 403 "user token passthrough feature is not
enabled". A plataforma confere no próprio workspace (prévia) e, quando o SP da plataforma tem acesso, nos
workspaces de staging/prod da área.
"""

from __future__ import annotations

import logging
from typing import Any

from vibe_studio.errors import ApiError

log = logging.getLogger(__name__)
SETTING = "enable_obo_user_apps"
UNREACHABLE = "Não conseguimos acessar esse workspace. Confira o endereço com a equipe de tecnologia."
OBO_DISABLED = ("O workspace não permite apps com a permissão de quem usa (OBO). Peça a um administrador para "
                "ativar a configuração 'enable_obo_user_apps' no workspace.")


def _norm(host: str | None) -> str:
    return (host or "").strip().rstrip("/").removeprefix("https://").removeprefix("http://").lower()


def obo_apps_enabled(w: Any, raise_unreachable: bool = False) -> bool | None:
    """True/False conforme o setting efetivo; None se não foi possível ler (permissão etc.)."""
    try:
        s = w.workspace_settings_v2.get_public_workspace_setting(name=SETTING)
    except Exception as e:
        if raise_unreachable and _is_unreachable(e):
            raise Unreachable(str(e)[:120]) from e
        log.info("não foi possível ler %s: %s", SETTING, str(e)[:160])
        return None
    val = getattr(s, "effective_boolean_val", None) or getattr(s, "boolean_val", None)
    v = getattr(val, "value", val)
    return bool(v) if v is not None else None


SYNC_TIMEOUT_SECONDS = 10       # cada chamada externa síncrona (§12)
SYNC_DEADLINE_SECONDS = 20      # teto da verificação inteira (a requisição nunca passa de 30 s)


class Unreachable(Exception):
    """Workspace inalcançável (DNS, conexão, timeout)."""


def with_deadline(fn, seconds: float | None = None):
    """Roda `fn` com prazo; estourou → Unreachable (a thread de trabalho é abandonada, não a requisição)."""
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutTimeout

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(fn).result(timeout=SYNC_DEADLINE_SECONDS if seconds is None else seconds)
    except FutTimeout as e:
        raise Unreachable("timeout") from e
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _is_unreachable(e: Exception) -> bool:
    import requests

    msg = str(e).lower()
    return isinstance(e, (Unreachable, requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                          TimeoutError, OSError)) or any(k in msg for k in (
        "name or service not known", "nodename nor servname", "failed to resolve", "timed out",
        "connection refused", "max retries exceeded", "temporary failure in name resolution"))


NOT_A_WORKSPACE = "Esse endereço não parece ser um workspace Databricks. Confira com a equipe de tecnologia."


UNVERIFIED = "Não conseguimos verificar esse endereço a partir da plataforma"


def probe_host(host: str) -> str:
    """Sonda pública (sem credencial) do workspace, regra do tech-lead:

    - 200, 401 ou 403 → "ok" (existe; 401/403 = IP access list ou acesso restrito);
    - DNS que não resolve, 400 ou 404 → NotAWorkspace (422 no campo);
    - timeout, conexão recusada ou outra resposta → "unverified" (aceita, com aviso no log de alerta).
    Restrita a hosts já validados como *.cloud.databricks.com/.us e sem seguir redirects (evita SSRF).
    """
    import socket

    import httpx

    url = (host if host.startswith("http") else f"https://{host}").rstrip("/")
    name = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
    try:
        socket.getaddrinfo(name, 443)
    except socket.gaierror as e:
        raise NotAWorkspace(f"DNS: {e}") from e
    try:
        r = httpx.get(f"{url}/oidc/.well-known/oauth-authorization-server", timeout=5.0, follow_redirects=False)
    except httpx.HTTPError as e:  # timeout, conexão recusada/bloqueada pela rede
        log.warning("%s: %s (%s)", UNVERIFIED, host, str(e)[:120])
        return "unverified"
    if r.status_code in (200, 401, 403):
        return "ok"
    if r.status_code in (400, 404):
        # 404 = não há endpoint OIDC; 400 = o gateway da Databricks responde por *.cloud.databricks.com mesmo sem
        # workspace (visto na rede do Databricks Apps: o DNS resolve e o host inexistente devolve 400)
        raise NotAWorkspace(str(r.status_code))
    log.warning("%s: %s (HTTP %s)", UNVERIFIED, host, r.status_code)
    return "unverified"


class NotAWorkspace(Exception):
    """O host responde, mas não como um workspace Databricks."""


def client_for_host(host: str) -> Any | None:
    """Cliente para outro workspace com as credenciais OAuth M2M do SP da plataforma (se houver)."""
    from vibe_studio.databricks.client import platform_client

    w = platform_client()
    if _norm(w.config.host) == _norm(host):
        return w
    cfg = w.config
    if not (cfg.client_id and cfg.client_secret):
        return None
    from databricks.sdk import WorkspaceClient

    url = host if host.startswith("http") else f"https://{host}"
    from databricks.sdk.config import Config

    # Timeouts vão no Config (WorkspaceClient não aceita http_timeout_seconds como argumento)
    return WorkspaceClient(config=Config(host=url, client_id=cfg.client_id, client_secret=cfg.client_secret,
                                         auth_type="oauth-m2m", http_timeout_seconds=SYNC_TIMEOUT_SECONDS,
                                         retry_timeout_seconds=SYNC_TIMEOUT_SECONDS))


def platform_host() -> str:
    import os

    return _norm(os.environ.get("DATABRICKS_HOST"))


def other_workspace(host: str | None) -> bool:
    """O ambiente está num workspace diferente do da plataforma? (host vazio = o da plataforma)."""
    return bool(host) and bool(platform_host()) and _norm(host) != platform_host()


WAREHOUSE_NOT_FOUND = "Não encontramos esse SQL warehouse no workspace. Confira o ID com a equipe de tecnologia."
# A Databricks responde "not authorized" também para ID inexistente: sem permissão ≠ inexistente → só aviso (§13.1)
WAREHOUSE_UNVERIFIED = ("Não conseguimos confirmar esse SQL warehouse: ele não existe ou a plataforma não tem "
                        "permissão para vê-lo. Confira o ID com a TI.")


def check_warehouses_exist(items: list[tuple[str, str | None, str | None]]) -> list[dict[str, str]]:
    """Obs. do QA: o warehouse informado precisa existir no workspace do ambiente.

    items = [(field, host_ou_None_para_plataforma, warehouse_id)]. Não encontrado → 422 no campo; sem acesso ao
    workspace, timeout ou erro → aceita com aviso warehouse_unverified (e log): a validação final é o primeiro deploy.
    """
    from vibe_studio.settings import get_settings

    if get_settings().simulate_integrations:
        return []
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    for field, host, wh in items:
        if not wh:
            continue

        def lookup(host: str | None = host, wh: str = wh) -> bool | None:
            if host:
                w = client_for_host(host)
            else:
                from vibe_studio.databricks.client import platform_client

                w = platform_client()
            if w is None:
                return None
            from databricks.sdk.errors import NotFound

            try:
                w.warehouses.get(id=wh)
                return True
            except NotFound:
                return False

        try:
            found = with_deadline(lookup)
        except Exception as e:  # noqa: BLE001 - sem permissão/timeout: não bloqueia
            log.warning("warehouse %s não verificável: %s", wh, str(e)[:120])
            found = None
        if found is False:
            errors.append({"field": field, "message": WAREHOUSE_NOT_FOUND})
        elif found is None:
            warnings.append({"code": "warehouse_unverified", "field": field, "message": WAREHOUSE_UNVERIFIED})
    if errors:
        raise ApiError(422, "validation_error", "SQL warehouse não encontrado", errors[0]["message"], errors=errors)
    return warnings


def check_area_warehouses(staging_host: str | None, staging_wh: str | None, prod_host: str | None,
                          prod_wh: str | None) -> None:
    """§7.1: ambiente em outro workspace exige o warehouse daquele workspace (o deploy não tem fallback)."""
    errors = []
    for field, host, wh in (("stagingWarehouseId", staging_host, staging_wh), ("prodWarehouseId", prod_host, prod_wh)):
        if other_workspace(host) and not wh:
            errors.append({"field": field, "message": "Informe o SQL warehouse desse workspace."})
    if errors:
        raise ApiError(422, "validation_error", "Dados inválidos",
                       "Ambientes em outro workspace precisam do warehouse daquele workspace.", errors=errors)


def check_area_hosts(staging_host: str | None, prod_host: str | None) -> list[dict[str, str]]:
    """422 com `field` camelCase se algum workspace de destino tiver OBO de apps desligado. Não verificável = segue."""
    from vibe_studio.settings import get_settings

    if get_settings().simulate_integrations:
        return []
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    for field, host in (("stagingWorkspaceHost", staging_host), ("prodWorkspaceHost", prod_host)):
        def check(host: str | None = host, field: str = field) -> bool | None:
            if host and probe_host(host) == "unverified":
                warnings.append({"code": "host_unverified", "field": field, "message": UNVERIFIED + ". Confira o endereço com a equipe de "
                                 "tecnologia; a publicação nesse ambiente só será validada no primeiro deploy."})
                return None  # aceita sem verificar o OBO (rede da plataforma não alcança o workspace)
            w = client_for_host(host) if host else None
            if host and w is None:
                log.info("preflight de %s não verificável (SP sem credenciais OAuth para outro workspace)", host)
                return None
            if w is None:
                from vibe_studio.databricks.client import platform_client

                w = platform_client()
            return obo_apps_enabled(w, raise_unreachable=bool(host))

        try:
            if with_deadline(check) is False:
                errors.append({"field": field, "message": OBO_DISABLED})
        except NotAWorkspace:
            errors.append({"field": field, "message": NOT_A_WORKSPACE})
        except Exception as e:  # noqa: BLE001
            if host and _is_unreachable(e):  # BUG-I: host inalcançável → 422 em linguagem de negócio
                log.warning("workspace %s inalcançável no preflight: %s", host, str(e)[:120])
                errors.append({"field": field, "message": UNREACHABLE})
            else:  # Databricks instável: valida de novo no deploy
                log.info("preflight de %s falhou: %s", host or "plataforma", str(e)[:160])
    if errors:
        title = "Workspace inacessível" if any(e["message"] in (UNREACHABLE, NOT_A_WORKSPACE) for e in errors) \
            else "Workspace sem suporte a apps com OBO"
        raise ApiError(422, "validation_error", title, errors[0]["message"], errors=errors)
    return warnings
