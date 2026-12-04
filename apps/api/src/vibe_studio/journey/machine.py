"""Aplica contracts/state-machine.json (fonte da verdade) aos projetos.

- `StateMachine` carrega o JSON e resolve transições (incluindo o alvo especial `@origin`).
- `fire()` aplica um evento a um `Project`: valida estado e papel, registra `Activity`, atualiza datas das
  etapas e executa os efeitos (`start_next_cycle`, `abandon_release`, ...). Efeitos externos (GitHub)
  são delegados a `hooks` (T5).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.db.models import Activity, Project, Release
from vibe_studio.db.types import utcnow
from vibe_studio.errors import ApiError
from vibe_studio.redaction import redact

log = logging.getLogger(__name__)

ORIGIN = "@origin"
SYSTEM = "system"
GITHUB = "github"

# Evento disparado por usuário -> ação (state-machine.json `actions`) que define quais papéis podem.
EVENT_ACTION: dict[str, str] = {
    "retry_setup": "retry_setup",
    "publish_requested": "publish",
    "business_approved": "approve",
    "business_rejected": "reject",
    "retry_promotion": "retry_promotion",
    "retry_staging": "retry_staging",
    "change_started": "send_message",
}

# Linha do tempo (Activity) em linguagem de negócio, por evento.
EVENT_ACTIVITY: dict[str, tuple[str, str]] = {
    "repo_ready": ("project_ready", "Projeto pronto para construir"),
    "repo_failed": ("setup_failed", "Não foi possível preparar o projeto"),
    "retry_setup": ("setup_retried", "Nova tentativa de preparar o projeto"),
    "publish_requested": ("publish_requested", "Versão enviada para revisão"),
    "publish_succeeded": ("published", "Pedido de revisão aberto para a tecnologia"),
    "publish_failed": ("publish_failed", "Não foi possível enviar a versão para revisão"),
    "review_changes_requested": ("review_changes_requested", "A tecnologia pediu ajustes"),
    "feature_pr_merged": ("tech_review_approved", "Revisão técnica aprovada"),
    "feature_pr_closed": ("tech_review_closed", "O pedido de revisão foi fechado sem aprovação"),
    "staging_deployed": ("staging_deployed", "Versão disponível no ambiente de teste"),
    "staging_deploy_failed": ("staging_failed", "Falha ao instalar no ambiente de teste"),
    "business_approved": ("approved", "Negócio aprovou a versão"),
    "business_rejected": ("rejected", "Negócio pediu ajustes"),
    "release_pr_merged": ("promoted", "Versão enviada para o ambiente oficial"),
    "promotion_failed": ("promotion_failed", "Não foi possível levar a versão ao ambiente oficial"),
    "prod_deployed": ("prod_deployed", "Versão no ar no ambiente oficial"),
    "prod_deploy_failed": ("prod_failed", "Falha na publicação oficial"),
    "retry_promotion": ("promotion_retried", "Nova tentativa de publicação oficial"),
    "retry_staging": ("staging_retried", "Nova tentativa de instalar no ambiente de teste"),
    "change_started": ("change_started", "Nova versão em construção"),
}

ROLE_LABELS = {
    "maker": "quem constrói o app",
    "tech_reviewer": "a revisão técnica",
    "business_approver": "quem aprova pelo negócio",
    "admin": "administradores da área",
}


@dataclass(frozen=True)
class Transition:
    from_state: str
    event: str
    to: str
    by: str
    effects: tuple[str, ...] = ()
    origin_states: tuple[str, ...] = ()


@dataclass
class Fired:
    """Resultado de `fire()`."""

    from_state: str
    to_state: str
    event: str
    effects: list[str] = field(default_factory=list)


class StateMachine:
    def __init__(self, spec: dict[str, Any]):
        self.spec = spec
        self.stages: list[dict[str, Any]] = spec["stages"]
        self.states: dict[str, dict[str, Any]] = spec["states"]
        self.actions: dict[str, dict[str, Any]] = spec["actions"]
        self.initial_state: str = spec["initialState"]
        self.branching: dict[str, str] = spec.get("branching", {})
        self._by_key: dict[tuple[str, str], Transition] = {}
        for t in spec["transitions"]:
            tr = Transition(t["from"], t["event"], t["to"], t.get("by", SYSTEM), tuple(t.get("effects", [])),
                            tuple(t.get("originStates", [])))
            self._by_key[(tr.from_state, tr.event)] = tr
        self.events = {t.event for t in self._by_key.values()}

    @classmethod
    def load(cls, path: Path) -> StateMachine:
        return cls(json.loads(path.read_text(encoding="utf-8")))

    # --- consultas -------------------------------------------------------------------------------------
    def transition(self, state: str, event: str) -> Transition | None:
        return self._by_key.get((state, event))

    def accepts(self, state: str, event: str) -> bool:
        return (state, event) in self._by_key

    def stage_of(self, state: str) -> int:
        return int(self.states[state]["stage"])

    def state_actions(self, state: str) -> list[str]:
        return list(self.states[state]["actions"])

    def roles_for_action(self, action: str) -> set[str]:
        return set(self.actions[action]["roles"])

    def role_allows(self, action: str, roles: set[str]) -> bool:
        return bool(self.roles_for_action(action) & roles)

    def branch(self, kind: str, n: int) -> str:
        return self.branching.get(kind, f"{kind}/v{{N}}").replace("{N}", str(n))

    def resolve_target(self, tr: Transition, project: Project) -> str:
        if tr.to != ORIGIN:
            return tr.to
        origin = project.state_before_publish
        if origin in tr.origin_states:
            return origin
        # Origem desconhecida/inválida: volta para o primeiro estado de origem permitido (building).
        log.warning("estado de origem inválido %r para %s/%s; usando %s", origin, tr.from_state, tr.event,
                    tr.origin_states[0] if tr.origin_states else "building")
        return tr.origin_states[0] if tr.origin_states else "building"


@lru_cache
def get_machine() -> StateMachine:
    from vibe_studio.settings import get_settings

    return StateMachine.load(get_settings().contracts_dir / "state-machine.json")


def invalid_transition(machine: StateMachine, project: Project, event: str) -> ApiError:
    st = machine.states[project.state]
    action = EVENT_ACTION.get(event)
    what = machine.actions[action]["label"] if action else "fazer isso"
    return ApiError(409, "invalid_transition", "Ação indisponível neste momento",
                    f"Não é possível \"{what}\" agora. Situação atual: {st['title']}.",
                    extra={"state": project.state})


def fire(session: Session, project: Project, event: str, *, actor: str, roles: set[str] | None = None,
         details: dict[str, Any] | None = None, machine: StateMachine | None = None,
         title: str | None = None) -> Fired:
    """Aplica `event` ao projeto. Lança `ApiError` 409 (estado) ou 403 (papel). Não faz commit.

    `roles=None` significa evento de sistema/GitHub (sem checagem de papel). Eventos `by=user` exigem
    `roles` com algum papel da ação correspondente.
    """
    m = machine or get_machine()
    tr = m.transition(project.state, event)
    if tr is None:
        raise invalid_transition(m, project, event)
    if tr.by == "user":
        action = EVENT_ACTION.get(event)
        if roles is None or action is None or not m.role_allows(action, roles):
            needed = ", ".join(ROLE_LABELS.get(r, r) for r in sorted(m.roles_for_action(action or "")))
            raise ApiError(403, "forbidden_role", "Sem permissão",
                           f"Esta ação é permitida para: {needed}.")

    from_state = project.state
    to_state = m.resolve_target(tr, project)
    now = utcnow()

    if event == "publish_requested":
        project.state_before_publish = from_state
    elif from_state == "publishing":
        project.state_before_publish = None

    project.state = to_state
    project.state_changed_at = now
    _update_stage_dates(m, project, to_state, now)
    # Toda transição limpa o erro; quem trata falhas chama `set_error()` depois de `fire()`.
    project.last_error = None

    from vibe_studio import hooks

    for eff in tr.effects:
        release_number = project.current_release_number
        _apply_effect(session, project, eff, now)
        hooks.after_effect(session, project, eff, release_number)

    kind, default_title = EVENT_ACTIVITY.get(event, (event, event))
    session.add(Activity(project_id=project.id, actor=actor, kind=kind, title=title or default_title,
                         details=redact({"event": event, "from": from_state, "to": to_state,
                                         **(details or {})})))
    log.info("projeto %s: %s --%s--> %s (por %s)", project.id, from_state, event, to_state, actor)
    return Fired(from_state, to_state, event, list(tr.effects))


def try_fire(session: Session, project: Project, event: str, *, actor: str,
             details: dict[str, Any] | None = None, title: str | None = None) -> Fired | None:
    """Versão idempotente para o Syncer: aplica só se o estado atual aceitar o evento."""
    m = get_machine()
    if not m.accepts(project.state, event):
        return None
    return fire(session, project, event, actor=actor, details=details, machine=m, title=title)


def set_error(project: Project, title: str, detail: str | None = None) -> None:
    project.last_error = redact({"title": title, "detail": detail or "", "at": utcnow().isoformat()})


def _update_stage_dates(m: StateMachine, project: Project, to_state: str, now: Any) -> None:
    stage = m.stage_of(to_state)
    done = dict(project.stage_completed_at or {})
    iso = now.isoformat()
    for s in m.stages:
        n = int(s["number"])
        key = str(n)
        if n < stage:
            done.setdefault(key, iso)
        elif n == stage and m.states[to_state]["stageStatus"] == "done":
            done[key] = iso
        else:
            done.pop(key, None)
    project.stage_completed_at = done


def current_release(session: Session, project: Project) -> Release | None:
    return session.scalar(select(Release).where(Release.project_id == project.id,
                                                Release.number == project.current_release_number))


def _apply_effect(session: Session, project: Project, effect: str, now: Any) -> None:
    """Parte de banco dos efeitos. A parte externa (tag no GitHub, re-run de workflow) fica em hooks."""
    rel = current_release(session, project)
    if effect == "abandon_release":
        if rel is not None:
            rel.state = "abandoned"
    elif effect == "tag_release":
        if rel is not None:
            rel.state = "live"
            rel.live_at = now
        project.live_version_number = project.current_release_number
        if rel is not None and rel.version_id:
            project.published_version_id = rel.version_id
    elif effect == "start_next_cycle":
        project.current_release_number = (project.current_release_number or 1) + 1
    elif effect in ("rerun_prod_workflow", "rerun_staging_workflow"):
        pass  # externo: executado pelas operações retry_promotion/retry_staging (github/publishing.py)
    else:
        log.warning("efeito desconhecido: %s", effect)
