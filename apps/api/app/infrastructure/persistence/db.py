"""SQLAlchemy engine/session plumbing for the V2 app-state store (G1 persistence).

This is the durable backend for the mapping registry, review queue, and
table-fact repository — so the learn-once-apply-many loop and extracted facts
survive a restart instead of living only in memory. `init_db` bootstraps the
schema (create_all); the formal migration path is Alembic (`alembic/`), and any
future schema change goes through a revision (AGENTS.md), not create_all.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

SessionFactory = sessionmaker[Session]


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str) -> Engine:
    # check_same_thread is relaxed for SQLite so the lru_cache'd container can be
    # shared across request threads; writes are short and serialized by SQLite.
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    options = {"poolclass": StaticPool} if database_url == "sqlite:///:memory:" else {}
    return create_engine(database_url, future=True, connect_args=connect_args, **options)


def make_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    # import the ORM models so they are registered on Base.metadata before create_all
    from app.infrastructure.persistence import tables  # noqa: F401

    Base.metadata.create_all(engine)
