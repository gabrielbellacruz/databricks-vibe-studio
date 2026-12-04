from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from vibe_studio.auth import CurrentUser, resolve_user
from vibe_studio.db import session as dbs


def get_db() -> Iterator[Session]:
    """Sessão por requisição. Rotas que alteram dados chamam `db.commit()` explicitamente (antes de
    agendar trabalho em background); o que não for commitado é descartado."""
    s = dbs.new_session()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


def current_user(request: Request) -> CurrentUser:
    user = resolve_user(request)
    request.state.user = user
    return user


DB = Depends(get_db)
User = Depends(current_user)
