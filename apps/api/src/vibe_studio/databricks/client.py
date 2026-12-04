"""Clientes do SDK: SP da plataforma (provisionamento) e OBO do usuário (navegar no UC com a permissão dele)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from vibe_studio.auth import CurrentUser
from vibe_studio.errors import ApiError
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")

_platform = None
_lock = threading.Lock()


def platform_client():
    """SP da plataforma (Databricks Apps injeta DATABRICKS_CLIENT_ID/SECRET; local usa o profile do CLI)."""
    global _platform
    with _lock:
        if _platform is not None:
            return _platform
    # Construído FORA do lock: a resolução de credenciais pode demorar/travar e uma thread abandonada por prazo
    # (preflight.with_deadline) não pode deixar o lock preso para o resto do processo.
    from databricks.sdk import WorkspaceClient

    client = WorkspaceClient()
    with _lock:
        if _platform is None:
            _platform = client
        return _platform


def set_platform_client(client: Any) -> Any:
    """Substitui o cliente (testes). Devolve o anterior; `None` volta ao padrão."""
    global _platform
    with _lock:
        previous, _platform = _platform, client
    return previous


_user_factory: Callable[[str], Any] | None = None


def set_user_client_factory(fn: Callable[[str], Any] | None) -> Callable[[str], Any] | None:
    """Substitui a criação do cliente OBO (testes). Devolve a anterior; `None` volta ao padrão."""
    global _user_factory
    previous, _user_factory = _user_factory, fn
    return previous


def user_client(user: CurrentUser):
    """Cliente com o token OBO do usuário. Em `dev` sem token, usa o cliente da plataforma (profile local)."""
    return user_client_for_token(user.obo_token)


def user_client_for_token(token: str | None):
    if token:
        if _user_factory is not None:
            return _user_factory(token)
        from databricks.sdk import WorkspaceClient

        host = platform_client().config.host
        return WorkspaceClient(host=host, token=token, auth_type="pat")
    if get_settings().auth_mode == "dev":
        return platform_client()
    raise ApiError(401, "unauthenticated", "Sessão sem acesso aos dados",
                   "Abra a plataforma novamente para renovar o acesso aos dados.")


def call(fn: Callable[[], T], what: str = "o Databricks") -> T:
    """Executa uma chamada do SDK traduzindo erros para Problem em linguagem de negócio."""
    from databricks.sdk.errors import DatabricksError, NotFound, PermissionDenied, Unauthenticated

    try:
        return fn()
    except NotFound as e:
        raise ApiError(404, "not_found", "Não encontrado", f"Não encontramos {what}.") from e
    except PermissionDenied as e:
        raise ApiError(403, "forbidden_data", "Sem acesso a estes dados",
                       f"Você não tem permissão para acessar {what}. Peça acesso ao responsável pelos dados.") from e
    except Unauthenticated as e:
        raise ApiError(401, "unauthenticated", "Sessão sem acesso aos dados",
                       "Abra a plataforma novamente para renovar o acesso aos dados.") from e
    except DatabricksError as e:
        log.warning("erro do Databricks em %s: %s", what, str(e)[:300])
        raise ApiError(502, "databricks_error", "O Databricks não respondeu como esperado",
                       "Tente novamente em instantes.") from e
