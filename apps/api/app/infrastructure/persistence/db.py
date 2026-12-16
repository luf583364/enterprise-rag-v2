"""SQLAlchemy engine/session plumbing for the V2 app-state store (G1 persistence).

This is the durable backend for the mapping registry, review queue, and
table-fact repository — so the learn-once-apply-many loop and extracted facts
survive a restart instead of living only in memory. `init_db` bootstraps the
schema (create_all); the formal migration path is Alembic (`alembic/`), and any
future schema change goes through a revision (AGENTS.md), not create_all.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

SessionFactory = sessionmaker[Session]

_REQUIRED_ALEMBIC_REVISION = "20261216_0064"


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
    from app.infrastructure.persistence import managed_skill_tables  # noqa: F401
    from app.infrastructure.persistence import notification_store  # noqa: F401

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    if not existing_tables:
        Base.metadata.create_all(engine)
        _seed_formal_rbac(engine)
        return

    # Keep the pre-notification schema usable while the new capability is off.
    from app.core.config import get_settings

    flags = get_settings().flags
    notification_enabled = flags.notification_center_v1
    accepted_revisions = {_REQUIRED_ALEMBIC_REVISION}
    optional_tables = {"knowledge_base_purges"}
    accepted_revisions.add("20261209_0062")
    if not flags.period_data_snapshots_v1:
        optional_tables.add("period_data_snapshots")
        accepted_revisions.add("20261107_0061")
    if not flags.entity_associations_v1 and not flags.period_data_snapshots_v1:
        accepted_revisions.add("20261107_0060")
        optional_tables.add("entity_registry_association_drafts")
    if (
        not notification_enabled
        and not flags.entity_associations_v1
        and not flags.period_data_snapshots_v1
    ):
        accepted_revisions.add("20261022_0059")
        optional_tables.update({"system_announcements", "notification_receipts"})

    if "alembic_version" in existing_tables:
        with engine.connect() as connection:
            revisions = set(
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
            )
        if len(revisions) != 1 or not revisions <= accepted_revisions:
            actual = ", ".join(sorted(revisions)) or "unversioned"
            raise RuntimeError(
                "database schema revision "
                f"{actual} is incompatible with this application; "
                "run `alembic upgrade head` before starting"
            )

    missing_tables = set(Base.metadata.tables) - existing_tables - optional_tables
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


def _seed_formal_rbac(engine: Engine) -> None:
    """Mirror migration 0031 seeds for ephemeral/test ``create_all`` databases."""

    from app.domain.authorization.capabilities import (
        ROLE_CAPABILITY_KEYS,
        SUPER_ADMIN_ROLE_KEY,
        SUPER_ADMIN_CAPABILITY_KEYS,
    )
    from app.domain.identity.models import UserRole
    from app.infrastructure.persistence.tables import (
        AuthorizationStateRow,
        RoleCapabilityRow,
        RoleRow,
    )

    timestamp = datetime(2026, 8, 25, tzinfo=UTC)
    actor = "bootstrap:formal-rbac-v1"
    names = {
        UserRole.ADMIN: "管理员",
        UserRole.ANALYST: "分析人员",
        UserRole.VIEWER: "只读用户",
    }
    with Session(engine) as session, session.begin():
        for role in (UserRole.ADMIN, UserRole.ANALYST, UserRole.VIEWER):
            session.add(
                RoleRow(
                    role_id=f"builtin:{role.value}",
                    role_key=role.value,
                    name=names[role],
                    description=f"Built-in {role.value} compatibility role",
                    role_type="BUILTIN",
                    status="ACTIVE",
                    protected=True,
                    version=1,
                    created_at=timestamp,
                    created_by=actor,
                    updated_at=timestamp,
                    updated_by=actor,
                )
            )
        # The ORM rows intentionally have no relationship graph. Flush role
        # parents explicitly before inserting restrictive capability FKs.
        session.flush()
        for role in (UserRole.ADMIN, UserRole.ANALYST, UserRole.VIEWER):
            role_id = f"builtin:{role.value}"
            for capability_key in sorted(ROLE_CAPABILITY_KEYS[role]):
                session.add(
                    RoleCapabilityRow(
                        role_id=role_id,
                        capability_key=capability_key,
                        assigned_at=timestamp,
                        assigned_by=actor,
                        reason="Frozen built-in Capability seed",
                    )
                )
        session.add(
            AuthorizationStateRow(
                state_id=1,
                revision=1,
                updated_at=timestamp,
                updated_by=actor,
                reason="Formal RBAC bootstrap",
            )
        )
        session.add(
            RoleRow(
                role_id=f"builtin:{SUPER_ADMIN_ROLE_KEY}",
                role_key=SUPER_ADMIN_ROLE_KEY,
                name="超级管理员",
                description="显式授予全部知识库与已登记数据库查询，保留所有数据控制",
                role_type="BUILTIN",
                status="ACTIVE",
                protected=True,
                version=1,
                created_at=timestamp,
                created_by=actor,
                updated_at=timestamp,
                updated_by=actor,
            )
        )
        session.flush()
        for capability_key in sorted(SUPER_ADMIN_CAPABILITY_KEYS):
            session.add(
                RoleCapabilityRow(
                    role_id=f"builtin:{SUPER_ADMIN_ROLE_KEY}",
                    capability_key=capability_key,
                    assigned_at=timestamp,
                    assigned_by=actor,
                    reason="Explicit super administrator role seed",
                )
            )
