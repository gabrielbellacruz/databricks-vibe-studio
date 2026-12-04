"""Engine/sessões. SQLite (dev/testes), Postgres por URL ou Lakebase com token OAuth rotativo (R5)."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

log = logging.getLogger(__name__)

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None
_lock = threading.Lock()


class _LakebaseToken:
    """Token OAuth do Lakebase (1 h). Renovado sob demanda a cada 30 min, no `do_connect` do pool."""

    REFRESH_SECONDS = 30 * 60

    def __init__(self, endpoint: str):
        self.endpoint = endpoint
        self._token: str | None = None
        self._at = 0.0
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            if self._token is None or time.monotonic() - self._at > self.REFRESH_SECONDS:
                from databricks.sdk import WorkspaceClient

                self._token = WorkspaceClient().postgres.generate_database_credential(
                    endpoint=self.endpoint).token
                self._at = time.monotonic()
            return self._token


def _lakebase_url() -> tuple[URL, _LakebaseToken]:
    """PGHOST/PGUSER/PGDATABASE vêm do recurso `postgres` do app. O endpoint (para gerar o token OAuth) NÃO é
    injetado pelo recurso: o instalador grava LAKEBASE_ENDPOINT (ou VS_LAKEBASE_ENDPOINT) no app.yaml."""
    endpoint = os.environ.get("LAKEBASE_ENDPOINT") or os.environ.get("VS_LAKEBASE_ENDPOINT")
    missing = [k for k in ("PGHOST", "PGDATABASE", "PGUSER") if not os.environ.get(k)]
    if not endpoint:
        missing.append("LAKEBASE_ENDPOINT")
    if missing:
        raise RuntimeError(f"VS_DATABASE_URL=lakebase exige o recurso postgres do app e o endpoint (faltando: {missing})")
    url = URL.create("postgresql+psycopg", username=os.environ["PGUSER"], host=os.environ["PGHOST"],
                     port=int(os.environ.get("PGPORT", "5432")), database=os.environ["PGDATABASE"],
                     query={"sslmode": os.environ.get("PGSSLMODE", "require")})
    return url, _LakebaseToken(endpoint)


def make_engine(database_url: str, schema: str | None = None) -> Engine:
    if database_url.startswith("sqlite"):
        if database_url in ("sqlite://", "sqlite:///:memory:"):
            # Uma conexão compartilhada entre threads faria o rollback de uma requisição desfazer o
            # trabalho do worker de operações. Use um arquivo (ex.: sqlite:///./vibe-studio.db).
            raise ValueError("SQLite em memória não é suportado; use um arquivo")
        engine = create_engine(database_url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return engine

    token: _LakebaseToken | None = None
    if database_url == "lakebase":
        url: URL | str
        url, token = _lakebase_url()
    else:
        url = database_url
    engine = create_engine(url, pool_size=5, max_overflow=10, pool_pre_ping=True, pool_recycle=1800)

    if token is not None:
        @event.listens_for(engine, "do_connect")
        def _inject_token(dialect, conn_rec, cargs, cparams):
            cparams["password"] = token.get()

    if schema:
        @event.listens_for(engine, "connect")
        def _search_path(dbapi_conn, _):
            with dbapi_conn.cursor() as cur:
                cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                cur.execute(f'SET search_path TO "{schema}"')
            dbapi_conn.commit()

    return engine


def configure(database_url: str, schema: str | None = None, migrate: bool = True) -> Engine:
    """(Re)configura engine global e aplica migrações Alembic até `head`."""
    global _engine, _factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = make_engine(database_url, schema if not database_url.startswith("sqlite") else None)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False)
    if migrate:
        run_migrations(_engine)
    return _engine


def run_migrations(engine: Engine) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("banco não configurado: chame db.session.configure()")
    return _engine


def new_session() -> Session:
    if _factory is None:
        raise RuntimeError("banco não configurado: chame db.session.configure()")
    return _factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Sessão transacional para trabalho em background (commit no fim, rollback em erro)."""
    s = new_session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def ping() -> bool:
    try:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        log.warning("db ping falhou")
        return False
