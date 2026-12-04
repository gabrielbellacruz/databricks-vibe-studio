"""Paginação por cursor opaco (`?cursor=&limit=` → `{items, nextCursor}`); IDs UUIDv7 são ordenáveis."""

from __future__ import annotations

import base64
import re
from typing import Any

from sqlalchemy import Select
from sqlalchemy.orm import Session

from vibe_studio.errors import validation_error


def encode_cursor(last_id: str) -> str:
    return base64.urlsafe_b64encode(last_id.encode()).decode().rstrip("=")


_CURSOR_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
_ID_RE = re.compile(r"^[0-9a-f-]{36}$")


def decode_cursor(cursor: str) -> str:
    try:
        if not _CURSOR_RE.match(cursor):
            raise ValueError
        value = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        if not _ID_RE.match(value):
            raise ValueError
        return value
    except Exception:  # noqa: BLE001
        raise validation_error("Cursor inválido", "cursor") from None


def paginate(session: Session, stmt: Select, id_col: Any, *, cursor: str | None, limit: int,
             descending: bool = True) -> tuple[list[Any], str | None]:
    if cursor:
        last = decode_cursor(cursor)
        stmt = stmt.where(id_col < last if descending else id_col > last)
    stmt = stmt.order_by(id_col.desc() if descending else id_col.asc()).limit(limit + 1)
    rows = list(session.scalars(stmt).all())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(rows[-1].id)
    return rows, next_cursor
