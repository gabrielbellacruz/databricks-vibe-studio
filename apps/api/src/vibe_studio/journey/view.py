"""View model do stepper (`GET /projects/{id}/journey`) e `allowedActions` do Project.

O frontend não recalcula regras: tudo (textos, etapas, ações habilitadas e motivos) vem daqui.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.db.models import Deployment, Project, PullRequest, Release
from vibe_studio.journey.machine import ROLE_LABELS, StateMachine, current_release, get_machine


@dataclass
class ActionView:
    id: str
    label: str
    enabled: bool
    disabled_reason: str | None = None


def _role_reason(m: StateMachine, action: str) -> str:
    roles = sorted(m.roles_for_action(action))
    return "Disponível para " + " ou ".join(ROLE_LABELS.get(r, r) for r in roles) + "."


def compute_actions(session: Session, project: Project, roles: set[str], user_email: str,
                    machine: StateMachine | None = None) -> list[ActionView]:
    m = machine or get_machine()
    out: list[ActionView] = []
    busy_turn = "O assistente ainda está trabalhando na mensagem anterior."
    busy_op = "Aguarde a ação em andamento terminar."
    release: Release | None = None
    for action in m.state_actions(project.state):
        label = m.actions[action]["label"]
        reason: str | None = None
        if not m.role_allows(action, roles):
            reason = _role_reason(m, action)
        elif action == "send_message":
            if project.active_turn_id:
                reason = busy_turn
        elif action in ("publish", "restore_version", "refresh_preview"):
            if project.active_turn_id:
                reason = busy_turn
            elif action == "publish" and project.active_operation_id:
                reason = busy_op
            elif not project.draft_version_id:
                reason = "Ainda não há uma versão do app."
        elif action in ("retry_setup", "retry_promotion", "retry_staging"):
            if project.active_operation_id:
                reason = busy_op
        elif action == "approve":
            if release is None:
                release = current_release(session, project)
            if release is not None and user_email in (release.publishers or []):
                if "admin" in roles:
                    reason = ("Você enviou esta versão. Como administrador(a) da área, você pode aprovar "
                              "em caráter excepcional informando uma justificativa.")
                else:
                    reason = "Quem enviou esta versão não pode aprová-la. Peça a outra pessoa do negócio."
            elif project.active_operation_id:
                reason = busy_op
        out.append(ActionView(action, label, reason is None, reason))
    return out


def allowed_actions(session: Session, project: Project, roles: set[str], user_email: str) -> list[str]:
    return [a.id for a in compute_actions(session, project, roles, user_email) if a.enabled]


def _latest_deployment(session: Session, project_id: str, env: str) -> Deployment | None:
    return session.scalar(select(Deployment).where(Deployment.project_id == project_id,
                                                   Deployment.environment == env)
                          .order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(1))


def _ready_url(session: Session, project_id: str, env: str) -> str | None:
    d = session.scalar(select(Deployment).where(Deployment.project_id == project_id,
                                                Deployment.environment == env,
                                                Deployment.status == "ready", Deployment.url.is_not(None))
                       .order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(1))
    return d.url if d else None


def build_journey(session: Session, project: Project, roles: set[str], user_email: str) -> dict[str, Any]:
    m = get_machine()
    st = m.states[project.state]
    current = int(st["stage"])
    completed = project.stage_completed_at or {}
    stages = []
    for s in m.stages:
        n = int(s["number"])
        if n < current:
            status = "done"
        elif n == current:
            status = st["stageStatus"]
        else:
            status = "upcoming"
        stages.append({"number": n, "id": s["id"], "label": s["label"], "description": s["description"],
                       "status": status, "completedAt": completed.get(str(n)) if status == "done" else None})

    rel = current_release(session, project)
    pr_url = None
    if rel is not None:
        pr = session.scalar(select(PullRequest).where(PullRequest.release_id == rel.id)
                            .order_by(PullRequest.updated_at.desc()).limit(1))
        pr_url = pr.url if pr else None

    actions = compute_actions(session, project, roles, user_email, m)
    last_error = project.last_error or None
    from vibe_studio.databricks.federation import PENDING_DETAIL, PENDING_TITLE, is_pending

    notices = []
    credential_failure = False
    if project.state == "staging_failed":
        from vibe_studio.github.sync import CREDENTIAL_MESSAGE

        dep = session.scalar(select(Deployment).where(Deployment.project_id == project.id,
                                                      Deployment.environment == "staging")
                             .order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(1))
        credential_failure = dep is not None and dep.message == CREDENTIAL_MESSAGE
    if is_pending(project.deploy_identities) or credential_failure:  # C5b: aviso não bloqueante
        notices.append({"kind": "deploy_credentials_pending", "title": PENDING_TITLE, "detail": PENDING_DETAIL})
    return {
        "projectId": project.id,
        "state": project.state,
        "currentStage": current,
        "title": st["title"],
        "whatNow": st["whatNow"],
        "nextSteps": list(st["nextSteps"]),
        "waitingOn": st["waitingOn"],
        "releaseNumber": project.current_release_number,
        "liveVersionNumber": project.live_version_number,
        "stages": stages,
        "actions": [{"id": a.id, "label": a.label, "enabled": a.enabled,
                     **({"disabledReason": a.disabled_reason} if a.disabled_reason else {})} for a in actions],
        "links": {
            "previewUrl": _ready_url(session, project.id, "dev"),
            "stagingUrl": _ready_url(session, project.id, "staging"),
            "prodUrl": _ready_url(session, project.id, "prod"),
            "pullRequestUrl": pr_url,
            "repoUrl": project.repo_url,
        },
        "notices": notices,
        "lastError": last_error,
    }
