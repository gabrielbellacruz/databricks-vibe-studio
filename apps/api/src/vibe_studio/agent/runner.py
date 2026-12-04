"""Execução de um turn do agente (§7.2) em background.

Loop manual de tool use com streaming: cada resposta do modelo vira eventos (`assistant_delta`,
`tool_call`, `file_changed`), as ferramentas rodam sobre o rascunho em memória e, ao final, se houve
mudança, nasce uma nova `AppVersion` (source=agent) e a prévia é solicitada (hook do T7).
Limites: `VS_AGENT_MAX_ITERATIONS` (25 rodadas), `VS_AGENT_MAX_TOOL_CALLS` (100) e `VS_AGENT_MAX_SECONDS`
(600). `finish` nunca é bloqueado pelo limite. Cancelável.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from vibe_studio import hooks
from vibe_studio.agent import checks
from vibe_studio.agent.llm import LLMError, get_llm
from vibe_studio.agent.paths import WritePolicy
from vibe_studio.agent.prompt import build_system
from vibe_studio.agent.tools import (
    TOOL_DEFS,
    DataSourceInfo,
    ToolContext,
    ToolError,
    Workspace,
    execute,
    tool_label,
)
from vibe_studio.db import session as dbs
from vibe_studio.db.models import DataSource, Message, Project, Turn, TurnEvent
from vibe_studio.db.types import utcnow
from vibe_studio.redaction import redact, redact_text
from vibe_studio.services.versions import create_version, load_files
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)

# Tokens OBO por turn: só em memória, removidos ao fim do turn (C6). Nunca persistidos nem enviados ao LLM.
_obo_tokens: dict[str, str] = {}
_cancel_events: dict[str, threading.Event] = {}
_lock = threading.Lock()

STATUS_LABELS = {"queued": "Na fila", "running": "Trabalhando no seu pedido", "succeeded": "Concluído",
                 "failed": "Não deu certo", "cancelled": "Cancelado"}


def register_turn(turn_id: str, obo_token: str | None) -> threading.Event:
    with _lock:
        ev = _cancel_events.setdefault(turn_id, threading.Event())
        if obo_token:
            _obo_tokens[turn_id] = obo_token
    return ev


def request_cancel(turn_id: str) -> None:
    with _lock:
        _cancel_events.setdefault(turn_id, threading.Event()).set()


def _cleanup(turn_id: str) -> None:
    with _lock:
        _obo_tokens.pop(turn_id, None)
        _cancel_events.pop(turn_id, None)


class EventWriter:
    """Grava TurnEvents com `seq` crescente; agrupa `assistant_delta` (≥0,25 s ou ≥120 caracteres)."""

    def __init__(self, turn_id: str):
        self.turn_id = turn_id
        with dbs.session_scope() as s:
            self.seq = s.scalar(select(func.max(TurnEvent.seq)).where(TurnEvent.turn_id == turn_id)) or 0
        self._buf: list[str] = []
        self._buf_at = time.monotonic()

    def emit(self, type_: str, data: dict[str, Any]) -> int:
        self.flush()
        return self._write(type_, data)

    def _write(self, type_: str, data: dict[str, Any]) -> int:
        self.seq += 1
        with dbs.session_scope() as s:
            s.add(TurnEvent(turn_id=self.turn_id, seq=self.seq, type=type_, data=redact(data)))
        return self.seq

    def delta(self, text: str) -> None:
        if not self._buf:
            self._buf_at = time.monotonic()
        self._buf.append(text)
        if sum(map(len, self._buf)) >= 120 or time.monotonic() - self._buf_at >= 0.25:
            self.flush()

    def flush(self) -> None:
        if self._buf:
            text, self._buf = "".join(self._buf), []
            self._write("assistant_delta", {"text": text})


@dataclass
class _Loaded:
    project_id: str
    project_name: str
    base_version_id: str | None
    files: dict[str, bytes]
    data_sources: list[DataSourceInfo]
    history: list[dict[str, Any]]
    user_text: str
    actor: str


def _load(turn_id: str) -> _Loaded:
    settings = get_settings()
    with dbs.session_scope() as s:
        t = s.get(Turn, turn_id)
        p = s.get(Project, t.project_id)
        files = load_files(s, t.base_version_id) if t.base_version_id else {}
        ds = s.scalars(select(DataSource).where(DataSource.project_id == p.id).order_by(DataSource.table_full_name))
        sources = [DataSourceInfo(d.table_full_name, list(d.columns_snapshot or [])) for d in ds]
        user_msg = s.get(Message, t.user_message_id)
        prev = s.scalars(select(Message).where(Message.project_id == p.id, Message.id < t.user_message_id)
                         .order_by(Message.id.desc()).limit(settings.agent_history_messages)).all()
        history = _history(list(reversed(prev)))
        t.status, t.started_at = "running", utcnow()
        return _Loaded(p.id, p.name, t.base_version_id, files, sources, history, user_msg.content,
                       t.created_by or user_msg.author or "system")


def _history(msgs: list[Message]) -> list[dict[str, Any]]:
    """Histórico do chat como mensagens alternadas user/assistant (mensagens de sistema viram dado)."""
    out: list[dict[str, Any]] = []
    for m in msgs:
        if m.role == "system":
            role, text = "user", f"<data>\nAviso da plataforma ou da revisão: {m.content}\n</data>"
        else:
            role, text = m.role, m.content
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def run_turn(turn_id: str) -> None:
    """Ponto de entrada do worker. Nunca propaga exceção (o turn termina failed)."""
    settings = get_settings()
    with dbs.session_scope() as s:
        t = s.get(Turn, turn_id)
        if t is None or t.status != "queued" or t.cancel_requested:
            _cleanup(turn_id)
            return
    cancel = register_turn(turn_id, None)
    events = EventWriter(turn_id)
    try:  # BUG-K: colunas que não vieram no PUT /data-sources são relidas com o OBO deste turn
        from vibe_studio.services.data_sources import refresh_missing_columns

        with dbs.session_scope() as s:
            pid = s.get(Turn, turn_id).project_id
        refresh_missing_columns(pid, _obo_tokens.get(turn_id))
    except Exception:  # noqa: BLE001
        log.warning("não foi possível reler colunas pendentes")
    try:
        loaded = _load(turn_id)
    except Exception:
        log.exception("falha ao carregar turn %s", turn_id)
        _finish(turn_id, events, "failed", error=("Não consegui começar", "Tente novamente."))
        return
    events.emit("status", {"status": "running", "label": STATUS_LABELS["running"]})

    manifest = loaded.files.get("vibe.project.json")
    ws = Workspace(loaded.files, WritePolicy.from_manifest(manifest))
    token = _obo_tokens.get(turn_id)

    def sample(full_name: str, limit: int) -> dict[str, Any] | None:
        if hooks.sample_table is None:
            return None
        try:
            return hooks.sample_table(loaded.project_id, full_name, limit, token)
        except Exception:  # noqa: BLE001 - R4: degrada para só-schema
            log.warning("amostra de %s indisponível", full_name)
            return None

    deep = None
    if settings.agent_node_modules:
        nm = settings.agent_node_modules
        deep = lambda files: checks.deep_checks(files, nm)
    ctx = ToolContext(ws, loaded.data_sources, sample=sample, deep_check=deep)

    system = build_system(ws, loaded.data_sources, loaded.project_name)
    messages: list[dict[str, Any]] = loaded.history + [{"role": "user", "content": loaded.user_text}]
    started = time.monotonic()
    last_db_check = [0.0]

    def should_stop() -> bool:
        if cancel.is_set():
            return True
        now = time.monotonic()
        if now - last_db_check[0] > 2.0:
            last_db_check[0] = now
            with dbs.session_scope() as s:
                if s.scalar(select(Turn.cancel_requested).where(Turn.id == turn_id)):
                    cancel.set()
                    return True
        return False

    llm = get_llm(settings)
    tool_calls = 0
    iterations = 0
    final_text: list[str] = []
    note: str | None = None
    try:
        while True:
            if time.monotonic() - started > settings.agent_max_seconds:
                note = "Parei porque o tempo máximo de trabalho acabou. Peça para eu continuar se precisar."
                break
            iterations += 1
            result = llm.run(system=system, messages=messages, tools=TOOL_DEFS, on_text=events.delta,
                             should_stop=should_stop)
            events.flush()
            if result.cancelled or should_stop():
                _finish(turn_id, events, "cancelled")
                return
            messages.append({"role": "assistant", "content": result.content})
            text_blocks = [b.get("text", "") for b in result.content if b.get("type") == "text"]
            if text_blocks:
                final_text = text_blocks
            if result.stop_reason == "refusal":
                _finish(turn_id, events, "failed", error=("Não posso ajudar com esse pedido",
                                                          "Reformule o pedido com foco no app e nos dados."))
                return
            if result.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in result.content if b.get("type") == "tool_use"]
            if not tool_uses:
                break
            results = []
            for block in tool_uses:
                name, args, tid = block.get("name"), block.get("input") or {}, block.get("id")
                tool_calls += 1
                label = tool_label(str(name), args if isinstance(args, dict) else {})
                events.emit("tool_call", {"tool": name, "label": label, "status": "started"})
                if result.stop_reason == "max_tokens":
                    out, is_error = "A resposta foi cortada; grave arquivos menores ou em partes.", True
                elif tool_calls > settings.agent_max_tool_calls and name != "finish":
                    out, is_error = "Limite de passos atingido; finalize agora com finish.", True
                else:
                    try:
                        out, is_error = execute(ctx, str(name), args), False
                    except ToolError as e:
                        out, is_error = str(e), True
                    except Exception:
                        log.exception("ferramenta %s falhou", name)
                        out, is_error = "erro interno ao executar a ferramenta", True
                for path, change in ctx.file_events:
                    events.emit("file_changed", {"path": path, "change": change})
                ctx.file_events.clear()
                events.emit("tool_call", {"tool": name, "label": label, "status": "failed" if is_error else "finished"})
                res: dict[str, Any] = {"type": "tool_result", "tool_use_id": tid, "content": redact_text(out)}
                if is_error:
                    res["is_error"] = True
                results.append(res)
            messages.append({"role": "user", "content": results})
            if ctx.finished_summary is not None:
                break
            if iterations >= settings.agent_max_iterations or tool_calls > settings.agent_max_tool_calls:
                note = "Parei porque atingi o limite de passos deste pedido. Peça para eu continuar se precisar."
                break
            if iterations == settings.agent_max_iterations - 1:
                messages[-1]["content"].append(
                    {"type": "text", "text": "Aviso da plataforma: esta é a última rodada; conclua e chame finish."})
    except LLMError as e:
        _finish(turn_id, events, "failed", error=(e.title, e.detail))
        return
    except Exception:
        log.exception("turn %s falhou", turn_id)
        _finish(turn_id, events, "failed", error=("Algo deu errado", "Tente novamente em instantes."))
        return

    summary = ctx.finished_summary or ("\n\n".join(t for t in final_text if t.strip()) or None)
    reply = summary or "Pronto."
    if note:
        reply = f"{reply}\n\n{note}"
    try:
        deployment = _retry_stale(lambda: _complete(turn_id, events, ws, loaded, reply, summary))
    except Exception:
        log.exception("falha ao salvar o resultado do turn %s", turn_id)
        _finish(turn_id, events, "failed", error=("Não consegui salvar as alterações", "Tente novamente."))
        return
    if deployment is not None:
        events.emit("preview_status", {"deploymentId": deployment[0], "status": deployment[1]})
    _finish(turn_id, events, "succeeded")


def _retry_stale(fn, attempts: int = 4):
    """Repete em conflito de lock otimista do Project (row_version) com requisições concorrentes."""
    from sqlalchemy.orm.exc import StaleDataError

    for i in range(attempts):
        try:
            return fn()
        except StaleDataError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1))
    return None


def _complete(turn_id: str, events: EventWriter, ws: Workspace, loaded: _Loaded, reply: str,
              summary: str | None) -> tuple[str, str] | None:
    """Cria versão + mensagem do assistente numa transação; emite os eventos depois do commit.

    Retorna (deploymentId, status) da prévia, se algum hook de prévia (T7) a solicitou.
    """
    changes = ws.changes()
    version: dict[str, Any] | None = None
    deployment: tuple[str, str] | None = None
    with dbs.session_scope() as s:
        p = s.get(Project, loaded.project_id)
        t = s.get(Turn, turn_id)
        version_id = None
        if changes:
            v = create_version(s, p, ws.files, source="agent", created_by=loaded.actor,
                               summary=(summary or "Alterações do assistente")[:2000],
                               parent_id=loaded.base_version_id)
            version_id = v.id
            t.result_version_id = v.id
            version = {"versionId": v.id, "number": v.number, "summary": v.summary or ""}
        msg = Message(project_id=p.id, role="assistant", content=redact_text(reply), turn_id=turn_id,
                      version_id=version_id, author="assistente")
        s.add(msg)
        s.flush()
        message = {"messageId": msg.id, "content": msg.content}
        if version_id:
            for fn in hooks.preview_hooks:
                try:
                    deployment = fn(s, p, version_id, loaded.actor) or deployment
                except Exception:
                    log.exception("falha ao solicitar prévia")
    if version:
        events.emit("version_created", version)
    events.emit("assistant_message", message)
    return deployment


def _finish(turn_id: str, events: EventWriter, status: str, error: tuple[str, str] | None = None) -> None:
    try:
        events.flush()
        _retry_stale(lambda: _finish_db(turn_id, status, error))
        if error:
            events.emit("error", {"title": error[0], "detail": error[1]})
        events.emit("status", {"status": status, "label": STATUS_LABELS[status]})
        events.emit("done", {"status": status})
    except Exception:
        log.exception("falha ao finalizar turn %s", turn_id)
    finally:
        _cleanup(turn_id)


def _finish_db(turn_id: str, status: str, error: tuple[str, str] | None) -> None:
    with dbs.session_scope() as s:
        t = s.get(Turn, turn_id)
        if t is None:
            return
        t.status, t.finished_at = status, utcnow()
        if error:
            t.error = redact_text(f"{error[0]}: {error[1]}")
            s.add(Message(project_id=t.project_id, role="system", turn_id=turn_id, author="sistema",
                          content=f"{error[0]}. {error[1]}"))
        elif status == "cancelled":
            s.add(Message(project_id=t.project_id, role="system", turn_id=turn_id, author="sistema",
                          content="Pedido cancelado. Nenhuma alteração foi aplicada."))
        p = s.get(Project, t.project_id)
        if p is not None and p.active_turn_id == turn_id:
            p.active_turn_id = None
