"""
Database engine and session management.

Uses SQLite for Phase 1 (Phase 0 decision), but the schema is written in
plain SQLAlchemy without SQLite-specific features so migrating to Postgres
later is a connection-string change, not a rewrite.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    connect_args = {}
    if settings.database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    return create_engine(settings.database_url, connect_args=connect_args, future=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db() -> None:
    """Create all tables. Safe to call repeatedly (no-op if already created)."""
    # Import models here so they're registered on Base.metadata before create_all.
    from app.models import video_asset  # noqa: F401
    from app.models import transcript  # noqa: F401
    from app.models import candidate  # noqa: F401
    from app.models import creation  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: yields a request-scoped session."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager for scripts/tests that aren't inside a FastAPI request."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
