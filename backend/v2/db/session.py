"""SQLAlchemy 2.0 engine and session factory (SQLite WAL dev -> PostgreSQL prod)."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from v2.config import get_database_url


class Base(DeclarativeBase):
    """Declarative base for SeasonShield v2 ORM models."""


def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def create_v2_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_database_url()
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite:"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, connect_args=connect_args, future=True, pool_pre_ping=True)
    if url.startswith("sqlite:"):
        event.listen(engine, "connect", _configure_sqlite)
    return engine


_cached_url: str | None = None
_cached_engine: Engine | None = None
_cached_sessionmaker: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _cached_url, _cached_engine, _cached_sessionmaker
    url = get_database_url()
    if _cached_engine is None or _cached_url != url:
        if _cached_engine is not None:
            _cached_engine.dispose()
        _cached_engine = create_v2_engine(url)
        _cached_sessionmaker = sessionmaker(
            bind=_cached_engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        _cached_url = url
    return _cached_engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _cached_sessionmaker is not None
    return _cached_sessionmaker


def reset_engine_cache() -> None:
    """Dispose cached engine/sessionmaker (used in tests switching DB URL)."""
    global _cached_url, _cached_engine, _cached_sessionmaker
    if _cached_engine is not None:
        _cached_engine.dispose()
    _cached_url = None
    _cached_engine = None
    _cached_sessionmaker = None


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()
