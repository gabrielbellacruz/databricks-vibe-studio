"""Ciclo de vida de turns: iniciar (POST /messages), cancelar, agendar e listar eventos."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.agent import runner
from vibe_studio.agent.llm import llm_available
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Message, Project, Turn
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError
from vibe_studio.journey import machine as sm
from vibe_studio.journey.view import compute_actions
from vibe_studio.redaction import redact_text
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)

SECRET_MARKER = "[segredo removido]"
SECRET_NOTICE = ("Removemos algo que parecia uma senha ou token. Não compartilhe credenciais no chat; peça à TI "
                 "para configurá-las.")

_executor: ThreadPoolExecutor | None = None
_futures: set[Future] = set()
_flock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=get_settings().worker_threads, thread_name_prefix="vs-turn")
    return _executor


def schedule(turn_id: str) -> None:
    fut = _get_executor().submit(runner.run_turn, turn_id)
    with _flock:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _futures.discard(f))


def wait_all(timeout: float = 60) -> None:
    import concurrent.futures as cf

    while True:
        with _flock:
            pending = list(_futures)
        if not pending:
            return
        cf.wait(pending, timeout=timeout)


def shutdown() -> None:
    global _executor
    if _executor is not None:
        _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None


def _turn_busy() -> ApiError:
    return ApiError(409, "turn_in_progress", "O assistente ainda está trabalhando",
                    "Aguarde a resposta atual terminar ou cancele antes de enviar outra mensagem.")


def start_turn(session: Session, user: CurrentUser, project: Project, roles: set[str], text: str,
               obo_token: str | None = None, *, check_actions: bool = True) -> tuple[Message, Turn]:
    """Valida estado/papel, cria a mensagem do usuário e o Turn (queued). Não faz commit nem agenda."""
    m = sm.get_machine()
    if project.active_turn_id:
        active = session.get(Turn, project.active_turn_id)
        if active is not None and active.status in ("queued", "running"):
            raise _turn_busy()
    if check_actions:
        if "send_message" not in m.state_actions(project.state):
            raise sm.invalid_transition(m, project, "change_started")
        action = next(a for a in compute_actions(session, project, roles, user.email, m) if a.id == "send_message")
        if not action.enabled:
            if not m.role_allows("send_message", roles):
                raise ApiError(403, "forbidden_role", "Sem permissão", action.disabled_reason)
            raise ApiError(409, "invalid_transition", "Ação indisponível neste momento", action.disabled_reason)
    if not llm_available(get_settings()):
        raise ApiError(503, "llm_unavailable", "Assistente indisponível",
                       "O assistente ainda não foi configurado nesta instalação. Fale com a tecnologia.")
    if not project.draft_version_id:
        raise ApiError(409, "invalid_transition", "Projeto ainda sem versão",
                       "Aguarde o projeto terminar de ser preparado.")
    if project.state == "live":
        sm.fire(session, project, "change_started", actor=user.email, roles=roles)
    # C6: segredo digitado no chat é redigido na entrada (nunca persiste nem vai ao modelo)
    clean = redact_text(text, SECRET_MARKER)
    msg = Message(project_id=project.id, role="user", content=clean, author=user.email)
    session.add(msg)
    session.flush()
    if clean != text:
        session.add(Message(project_id=project.id, role="system", author="sistema", content=SECRET_NOTICE))
    turn = Turn(project_id=project.id, user_message_id=msg.id, status="queued",
                base_version_id=project.draft_version_id, created_by=user.email)
    session.add(turn)
    session.flush()
    msg.turn_id = turn.id
    project.active_turn_id = turn.id
    runner.register_turn(turn.id, obo_token)
    return msg, turn


def cancel_turn(session: Session, project: Project, turn: Turn) -> Turn:
    if turn.status not in ("queued", "running"):
        raise ApiError(409, "invalid_transition", "Nada para cancelar", "Este pedido já terminou.")
    turn.cancel_requested = True
    runner.request_cancel(turn.id)
    if turn.status == "queued" and turn.started_at is None:
        # Ainda não começou: o worker verá cancel_requested e não executa; finalizamos aqui.
        turn.status, turn.finished_at = "cancelled", utcnow()
        if project.active_turn_id == turn.id:
            project.active_turn_id = None
    return turn


def latest_turns(session: Session, project_id: str, limit: int = 1) -> list[Turn]:
    return list(session.scalars(select(Turn).where(Turn.project_id == project_id)
                                .order_by(Turn.id.desc()).limit(limit)))
