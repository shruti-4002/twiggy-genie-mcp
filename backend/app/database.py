"""SQLAlchemy 2.x engine, session management, and initialization helpers."""

from __future__ import annotations

import os
from collections.abc import Generator
from urllib.parse import urlparse

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def _build_engine_kwargs(database_url: str) -> dict:
    kwargs: dict = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    elif database_url.startswith("postgresql"):
        parsed = urlparse(database_url)
        host = (parsed.hostname or "").lower()
        is_cloud_pg = any(
            marker in host for marker in ("neon.tech", "supabase.co", "supabase.com", "render.com")
        )
        ssl_mode = os.getenv("DB_SSLMODE")
        if ssl_mode:
            kwargs["connect_args"] = {"sslmode": ssl_mode}
        elif is_cloud_pg and "sslmode=" not in database_url:
            kwargs["connect_args"] = {"sslmode": "require"}
    return kwargs


settings = get_settings()
engine = create_engine(settings.database_url, **_build_engine_kwargs(settings.database_url))

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine=None) -> None:
    """Create all database tables if they do not exist."""
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
