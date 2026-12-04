"""Redação de segredos (§4.4 C6): tokens nunca vão para logs, erros, Activity, TurnEvent ou prompts."""

from __future__ import annotations

import logging
import re
from typing import Any

REDACTED = "[REDACTED]"

SENSITIVE_HEADERS = {"authorization", "x-forwarded-access-token", "cookie", "x-amzn-oidc-accesstoken",
                     "x-amzn-oidc-data"}
SENSITIVE_KEYS = re.compile(r"(token|secret|password|passwd|private[_-]?key|authorization|api[_-]?key|cookie)",
                            re.IGNORECASE)

_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(-----END [A-Z0-9 ]*PRIVATE KEY-----|$)", re.DOTALL),
    re.compile(r"\bdapi[0-9a-f]{20,}(-\d+)?\b", re.IGNORECASE),      # Databricks PAT
    re.compile(r"\bdose[0-9a-f]{20,}\b", re.IGNORECASE),               # Databricks OAuth secret
    re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),         # GitHub tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b"),                     # Anthropic
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),  # JWT (token OBO)
    re.compile(r"(?i)\b(bearer|token)\s+[A-Za-z0-9._\-~+/=]{16,}"),
]


def redact_text(text: str, replacement: str = REDACTED) -> str:
    if not text:
        return text
    for pat in _PATTERNS:
        text = pat.sub(replacement, text)
    return text


def redact(value: Any, _depth: int = 0) -> Any:
    """Redige recursivamente str/dict/list. Chaves sensíveis têm o valor inteiro substituído."""
    if _depth > 20:
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, str) and (SENSITIVE_KEYS.search(k) or k.lower() in SENSITIVE_HEADERS) \
                    and isinstance(v, (str, bytes)) and v:
                out[k] = REDACTED
            else:
                out[k] = redact(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v, _depth + 1) for v in value)
    return value


_EXC_FORMATTER = logging.Formatter()


class RedactingFilter(logging.Filter):
    """Aplica `redact` à mensagem formatada e aos args de todo LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - nunca derrubar o log
            msg = str(record.msg)
        record.msg = redact_text(msg)
        record.args = None
        if record.exc_info and not record.exc_text:
            # Formata o traceback agora para que nenhum handler o formate depois sem redação.
            record.exc_text = _EXC_FORMATTER.formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        import json

        payload = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
                   "logger": record.name, "msg": record.getMessage()}
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Logs JSON em stdout com filtro de redação no handler raiz (vale para uvicorn, httpx, sdk)."""
    import sys

    root = logging.getLogger()
    if any(isinstance(f, RedactingFilter) for h in root.handlers for f in h.filters):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("alembic").setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
