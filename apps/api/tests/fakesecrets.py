"""Segredos FICTÍCIOS montados em tempo de execução (o código-fonte não contém literais com formato de token, para
não disparar scanners de segredo). Mantêm os mesmos formatos que a redação (C6) precisa cobrir."""

from __future__ import annotations

import base64
import json
from functools import lru_cache


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).decode().rstrip("=")


def fake_jwt(sub: str = "obo-user", header: dict | None = None, signature: str = "assinatura-ficticia-0000") -> str:
    """JWT de mentira (header.payload.assinatura em base64url) — mesmo formato de um token OBO."""
    head = header or {"alg": "RS256", "typ": "JWT"}
    return ".".join([_b64(head), _b64({"sub": sub, "iat": 0}),
                     base64.urlsafe_b64encode(signature.encode()).decode().rstrip("=")])


GH_FAKE = "gh" + "p_" + "x" * 36
GHS_FAKE = "gh" + "s_" + "B" * 36
GH_PAT_FAKE = "github" + "_pat_" + "c" * 40
DAPI_FAKE = "da" + "pi" + "0123456789abcdef" * 2
BEARER_FAKE = "Bearer " + "abcdefghijklmnopqrstuvwxyz012345"


@lru_cache
def fake_pem() -> str:
    """Chave privada RSA gerada na hora (PKCS#8 PEM), descartada ao fim dos testes."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
