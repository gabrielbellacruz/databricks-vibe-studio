"""Entrada ASGI: `uvicorn vibe_studio.main:app --port $DATABRICKS_APP_PORT`.

Rotas REST em `vibe_studio.api` (contracts/openapi.yaml). O FastAPI também serve a SPA (apps/web/dist).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm.exc import StaleDataError

from vibe_studio import __version__, hooks, operations
from vibe_studio.agent import turns
from vibe_studio.api import router as api_router
from vibe_studio.db import session as dbs
from vibe_studio.errors import PROBLEM_JSON, ApiError, install_error_handlers
from vibe_studio.github import publishing
from vibe_studio.github import setup as github_setup
from vibe_studio.github import sync as github_sync
from vibe_studio.preview import provisioner
from vibe_studio.redaction import configure_logging
from vibe_studio.services import data_sources as data_service
from vibe_studio.services import projects as project_service
from vibe_studio.settings import Settings, get_settings

log = logging.getLogger(__name__)


def _register_integrations(settings: Settings) -> None:
    """Registra operações e hooks. T5/T6/T7 adicionam aqui as integrações reais."""
    project_service.register_operations()
    # T7: prévia (app dev), amostras de tabela para o agente e desligar prévia ao arquivar
    hooks.preview_hooks.append(provisioner.request_preview)
    hooks.archive_hooks.append(provisioner.stop_preview)
    hooks.sample_table = data_service.sample_for_agent
    # T5: repositório (template → personalização → proteções), publicar/promover e Syncer
    hooks.setup_project = github_setup.setup_project
    hooks.sync_project_hooks.append(github_sync.sync_project)
    publishing.register_operations()
    if settings.simulate_integrations:
        log.warning("VS_SIMULATE_INTEGRATIONS=true: GitHub/Databricks simulados (somente dev)")
    if settings.release_required_reviews == 0:
        log.warning("VS_RELEASE_REQUIRED_REVIEWS=0: revisão técnica obrigatória desativada (somente teste)")


def _github_syncer(stop: threading.Event, settings: Settings) -> None:
    """A cada VS_SYNC_INTERVAL_SECONDS lê PRs/workflows dos projetos aguardando o GitHub (§3)."""
    while not stop.wait(max(5, settings.sync_interval_seconds)):
        try:
            github_sync.sync_all()
        except Exception:
            log.exception("falha no Syncer")


def _idle_reaper(stop: threading.Event, settings: Settings) -> None:
    """A cada 10 min desliga prévias sem uso há VS_PREVIEW_IDLE_HOURS (padrão 2 h)."""
    from datetime import timedelta

    while not stop.wait(600):
        try:
            n = provisioner.stop_idle(timedelta(hours=settings.preview_idle_hours))
            if n:
                log.info("%d prévia(s) ociosa(s) desligada(s)", n)
        except Exception:
            log.exception("falha ao desligar prévias ociosas")


def create_app(settings: Settings | None = None, *, init_db: bool = True) -> FastAPI:
    settings = settings or get_settings()
    settings.assert_safe()
    configure_logging()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        n = operations.recover()
        if n:
            log.warning("%d operação(ões) interrompida(s) marcadas como falha", n)
        provisioner.recover()
        stop = threading.Event()
        reaper = threading.Thread(target=_idle_reaper, args=(stop, settings), daemon=True, name="vs-idle")
        reaper.start()
        threading.Thread(target=_github_syncer, args=(stop, settings), daemon=True, name="vs-sync").start()
        if not settings.simulate_integrations:  # D3: confere no startup a ACL da pasta das prévias (log + health)
            from vibe_studio.api.system import _root_check

            threading.Thread(target=_root_check, daemon=True, name="vs-root-acl").start()
        yield
        stop.set()
        operations.shutdown()
        turns.shutdown()
        provisioner.shutdown()

    if init_db:
        dbs.configure(settings.database_url, settings.database_schema)
    _register_integrations(settings)

    app = FastAPI(title="Databricks Vibe Studio API", version=__version__, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", lifespan=lifespan)
    install_error_handlers(app)

    @app.exception_handler(StaleDataError)
    async def _stale(_: Request, __: StaleDataError) -> JSONResponse:
        err = ApiError(409, "concurrent_update", "O projeto mudou enquanto você agia",
                       "Atualize a página e tente de novo.")
        return JSONResponse(err.to_problem(), status_code=409, media_type=PROBLEM_JSON)

    app.include_router(api_router)
    if settings.simulate_integrations:  # rotas de simulação só existem nesse modo (nunca em produção)
        from vibe_studio.api import simulated

        app.include_router(simulated.router)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   include_in_schema=False)
    def _api_not_found(path: str) -> JSONResponse:
        err = ApiError(404, "not_found", "Endereço da API não encontrado")
        return JSONResponse(err.to_problem(), status_code=404, media_type=PROBLEM_JSON)

    dist = settings.web_dist
    if dist.is_dir():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
        root = dist.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


def __getattr__(name: str) -> FastAPI:
    """`vibe_studio.main:app` criado sob demanda (import em testes não abre o banco padrão)."""
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
