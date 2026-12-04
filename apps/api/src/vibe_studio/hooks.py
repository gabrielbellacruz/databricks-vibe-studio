"""Pontos de integração entre a API base (T4) e os módulos de integração (T5 GitHub, T6 agente, T7 preview).

Cada módulo registra sua implementação na inicialização (`vibe_studio.main.create_app`). Os padrões aqui
não fazem nada externo, exceto `setup_project`, que falha com mensagem clara (ou simula, em dev).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from vibe_studio.db.models import Project
    from vibe_studio.operations import OpContext

log = logging.getLogger(__name__)

# (ctx) -> dict: cria repo a partir do template, importa a versão 1 e preenche project.repo_*.
# Deve lançar exceção em caso de falha (o runner aplica `repo_failed`).
SetupFn = Callable[["OpContext"], dict[str, Any] | None]
# (session, project, actor) -> None: lê PRs/workflows/apps e aplica eventos (Syncer, T5/T7).
SyncFn = Callable[["Session", "Project", str], None]
# (session, project, effect, release_number) -> None: parte externa de efeitos da state machine.
EffectFn = Callable[["Session", "Project", str, int], None]
# (session, project) -> None: chamado ao arquivar (ex.: parar o app dev, T7).
ArchiveFn = Callable[["Session", "Project"], None]


def _setup_not_configured(ctx: OpContext) -> dict[str, Any] | None:
    from vibe_studio.errors import ApiError

    raise ApiError(503, "github_error", "Integração com o GitHub não configurada",
                   "A plataforma ainda não tem acesso ao GitHub. Fale com a equipe de tecnologia.")


# (project_id, table_full_name, limit, obo_token|None) -> {"columns": [...], "rows": [[...]]} | None  (T7)
SampleFn = Callable[[str, str, int, "str | None"], "dict[str, Any] | None"]
# (session, project, version_id, actor) -> (deployment_id, status) | None: pede a prévia da versão (T7)
PreviewFn = Callable[["Session", "Project", str, str], "tuple[str, str] | None"]

setup_project: SetupFn = _setup_not_configured
sample_table: SampleFn | None = None
preview_hooks: list[PreviewFn] = []
sync_project_hooks: list[SyncFn] = []
effect_hooks: list[EffectFn] = []
archive_hooks: list[ArchiveFn] = []


def sync_project(session: Session, project: Project, actor: str) -> None:
    for fn in sync_project_hooks:
        fn(session, project, actor)


def after_effect(session: Session, project: Project, effect: str, release_number: int) -> None:
    for fn in effect_hooks:
        fn(session, project, effect, release_number)


def on_archive(session: Session, project: Project) -> None:
    for fn in archive_hooks:
        try:
            fn(session, project)
        except Exception:
            log.exception("hook de arquivamento falhou para %s", project.id)


def reset() -> None:
    """Restaura padrões (testes)."""
    global setup_project, sample_table
    setup_project = _setup_not_configured
    sample_table = None
    preview_hooks.clear()
    sync_project_hooks.clear()
    effect_hooks.clear()
    archive_hooks.clear()
