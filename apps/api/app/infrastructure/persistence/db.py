"""SQLAlchemy engine/session plumbing for the V2 app-state store (G1 persistence).

This is the durable backend for the mapping registry, review queue, and
table-fact repository — so the learn-once-apply-many loop and extracted facts
survive a restart instead of living only in memory. `init_db` bootstraps the
schema (create_all); the formal migration path is Alembic (`alembic/`), and any
future schema change goes through a revision (AGENTS.md), not create_all.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

SessionFactory = sessionmaker[Session]

_REQUIRED_ALEMBIC_REVISION = "20260819_0028"


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str) -> Engine:
    # check_same_thread is relaxed for SQLite so the lru_cache'd container can be
    # shared across request threads; writes are short and serialized by SQLite.
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    options = {"poolclass": StaticPool} if database_url == "sqlite:///:memory:" else {}
    engine = create_engine(database_url, future=True, connect_args=connect_args, **options)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_sqlite_integrity(dbapi_connection: object, _connection_record: object) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
            finally:
                cursor.close()

    return engine


def make_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    # Import the ORM models so they are registered on Base.metadata. create_all
    # is a bootstrap convenience for a truly empty/test database, never a
    # migration mechanism for an existing schema.
    from app.infrastructure.persistence import tables  # noqa: F401

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    if not existing_tables:
        Base.metadata.create_all(engine)
        return

    if "alembic_version" in existing_tables:
        with engine.connect() as connection:
            revisions = set(
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
            )
        if revisions != {_REQUIRED_ALEMBIC_REVISION}:
            actual = ", ".join(sorted(revisions)) or "unversioned"
            raise RuntimeError(
                "database schema revision "
                f"{actual} is incompatible with this application; "
                "run `alembic upgrade head` before starting"
            )

    missing_tables = set(Base.metadata.tables) - existing_tables
    missing_columns: list[str] = []
    for table_name in sorted(set(Base.metadata.tables) & existing_tables):
        expected = set(Base.metadata.tables[table_name].columns.keys())
        actual = {column["name"] for column in inspector.get_columns(table_name)}
        if missing := expected - actual:
            missing_columns.append(f"{table_name}({', '.join(sorted(missing))})")
    if missing_tables or missing_columns:
        details = []
        if missing_tables:
            details.append(f"missing tables: {', '.join(sorted(missing_tables))}")
        if missing_columns:
            details.append(f"missing columns: {'; '.join(missing_columns)}")
        raise RuntimeError(
            "existing database schema is incomplete; run `alembic upgrade head` before "
            f"starting ({'; '.join(details)})"
        )
