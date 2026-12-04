"""Rotas do modo simulado (VS_SIMULATE_INTEGRATIONS=true). O router SÓ é registrado nesse modo (main.py):
em produção as rotas não existem; as checagens internas continuam como defesa em profundidade."""

from __future__ import annotations

import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.api.deps import DB, User
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import AppVersion, PullRequest
from vibe_studio.errors import ApiError, not_found
from vibe_studio.github import publishing as svc
from vibe_studio.services.access import get_project
from vibe_studio.services.versions import load_files
from vibe_studio.settings import get_settings

router = APIRouter(prefix="/api", tags=["simulated"])


@router.get("/_simulated-preview/{projectId}", include_in_schema=False)
def simulated_preview(projectId: str, user: CurrentUser = User, db: Session = DB) -> HTMLResponse:
    """Somente VS_SIMULATE_INTEGRATIONS: página simples no lugar do app dev (para a UI local)."""
    if not get_settings().simulate_integrations:
        raise not_found()
    p, _ = get_project(db, user, projectId)
    v = db.get(AppVersion, p.draft_version_id) if p.draft_version_id else None
    files = load_files(db, v.id) if v else {}
    page = files.get("client/src/pages/Inicio.tsx", b"").decode("utf-8", errors="replace")
    body = (f"<h1>{html.escape(p.name)}</h1><p>Prévia simulada da versão {v.number if v else '-'}: "
            f"{html.escape(v.summary or '') if v else ''}</p><pre>{html.escape(page[:4000])}</pre>")
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>Prévia</title><body>{body}</body>")


@router.post("/_simulated-github/{projectId}/{action}", include_in_schema=False)
def simulated_github(projectId: str, action: str, comment: str = "", user: CurrentUser = User,
                     db: Session = DB) -> dict:
    """Somente VS_SIMULATE_INTEGRATIONS: faz o papel do time de TI/CI no GitHub simulado.

    Ações: approve, request_changes, merge, close, fail_next_staging, fail_next_prod.
    """
    from vibe_studio.github.client import github
    from vibe_studio.github.fake import FakeGitHub
    from vibe_studio.github.sync import sync_project

    if not get_settings().simulate_integrations:  # antes de tocar no GitHub: fora da simulação a rota não existe
        raise not_found()
    gh = github()
    if not isinstance(gh, FakeGitHub):
        raise not_found()
    p, _ = get_project(db, user, projectId)
    full = svc.repo_of(p)
    if action in ("fail_next_staging", "fail_next_prod"):
        gh.run_conclusion["deploy-staging.yml" if action.endswith("staging") else "deploy-prod.yml"] = "failure"
        return {"ok": True}
    pr = db.scalar(select(PullRequest).where(PullRequest.project_id == p.id, PullRequest.kind == "feature_to_release",
                                             PullRequest.state == "open").order_by(PullRequest.number.desc()).limit(1))
    if pr is None:
        raise ApiError(409, "invalid_transition", "Nenhum pedido de revisão aberto")
    if action == "approve":
        gh.review(full, pr.number, "APPROVED", comment)
    elif action == "request_changes":
        gh.review(full, pr.number, "CHANGES_REQUESTED", comment or "Ajuste os textos da página.")
    elif action == "merge":
        gh.merge(full, pr.number)
    elif action == "close":
        gh.close(full, pr.number)
    else:
        raise not_found()
    sync_project(db, p)
    db.commit()
    return {"ok": True, "state": p.state}
