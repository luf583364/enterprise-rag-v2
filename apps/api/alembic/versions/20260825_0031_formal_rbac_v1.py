"""Add formal multi-role RBAC control-plane tables.

Revision ID: 20260825_0031
Revises: 20260825_0030
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "20260825_0031"
down_revision: str | None = "20260825_0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USERS = "users"
_ROLES = "roles"
_ROLE_CAPABILITIES = "role_capabilities"
_USER_ROLE_ASSIGNMENTS = "user_role_assignments"
_AUTHORIZATION_STATE = "authorization_state"
_RBAC_TABLES = (
    _ROLES,
    _ROLE_CAPABILITIES,
    _USER_ROLE_ASSIGNMENTS,
    _AUTHORIZATION_STATE,
)
_MIGRATION_ACTOR = "migration:20260825_0031"
_MIGRATED_AT = datetime(2026, 8, 25, tzinfo=UTC)

_ADMIN_CAPABILITIES = frozenset(
    {
        "identity.user.read",
        "identity.user.create",
        "identity.user.edit",
        "identity.user.reset_password",
        "identity.user.deactivate",
        "identity.user.reactivate",
        "identity.user.archive",
        "identity.user.restore",
        "identity.user.purge",
        "identity.role.assign",
        "identity.department.read",
        "identity.department.manage",
        "identity.department.assign",
        "authorization.grant.read",
        "authorization.grant.manage",
        "knowledge.query.execute",
        "knowledge.kb.read",
        "knowledge.kb.manage",
        "knowledge.release.read",
        "knowledge.release.manage",
        "knowledge.release.publish",
        "knowledge.release.activate",
        "system.platform.manage",
        "system.runtime.read",
        "system.audit.read",
        "system.badcase.manage",
        "system.mapping.read",
        "system.mapping.manage",
        "system.data_policy.read",
        "system.entity_registry.read",
        "system.entity_registry.manage",
        "system.entity_registry.publish",
        "report.generate",
        "report.read",
        "report.export",
    }
)
_VIEWER_CAPABILITIES = frozenset(
    {
        "knowledge.query.execute",
        "knowledge.kb.read",
        "report.read",
        "report.export",
    }
)
_ANALYST_CAPABILITIES = _VIEWER_CAPABILITIES | frozenset({"report.generate"})
_BUILTIN_ROLE_CAPABILITIES = {
    "admin": _ADMIN_CAPABILITIES,
    "analyst": _ANALYST_CAPABILITIES,
    "viewer": _VIEWER_CAPABILITIES,
}
_BUILTIN_ROLE_IDS = {key: f"builtin:{key}" for key in _BUILTIN_ROLE_CAPABILITIES}
# ``init_db(create_all)`` always seeds the current code catalog.  A database
# created that way can later be stamped to an older revision for repair.  Keep
# this compatibility list exact: only capabilities introduced by the known
# forward migration may coexist with the frozen 0031 bootstrap seed.
_KNOWN_FORWARD_BOOTSTRAP_BINDINGS = frozenset(
    {
        ("builtin:admin", "business.analytics.execute"),
        ("builtin:admin", "system.badcase.read"),
        ("builtin:analyst", "business.analytics.execute"),
    }
)


def upgrade() -> None:
    rbac_tables_precreated, rbac_seed_precreated = _preflight_legacy_roles()
    if not rbac_tables_precreated:
        _create_tables()
    if not rbac_seed_precreated:
        _seed_builtin_roles()
    _backfill_legacy_assignments()
    if not rbac_seed_precreated:
        _seed_authorization_state()


def downgrade() -> None:
    _assert_downgrade_is_lossless()
    op.drop_table(_USER_ROLE_ASSIGNMENTS)
    op.drop_table(_ROLE_CAPABILITIES)
    op.drop_table(_ROLES)
    op.drop_table(_AUTHORIZATION_STATE)


def _preflight_legacy_roles() -> tuple[bool, bool]:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _USERS not in tables:
        raise RuntimeError("users must exist before 0031")
    legacy_roles = set(bind.execute(sa.text("SELECT DISTINCT role FROM users")).scalars())
    unknown_roles = sorted(
        "<NULL>" if value is None else str(value)
        for value in legacy_roles
        if value not in _BUILTIN_ROLE_CAPABILITIES
    )
    if unknown_roles:
        raise RuntimeError(
            "unknown legacy users.role values block formal RBAC migration: "
            + ", ".join(unknown_roles)
        )

    existing_rbac_tables = set(_RBAC_TABLES) & tables
    if existing_rbac_tables and existing_rbac_tables != set(_RBAC_TABLES):
        raise RuntimeError(
            "partial formal RBAC schema exists before 0031: "
            + ", ".join(sorted(existing_rbac_tables))
        )
    if existing_rbac_tables:
        populated = any(
            bind.execute(sa.text(f"SELECT count(*) FROM {table_name}")).scalar_one()
            for table_name in _RBAC_TABLES
        )
        if populated and not _has_canonical_precreated_seed(bind):
            raise RuntimeError(
                "unversioned formal RBAC data exists before 0031 and does not match "
                "the frozen bootstrap seed"
            )
        return True, populated
    return False, False


def _has_canonical_precreated_seed(bind: sa.Connection) -> bool:
    if bind.execute(sa.text("SELECT count(*) FROM user_role_assignments")).scalar_one() != 0:
        return False
    roles = set(
        bind.execute(
            sa.text("SELECT role_id, role_key, role_type, status, protected, version FROM roles")
        ).all()
    )
    expected_roles = {
        (_BUILTIN_ROLE_IDS[role_key], role_key, "BUILTIN", "ACTIVE", True, 1)
        for role_key in _BUILTIN_ROLE_CAPABILITIES
    }
    if roles != expected_roles:
        return False
    role_capabilities = set(
        bind.execute(sa.text("SELECT role_id, capability_key FROM role_capabilities")).all()
    )
    expected_role_capabilities = {
        (_BUILTIN_ROLE_IDS[role_key], capability_key)
        for role_key, capability_keys in _BUILTIN_ROLE_CAPABILITIES.items()
        for capability_key in capability_keys
    }
    if role_capabilities not in {
        frozenset(expected_role_capabilities),
        frozenset(expected_role_capabilities) | _KNOWN_FORWARD_BOOTSTRAP_BINDINGS,
    }:
        return False
    return bind.execute(sa.text("SELECT state_id, revision FROM authorization_state")).all() == [
        (1, 1)
    ]


def _create_tables() -> None:
    op.create_table(
        _ROLES,
        sa.Column("role_id", sa.String(length=64), nullable=False),
        sa.Column("role_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "description",
            sa.String(length=512),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "role_type",
            sa.String(length=16),
            nullable=False,
            server_default="CUSTOM",
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="ACTIVE",
        ),
        sa.Column(
            "protected",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "role_key = lower(trim(role_key)) AND length(role_key) > 0",
            name="ck_roles_normalized_key",
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_roles_name",
        ),
        sa.CheckConstraint(
            "role_type IN ('BUILTIN', 'CUSTOM')",
            name="ck_roles_role_type",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="ck_roles_status"),
        sa.CheckConstraint("version >= 1", name="ck_roles_version"),
        sa.PrimaryKeyConstraint("role_id"),
        sa.UniqueConstraint("role_key", name="uq_roles_role_key"),
    )
    op.create_index("ix_roles_status", _ROLES, ["status"])

    op.create_table(
        _ROLE_CAPABILITIES,
        sa.Column("role_id", sa.String(length=64), nullable=False),
        sa.Column("capability_key", sa.String(length=128), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("assigned_by", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.CheckConstraint(
            "capability_key = lower(trim(capability_key)) AND length(capability_key) > 0",
            name="ck_role_capabilities_normalized_key",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.role_id"],
            name="fk_role_capabilities_role",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("role_id", "capability_key"),
    )
    op.create_index(
        "ix_role_capabilities_capability_key",
        _ROLE_CAPABILITIES,
        ["capability_key"],
    )

    op.create_table(
        _USER_ROLE_ASSIGNMENTS,
        sa.Column("assignment_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("role_id", sa.String(length=64), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_by", sa.String(length=64), nullable=False),
        sa.Column("assign_reason", sa.String(length=256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_user_role_assignments_valid_window",
        ),
        sa.CheckConstraint(
            "length(trim(assign_reason)) > 0",
            name="ck_user_role_assignments_assign_reason",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_user_role_assignments_user",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.role_id"],
            name="fk_user_role_assignments_role",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("assignment_id"),
        sa.UniqueConstraint(
            "user_id",
            "role_id",
            name="uq_user_role_assignments_user_role",
        ),
    )
    op.create_index(
        "ix_user_role_assignments_user_id",
        _USER_ROLE_ASSIGNMENTS,
        ["user_id"],
    )
    op.create_index(
        "ix_user_role_assignments_role_id",
        _USER_ROLE_ASSIGNMENTS,
        ["role_id"],
    )

    op.create_table(
        _AUTHORIZATION_STATE,
        sa.Column("state_id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.CheckConstraint("state_id = 1", name="ck_authorization_state_singleton"),
        sa.CheckConstraint("revision >= 1", name="ck_authorization_state_revision"),
        sa.CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_authorization_state_reason",
        ),
        sa.PrimaryKeyConstraint("state_id"),
    )


def _seed_builtin_roles() -> None:
    roles = sa.table(
        _ROLES,
        sa.column("role_id", sa.String()),
        sa.column("role_key", sa.String()),
        sa.column("name", sa.String()),
        sa.column("description", sa.String()),
        sa.column("role_type", sa.String()),
        sa.column("status", sa.String()),
        sa.column("protected", sa.Boolean()),
        sa.column("version", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("created_by", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String()),
    )
    display_names = {
        "admin": "管理员",
        "analyst": "分析人员",
        "viewer": "只读用户",
    }
    op.bulk_insert(
        roles,
        [
            {
                "role_id": _BUILTIN_ROLE_IDS[role_key],
                "role_key": role_key,
                "name": display_names[role_key],
                "description": f"Built-in {role_key} compatibility role",
                "role_type": "BUILTIN",
                "status": "ACTIVE",
                "protected": True,
                "version": 1,
                "created_at": _MIGRATED_AT,
                "created_by": _MIGRATION_ACTOR,
                "updated_at": _MIGRATED_AT,
                "updated_by": _MIGRATION_ACTOR,
            }
            for role_key in ("admin", "analyst", "viewer")
        ],
    )

    role_capabilities = sa.table(
        _ROLE_CAPABILITIES,
        sa.column("role_id", sa.String()),
        sa.column("capability_key", sa.String()),
        sa.column("assigned_at", sa.DateTime(timezone=True)),
        sa.column("assigned_by", sa.String()),
        sa.column("reason", sa.String()),
    )
    op.bulk_insert(
        role_capabilities,
        [
            {
                "role_id": _BUILTIN_ROLE_IDS[role_key],
                "capability_key": capability_key,
                "assigned_at": _MIGRATED_AT,
                "assigned_by": _MIGRATION_ACTOR,
                "reason": "Frozen built-in Capability seed",
            }
            for role_key in ("admin", "analyst", "viewer")
            for capability_key in sorted(_BUILTIN_ROLE_CAPABILITIES[role_key])
        ],
    )


def _backfill_legacy_assignments() -> None:
    bind = op.get_bind()
    users = bind.execute(sa.text("SELECT user_id, role FROM users ORDER BY user_id")).all()
    if not users:
        return
    assignments = sa.table(
        _USER_ROLE_ASSIGNMENTS,
        sa.column("assignment_id", sa.String()),
        sa.column("user_id", sa.String()),
        sa.column("role_id", sa.String()),
        sa.column("valid_from", sa.DateTime(timezone=True)),
        sa.column("valid_until", sa.DateTime(timezone=True)),
        sa.column("assigned_by", sa.String()),
        sa.column("assign_reason", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        assignments,
        [
            {
                "assignment_id": f"legacy:{user_id}:{role_key}",
                "user_id": user_id,
                "role_id": _BUILTIN_ROLE_IDS[role_key],
                "valid_from": _MIGRATED_AT,
                "valid_until": None,
                "assigned_by": _MIGRATION_ACTOR,
                "assign_reason": "Backfilled from users.role",
                "created_at": _MIGRATED_AT,
                "updated_at": _MIGRATED_AT,
            }
            for user_id, role_key in users
        ],
    )


def _seed_authorization_state() -> None:
    state = sa.table(
        _AUTHORIZATION_STATE,
        sa.column("state_id", sa.Integer()),
        sa.column("revision", sa.Integer()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String()),
        sa.column("reason", sa.String()),
    )
    op.bulk_insert(
        state,
        [
            {
                "state_id": 1,
                "revision": 1,
                "updated_at": _MIGRATED_AT,
                "updated_by": _MIGRATION_ACTOR,
                "reason": "Formal RBAC bootstrap",
            }
        ],
    )


def _assert_downgrade_is_lossless() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    missing = sorted(set(_RBAC_TABLES) - tables)
    if missing:
        raise RuntimeError("formal RBAC downgrade requires tables: " + ", ".join(missing))

    custom_role_count = bind.execute(
        sa.text(
            "SELECT count(*) FROM roles "
            "WHERE role_type <> 'BUILTIN' OR role_key NOT IN ('admin', 'analyst', 'viewer')"
        )
    ).scalar_one()
    if custom_role_count:
        raise RuntimeError("formal RBAC downgrade would discard custom roles")

    non_single_users = (
        bind.execute(
            sa.text(
                "SELECT u.user_id FROM users u "
                "LEFT JOIN user_role_assignments a ON a.user_id = u.user_id "
                "GROUP BY u.user_id HAVING count(a.role_id) <> 1 "
                "ORDER BY u.user_id"
            )
        )
        .scalars()
        .all()
    )
    if non_single_users:
        raise RuntimeError(
            "formal RBAC downgrade requires exactly one role per user: "
            + ", ".join(non_single_users)
        )

    projection_mismatches = (
        bind.execute(
            sa.text(
                "SELECT u.user_id FROM users u "
                "JOIN user_role_assignments a ON a.user_id = u.user_id "
                "JOIN roles r ON r.role_id = a.role_id "
                "WHERE r.role_key <> u.role ORDER BY u.user_id"
            )
        )
        .scalars()
        .all()
    )
    if projection_mismatches:
        raise RuntimeError(
            "formal RBAC downgrade requires users.role projection consistency: "
            + ", ".join(projection_mismatches)
        )
