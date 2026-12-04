"""Identidade do usuário por modo (§4.1). O token OBO fica só em memória da requisição (C6)."""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache

from fastapi import Request

from vibe_studio.errors import ApiError
from vibe_studio.settings import Settings, get_settings

log = logging.getLogger(__name__)


@dataclass
class CurrentUser:
    email: str
    display_name: str
    is_platform_admin: bool = False
    obo_token: str | None = field(default=None, repr=False)  # nunca persistir/logar

    def __repr__(self) -> str:  # garante que o token não aparece em logs/tracebacks
        return f"CurrentUser(email={self.email!r}, admin={self.is_platform_admin})"


def _unauthenticated() -> ApiError:
    return ApiError(401, "unauthenticated", "Faça login para continuar",
                    "Não recebemos a sua identidade. Abra a plataforma pelo endereço oficial.")


def _b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


@lru_cache(maxsize=16)
def _alb_public_key(region: str, kid: str) -> str:
    import httpx

    r = httpx.get(f"https://public-keys.auth.elb.{region}.amazonaws.com/{kid}", timeout=5)
    r.raise_for_status()
    return r.text


def _alb_claims(token: str, settings: Settings) -> dict:
    """Valida o JWT `x-amzn-oidc-data` (ES256, assinado pelo ALB) e retorna as claims."""
    import jwt  # PyJWT

    header = json.loads(_b64url(token.split(".")[0]))
    if settings.alb_arn and header.get("signer") != settings.alb_arn:
        raise _unauthenticated()
    if not settings.alb_region:
        raise ApiError(500, "auth_misconfigured", "Autenticação mal configurada",
                       "Defina VS_ALB_REGION para validar a identidade vinda do ALB.")
    key = _alb_public_key(settings.alb_region, header["kid"])
    return jwt.decode(token, key, algorithms=["ES256"], options={"verify_aud": False})


def resolve_user(request: Request, settings: Settings | None = None) -> CurrentUser:
    s = settings or get_settings()
    h = request.headers
    if s.auth_mode == "dev":
        email = h.get("x-vs-dev-user") or s.dev_user  # header só em dev, para simular outros papéis
        name = email.split("@")[0]
        token = h.get("x-forwarded-access-token")  # simula o proxy (testes locais)
    elif s.auth_mode == "databricks_apps":
        email = h.get("x-forwarded-email")
        if not email:
            raise _unauthenticated()
        name = h.get("x-forwarded-preferred-username") or email.split("@")[0]
        token = h.get("x-forwarded-access-token")
    else:  # alb_oidc
        data = h.get("x-amzn-oidc-data")
        if not data:
            raise _unauthenticated()
        try:
            claims = _alb_claims(data, s)
        except ApiError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("token do ALB inválido")
            raise _unauthenticated() from None
        email = claims.get("email")
        if not email:
            raise _unauthenticated()
        name = claims.get("name") or email.split("@")[0]
        token = None
    email = email.strip().lower()
    return CurrentUser(email=email, display_name=name, is_platform_admin=email in s.platform_admins,
                       obo_token=token)
