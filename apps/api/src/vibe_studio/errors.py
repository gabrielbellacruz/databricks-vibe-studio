"""Erros RFC 7807 (`application/problem+json`) com `code` estável para a UI (ver openapi Problem)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from vibe_studio.redaction import redact

log = logging.getLogger(__name__)
PROBLEM_JSON = "application/problem+json"


class ApiError(Exception):
    """Erro de domínio. `title` e `detail` em linguagem de negócio (pt-BR)."""

    def __init__(self, status: int, code: str, title: str, detail: str | None = None,
                 errors: list[dict[str, str]] | None = None, extra: dict[str, Any] | None = None):
        super().__init__(title)
        self.status, self.code, self.title, self.detail = status, code, title, detail
        self.errors = errors
        self.extra = extra or {}

    def to_problem(self) -> dict[str, Any]:
        body: dict[str, Any] = {"type": "about:blank", "title": self.title, "status": self.status,
                                "code": self.code}
        if self.detail:
            body["detail"] = self.detail
        if self.errors:
            body["errors"] = self.errors
        body.update(self.extra)
        return redact(body)


def not_found(what: str = "Recurso") -> ApiError:
    return ApiError(404, "not_found", f"{what} não encontrado(a)")


def forbidden_role(detail: str = "Você não tem permissão para esta ação nesta área.") -> ApiError:
    return ApiError(403, "forbidden_role", "Sem permissão", detail)


def validation_error(message: str, field: str | None = None) -> ApiError:
    errors = [{"field": field, "message": message}] if field else None
    return ApiError(422, "validation_error", "Dados inválidos", message, errors)


def conflict(code: str, title: str, detail: str | None = None, field: str | None = None) -> ApiError:
    """409 com código estável; `field` (camelCase) vira errors[] para a UI marcar o campo (ex.: slug_taken → slug)."""
    errors = [{"field": field, "message": detail or title}] if field else None
    return ApiError(409, code, title, detail, errors=errors)


_STATUS_CODES = {400: "bad_request", 401: "unauthenticated", 403: "forbidden_role", 404: "not_found",
                 405: "method_not_allowed", 409: "conflict", 422: "validation_error"}
_STATUS_TITLES = {400: "Requisição inválida", 401: "Faça login para continuar", 403: "Sem permissão",
                  404: "Não encontrado", 405: "Método não permitido", 409: "Conflito",
                  422: "Dados inválidos"}


def pt_message(e: dict[str, Any]) -> str:
    """Mensagem de negócio (pt-BR) para um erro de validação do Pydantic, pelo `type` (§8)."""
    t = str(e.get("type", ""))
    ctx = e.get("ctx") or {}
    msg = str(e.get("msg", ""))
    if t == "missing":
        return "Campo obrigatório."
    if t in ("string_too_short",):
        return f"Muito curto: use pelo menos {ctx.get('min_length')} caracteres."
    if t in ("string_too_long",):
        return f"Muito longo: use no máximo {ctx.get('max_length')} caracteres."
    if t == "string_pattern_mismatch":
        return "Formato inválido."
    if t in ("too_short",):
        return f"Informe pelo menos {ctx.get('min_length')} item(ns)."
    if t in ("too_long",):
        return f"Informe no máximo {ctx.get('max_length')} item(ns)."
    if t in ("literal_error", "enum"):
        expected = ctx.get("expected")
        return f"Valor inválido. Use um destes: {expected}." if expected else "Valor inválido."
    if t == "value_error" and "email" in msg.lower():
        return "Informe um e-mail válido."
    if t in ("int_parsing", "int_type", "int_from_float"):
        return "Use um número inteiro."
    if t in ("float_parsing", "float_type"):
        return "Use um número."
    if t in ("greater_than_equal", "greater_than"):
        return f"Use um valor a partir de {ctx.get('ge', ctx.get('gt'))}."
    if t in ("less_than_equal", "less_than"):
        return f"Use um valor até {ctx.get('le', ctx.get('lt'))}."
    if t in ("bool_parsing", "bool_type"):
        return "Use sim ou não (true/false)."
    if t in ("string_type",):
        return "Use um texto."
    if t in ("list_type",):
        return "Use uma lista."
    if t in ("dict_type", "model_type", "model_attributes_type"):
        return "Formato inválido: era esperado um objeto."
    if t in ("json_invalid",):
        return "O corpo da requisição não é um JSON válido."
    if t in ("extra_forbidden",):
        return "Campo não permitido."
    return "Valor inválido."


def _problem(status: int, code: str, title: str, detail: str | None = None, **kw: Any) -> JSONResponse:
    err = ApiError(status, code, title, detail, **kw)
    return JSONResponse(err.to_problem(), status_code=status, media_type=PROBLEM_JSON)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(exc.to_problem(), status_code=exc.status, media_type=PROBLEM_JSON)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for e in exc.errors():
            loc = [str(p) for p in e.get("loc", ()) if p not in ("body", "query", "path")]
            errors.append({"field": ".".join(loc) or "body", "message": pt_message(e)})
        return _problem(422, "validation_error", "Dados inválidos", "Revise os campos destacados.",
                        errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "error")
        title = _STATUS_TITLES.get(exc.status_code, "Erro")
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail not in (title,) else None
        return _problem(exc.status_code, code, title, detail)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("erro não tratado: %s", type(exc).__name__)
        return _problem(500, "internal_error", "Algo deu errado do nosso lado",
                        "Tente novamente em instantes. Se persistir, fale com a equipe de tecnologia.")
