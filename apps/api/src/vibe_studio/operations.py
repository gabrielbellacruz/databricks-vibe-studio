"""Operações longas (202 + Operation) executadas em background (§1 princípio 4, §12).

- 1 operação ativa por projeto (`Project.active_operation_id`; 409 `operation_in_progress`).
- Handlers por `kind` registrados com `register()`; cada handler pode ter um `on_failure` que aplica o
  evento de falha na state machine (ex.: `repo_failed`).
- No startup, operações `pending/running` órfãs (container reiniciou) viram `failed` (`recover()`).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.db import session as dbs
from vibe_studio.db.models import Operation, Project
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError
from vibe_studio.redaction import redact, redact_text

log = logging.getLogger(__name__)

INTERRUPTED = "A operação foi interrompida (a plataforma reiniciou). Tente novamente."


@dataclass
class OpContext:
    operation_id: str
    project_id: str | None
    actor: str
    params: dict[str, Any]

    def progress(self, pct: int, step: str) -> None:
        with dbs.session_scope() as s:
            op = s.get(Operation, self.operation_id)
            if op is not None:
                op.progress = max(0, min(100, int(pct)))
                op.step = step

    def session(self):
        return dbs.session_scope()


Handler = Callable[[OpContext], dict[str, Any] | None]
FailureHandler = Callable[[Session, Project | None, OpContext, dict[str, Any]], None]


@dataclass
class _Registered:
    run: Handler
    on_failure: FailureHandler | None
    on_success: Callable[[Session, Project | None, OpContext, dict[str, Any] | None], None] | None
    after_commit: Callable[[OpContext], None] | None = None


_registry: dict[str, _Registered] = {}
_executor: ThreadPoolExecutor | None = None
_futures: set[Future] = set()
_futures_lock = threading.Lock()


def register(kind: str, run: Handler, *, on_success=None, on_failure: FailureHandler | None = None,
             after_commit: Callable[[OpContext], None] | None = None) -> None:
    _registry[kind] = _Registered(run, on_failure, on_success, after_commit)


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        from vibe_studio.settings import get_settings

        _executor = ThreadPoolExecutor(max_workers=get_settings().worker_threads, thread_name_prefix="vs-op")
    return _executor


def start(session: Session, *, kind: str, actor: str, project: Project | None = None,
          params: dict[str, Any] | None = None, step: str = "Na fila") -> Operation:
    """Cria a Operation (pending) e trava o projeto. O agendamento ocorre após o commit (`schedule`)."""
    if kind not in _registry:
        raise RuntimeError(f"operação sem handler: {kind}")
    if project is not None and project.active_operation_id:
        active = session.get(Operation, project.active_operation_id)
        if active is not None and active.status in ("pending", "running"):
            raise ApiError(409, "operation_in_progress", "Já existe uma ação em andamento",
                           "Aguarde a ação atual terminar antes de iniciar outra.",
                           extra={"operationId": active.id})
    op = Operation(kind=kind, project_id=project.id if project else None, status="pending", progress=0,
                   step=step, params=redact(params or {}), created_by=actor)
    session.add(op)
    session.flush()
    if project is not None:
        project.active_operation_id = op.id
    return op


def schedule(operation_id: str) -> Future:
    fut = _get_executor().submit(_execute, operation_id)
    with _futures_lock:
        _futures.add(fut)
    fut.add_done_callback(lambda f: _discard(f))
    return fut


def _discard(f: Future) -> None:
    with _futures_lock:
        _futures.discard(f)


def wait_all(timeout: float = 30) -> None:
    """Aguarda operações em andamento (testes e shutdown)."""
    import concurrent.futures as cf

    while True:
        with _futures_lock:
            pending = list(_futures)
        if not pending:
            return
        cf.wait(pending, timeout=timeout)


def _execute(operation_id: str) -> None:
    with dbs.session_scope() as s:
        op = s.get(Operation, operation_id)
        if op is None or op.status != "pending":
            return
        op.status, op.started_at = "running", utcnow()
        ctx = OpContext(op.id, op.project_id, op.created_by, dict(op.params or {}))
        kind = op.kind
    reg = _registry[kind]
    try:
        result = reg.run(ctx)
    except Exception as exc:  # noqa: BLE001
        _fail(ctx, kind, exc)
        return
    try:
        with dbs.session_scope() as s:
            op = s.get(Operation, operation_id)
            project = s.get(Project, ctx.project_id) if ctx.project_id else None
            if reg.on_success is not None:
                reg.on_success(s, project, ctx, result)
            op.status, op.progress, op.step = "succeeded", 100, "Concluído"
            op.result = redact(result) if result is not None else None
            op.finished_at = utcnow()
            if project is not None and project.active_operation_id == op.id:
                project.active_operation_id = None
    except Exception as exc:  # noqa: BLE001
        _fail(ctx, kind, exc)
        return
    if reg.after_commit is not None:
        try:
            reg.after_commit(ctx)
        except Exception:
            log.exception("after_commit da operação %s falhou", operation_id)


def problem_from_exception(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, ApiError):
        return exc.to_problem()
    return {"type": "about:blank", "title": "Algo deu errado", "status": 500, "code": "internal_error",
            "detail": redact_text(f"{type(exc).__name__}: {exc}")[:500]}


def _fail(ctx: OpContext, kind: str, exc: BaseException) -> None:
    if not isinstance(exc, ApiError):
        log.exception("operação %s (%s) falhou", ctx.operation_id, kind)
    else:
        log.warning("operação %s (%s) falhou: %s", ctx.operation_id, kind, exc.code)
    problem = problem_from_exception(exc)
    _mark_failed(ctx, kind, problem)


def _mark_failed(ctx: OpContext, kind: str, problem: dict[str, Any]) -> None:
    reg = _registry.get(kind)
    for attempt in range(3):
        try:
            with dbs.session_scope() as s:
                op = s.get(Operation, ctx.operation_id)
                project = s.get(Project, ctx.project_id) if ctx.project_id else None
                op.status, op.error, op.finished_at = "failed", problem, utcnow()
                op.step = problem.get("title")
                if project is not None and project.active_operation_id == op.id:
                    project.active_operation_id = None
                if reg is not None and reg.on_failure is not None:
                    reg.on_failure(s, project, ctx, problem)
            return
        except Exception:
            log.exception("falha ao registrar erro da operação %s (tentativa %d)", ctx.operation_id, attempt + 1)


def recover() -> int:
    """Marca como falhas as operações e turns órfãos de um processo anterior."""
    from vibe_studio.db.models import Turn

    with dbs.session_scope() as s:
        ops = s.scalars(select(Operation).where(Operation.status.in_(("pending", "running")))).all()
        items = [(OpContext(o.id, o.project_id, o.created_by, dict(o.params or {})), o.kind) for o in ops]
        turns = s.scalars(select(Turn).where(Turn.status.in_(("queued", "running")))).all()
        for t in turns:
            t.status, t.error, t.finished_at = "failed", INTERRUPTED, utcnow()
            p = s.get(Project, t.project_id)
            if p is not None and p.active_turn_id == t.id:
                p.active_turn_id = None
    problem = {"type": "about:blank", "title": "Operação interrompida", "status": 500,
               "code": "interrupted", "detail": INTERRUPTED}
    for ctx, kind in items:
        _mark_failed(ctx, kind, problem)
    return len(items)


def shutdown() -> None:
    global _executor
    if _executor is not None:
        _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None
