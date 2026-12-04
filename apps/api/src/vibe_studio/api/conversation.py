from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_studio.agent import turns as turn_svc
from vibe_studio.agent.runner import EventWriter
from vibe_studio.api.deps import DB, User
from vibe_studio.api.pagination import paginate
from vibe_studio.api.schemas import ApiModel
from vibe_studio.api.serializers_chat import event_out, message_out, turn_out
from vibe_studio.auth import CurrentUser
from vibe_studio.db.models import Message, Turn, TurnEvent
from vibe_studio.errors import not_found
from vibe_studio.services.access import get_project

router = APIRouter(tags=["conversation"])


class SendMessage(ApiModel):
    text: str = Field(min_length=1, max_length=8000)


def _turn(db: Session, project_id: str, turn_id: str) -> Turn:
    t = db.get(Turn, turn_id)
    if t is None or t.project_id != project_id:
        raise not_found("Pedido")
    return t


@router.get("/projects/{projectId}/messages", operation_id="listMessages")
def list_messages(projectId: str, cursor: str | None = None, limit: int = Query(50, ge=1, le=200),
                  user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    rows, nxt = paginate(db, select(Message).where(Message.project_id == p.id), Message.id, cursor=cursor,
                         limit=limit, descending=False)
    return {"items": [message_out(m) for m in rows], "nextCursor": nxt}


@router.post("/projects/{projectId}/messages", operation_id="sendMessage", status_code=202)
def send_message(projectId: str, body: SendMessage, request: Request, user: CurrentUser = User,
                 db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    msg, turn = turn_svc.start_turn(db, user, p, roles, body.text, obo_token=user.obo_token)
    db.commit()
    turn_svc.schedule(turn.id)
    return JSONResponse({"message": message_out(msg), "turn": turn_out(turn)}, status_code=202,
                        headers={"Location": f"/api/projects/{p.id}/turns/{turn.id}"})


@router.get("/projects/{projectId}/turns/{turnId}", operation_id="getTurn")
def get_turn(projectId: str, turnId: str, user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    return turn_out(_turn(db, p.id, turnId))


@router.get("/projects/{projectId}/turns/{turnId}/events", operation_id="listTurnEvents")
def list_events(projectId: str, turnId: str, after: int | None = Query(None, ge=0),
                user: CurrentUser = User, db: Session = DB) -> dict:
    p, _ = get_project(db, user, projectId)
    t = _turn(db, p.id, turnId)
    stmt = select(TurnEvent).where(TurnEvent.turn_id == t.id)
    if after is not None:
        stmt = stmt.where(TurnEvent.seq > after)
    rows = list(db.scalars(stmt.order_by(TurnEvent.seq).limit(500)))
    last = rows[-1].seq if rows else (after or 0)
    return {"items": [event_out(e) for e in rows], "turnStatus": t.status, "lastSeq": last}


@router.post("/projects/{projectId}/turns/{turnId}/cancel", operation_id="cancelTurn", status_code=202)
def cancel(projectId: str, turnId: str, user: CurrentUser = User, db: Session = DB) -> JSONResponse:
    p, roles = get_project(db, user, projectId)
    from vibe_studio.services.access import require

    require(roles, "maker", "tech_reviewer", "admin", detail="Só quem constrói o app pode cancelar o pedido.")
    t = turn_svc.cancel_turn(db, p, _turn(db, p.id, turnId))
    db.commit()
    if t.status == "cancelled":
        ev = EventWriter(t.id)
        ev.emit("status", {"status": "cancelled", "label": "Cancelado"})
        ev.emit("done", {"status": "cancelled"})
    return JSONResponse(turn_out(t), status_code=202)
