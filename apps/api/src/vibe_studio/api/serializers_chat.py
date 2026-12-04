"""Serializers da conversa e dos arquivos (camelCase, conforme openapi.yaml)."""

from __future__ import annotations

from typing import Any

from vibe_studio.api.serializers import iso
from vibe_studio.db.models import AppVersion, Message, Turn, TurnEvent


def message_out(m: Message) -> dict[str, Any]:
    d = {"id": m.id, "role": m.role, "content": m.content, "turnId": m.turn_id, "versionId": m.version_id,
         "createdAt": iso(m.created_at)}
    if m.author:
        d["author"] = m.author
    return d


def turn_out(t: Turn) -> dict[str, Any]:
    d = {"id": t.id, "projectId": t.project_id, "status": t.status, "resultVersionId": t.result_version_id,
         "error": t.error, "createdAt": iso(t.created_at), "startedAt": iso(t.started_at),
         "finishedAt": iso(t.finished_at)}
    if t.user_message_id:
        d["userMessageId"] = t.user_message_id
    if t.base_version_id:
        d["baseVersionId"] = t.base_version_id
    return d


def event_out(e: TurnEvent) -> dict[str, Any]:
    return {"seq": e.seq, "type": e.type, "at": iso(e.at), "data": e.data or {}}


def version_out(v: AppVersion, draft_id: str | None) -> dict[str, Any]:
    d = {"id": v.id, "number": v.number, "parentId": v.parent_id, "source": v.source, "createdBy": v.created_by,
         "createdAt": iso(v.created_at), "commitSha": v.commit_sha, "isDraft": v.id == draft_id,
         "stats": v.stats or {}}
    if v.summary:
        d["summary"] = v.summary
    return d
