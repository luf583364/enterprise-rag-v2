"""Harden the canonical Department and Membership control plane.

Revision ID: 20260826_0032
Revises: 20260825_0031
Create Date: 2026-08-26

This revision is deliberately limited to organizational facts.  It neither
creates Resource Grants nor changes ScopeGrant or the V1 Department-to-KB
QUERY reader.  ``is_primary`` remains the exact legacy projection used by that
reader; the new membership fields are not a new authorization path.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260826_0032"
down_revision: str | None = "20260825_0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEPARTMENTS = "departments"
_MEMBERSHIPS = "user_department_memberships"
_AUDIT = "department_membership_audit"
_AUTHORIZATION_STATE = "authorization_state"
_GRANTS = "knowledge_base_access_grants"
_DEPARTMENT_GRANT_INSERT = "trg_kb_access_grants_department_insert"
_DEPARTMENT_GRANT_UPDATE = "trg_kb_access_grants_department_update"
_PARENT_INDEX = "ix_departments_parent_id"
_MIGRATION_REASON = "Migrated from legacy Department membership"


def upgrade() -> None:
    _assert_preconditions()
    # SQLite batch-alter temporarily drops ``departments``.  Preserve the
    # existing V1 Department-grant integrity triggers around that operation;
    # this does not create, alter, or evaluate any grant.
    _drop_department_grant_triggers()
    _upgrade_departments()
    _install_department_grant_triggers()
    _upgrade_memberships()
    _create_audit_table()


def downgrade() -> None:
    _assert_downgrade_is_lossless()
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _AUDIT in tables:
        op.drop_table(_AUDIT)

    if _MEMBERSHIPS in tables:
        inspector = sa.inspect(bind)
        columns = {item["name"] for item in inspector.get_columns(_MEMBERSHIPS)}
        checks = {item["name"] for item in inspector.get_check_constraints(_MEMBERSHIPS)}
        user_fk = next(
            (
                item
                for item in inspector.get_foreign_keys(_MEMBERSHIPS)
                if item.get("constrained_columns") == ["user_id"]
            ),
            None,
        )
        batch_options: dict[str, object] = {}
        if user_fk is not None and not user_fk.get("name"):
            batch_options["naming_convention"] = {"fk": "fk_%(table_name)s_%(column_0_name)s"}
        with op.batch_alter_table(_MEMBERSHIPS, **batch_options) as batch:
            if user_fk is not None and (user_fk.get("options") or {}).get(
                "ondelete", ""
            ).upper() == "RESTRICT":
                batch.drop_constraint(
                    user_fk.get("name") or "fk_user_department_memberships_user_id",
                    type_="foreignkey",
                )
                # This is the actual pre-0032 physical schema.  The upgrade
                # re-applies RESTRICT before any hardened write is accepted.
                batch.create_foreign_key(
                    "fk_user_department_memberships_user",
                    "users",
                    ["user_id"],
                    ["user_id"],
                    ondelete="CASCADE",
                )
            for name in (
                "ck_user_department_memberships_assign_reason",
                "ck_user_department_memberships_valid_window",
                "ck_user_department_memberships_type",
            ):
                if name in checks:
                    batch.drop_constraint(name, type_="check")
            for name in (
                "assign_reason",
                "assigned_by",
                "valid_until",
                "valid_from",
                "access_enabled",
                "membership_type",
            ):
                if name in columns:
                    batch.drop_column(name)

    if _DEPARTMENTS in tables:
        _drop_department_grant_triggers()
        inspector = sa.inspect(bind)
        indexes = {item["name"] for item in inspector.get_indexes(_DEPARTMENTS)}
        if _PARENT_INDEX in indexes:
            op.drop_index(_PARENT_INDEX, table_name=_DEPARTMENTS)
        columns = {item["name"] for item in sa.inspect(bind).get_columns(_DEPARTMENTS)}
        checks = {item["name"] for item in sa.inspect(bind).get_check_constraints(_DEPARTMENTS)}
        with op.batch_alter_table(_DEPARTMENTS) as batch:
            if "fk_departments_parent_id" in {
                item.get("name")
                for item in sa.inspect(bind).get_foreign_keys(_DEPARTMENTS)
            }:
                batch.drop_constraint("fk_departments_parent_id", type_="foreignkey")
            if "ck_departments_sort_order" in checks:
                batch.drop_constraint("ck_departments_sort_order", type_="check")
            if "sort_order" in columns:
                batch.drop_column("sort_order")
            if "parent_id" in columns:
                batch.drop_column("parent_id")
        _install_department_grant_triggers()


def _assert_preconditions() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    missing = {_DEPARTMENTS, _MEMBERSHIPS, _AUTHORIZATION_STATE} - tables
    if missing:
        raise RuntimeError(
            "Department Membership hardening requires tables: " + ", ".join(sorted(missing))
        )

    department_columns = {item["name"] for item in inspector.get_columns(_DEPARTMENTS)}
    membership_columns = {item["name"] for item in inspector.get_columns(_MEMBERSHIPS)}
    missing_departments = {
        "department_id",
        "department_code",
        "display_name",
        "status",
        "revision",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    } - department_columns
    missing_memberships = {
        "membership_id",
        "user_id",
        "department_id",
        "is_primary",
        "status",
        "revision",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    } - membership_columns
    if missing_departments or missing_memberships:
        raise RuntimeError(
            "unexpected pre-0032 Department schema; refusing unsafe in-place migration"
        )


def _upgrade_departments() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(_DEPARTMENTS)}
    checks = {item["name"] for item in inspector.get_check_constraints(_DEPARTMENTS)}
    foreign_keys = {
        tuple(item.get("constrained_columns") or ())
        for item in inspector.get_foreign_keys(_DEPARTMENTS)
    }

    with op.batch_alter_table(_DEPARTMENTS) as batch:
        if "parent_id" not in columns:
            batch.add_column(sa.Column("parent_id", sa.String(length=64), nullable=True))
        if ("parent_id",) not in foreign_keys:
            batch.create_foreign_key(
                "fk_departments_parent_id",
                _DEPARTMENTS,
                ["parent_id"],
                ["department_id"],
                ondelete="RESTRICT",
            )
        if "sort_order" not in columns:
            batch.add_column(
                sa.Column(
                    "sort_order",
                    sa.Integer(),
                    nullable=False,
                    server_default=sa.text("0"),
                )
            )
        if "ck_departments_sort_order" not in checks:
            batch.create_check_constraint("ck_departments_sort_order", "sort_order >= 0")

    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_DEPARTMENTS)}
    if _PARENT_INDEX not in indexes:
        op.create_index(_PARENT_INDEX, _DEPARTMENTS, ["parent_id"])


def _upgrade_memberships() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(_MEMBERSHIPS)}

    additions = (
        sa.Column("membership_type", sa.String(length=16), nullable=True),
        sa.Column(
            "access_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_by", sa.String(length=64), nullable=True),
        sa.Column("assign_reason", sa.String(length=256), nullable=True),
    )
    for column in additions:
        if column.name not in columns:
            op.add_column(_MEMBERSHIPS, column)

    # Existing rows must retain the V1 primary projection.  Unknown historical
    # memberships are deliberately not marked as future authorization sources.
    op.execute(
        sa.text(
            "UPDATE user_department_memberships SET "
            "membership_type = CASE WHEN is_primary = 1 THEN 'PRIMARY' ELSE 'SECONDARY' END "
            "WHERE membership_type IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE user_department_memberships SET access_enabled = 0 "
            "WHERE access_enabled IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE user_department_memberships SET assigned_by = created_by "
            "WHERE assigned_by IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE user_department_memberships SET assign_reason = :reason "
            "WHERE assign_reason IS NULL OR length(trim(assign_reason)) = 0"
        ),
        {"reason": _MIGRATION_REASON},
    )

    refreshed_inspector = sa.inspect(bind)
    checks = {item["name"] for item in refreshed_inspector.get_check_constraints(_MEMBERSHIPS)}
    user_fk = next(
        (
            item
            for item in refreshed_inspector.get_foreign_keys(_MEMBERSHIPS)
            if item.get("constrained_columns") == ["user_id"]
        ),
        None,
    )
    if user_fk is None:
        raise RuntimeError("user_department_memberships.user_id foreign key is required")
    user_fk_is_restrict = (user_fk.get("options") or {}).get("ondelete", "").upper() == "RESTRICT"
    # The P0 table was created with an anonymous CASCADE FK.  The naming
    # convention assigns it a deterministic temporary name while batch mode
    # recreates the SQLite table, allowing the history-preserving RESTRICT FK
    # to replace it safely.
    batch_options: dict[str, object] = {}
    if not user_fk_is_restrict and not user_fk.get("name"):
        batch_options["naming_convention"] = {"fk": "fk_%(table_name)s_%(column_0_name)s"}
    with op.batch_alter_table(_MEMBERSHIPS, **batch_options) as batch:
        if not user_fk_is_restrict:
            batch.drop_constraint(
                user_fk.get("name") or "fk_user_department_memberships_user_id",
                type_="foreignkey",
            )
            batch.create_foreign_key(
                "fk_user_department_memberships_user",
                "users",
                ["user_id"],
                ["user_id"],
                ondelete="RESTRICT",
            )
        batch.alter_column(
            "membership_type",
            existing_type=sa.String(length=16),
            nullable=False,
            server_default="SECONDARY",
        )
        batch.alter_column(
            "assigned_by",
            existing_type=sa.String(length=64),
            nullable=False,
            server_default="system",
        )
        batch.alter_column(
            "assign_reason",
            existing_type=sa.String(length=256),
            nullable=False,
            server_default="Unspecified membership assignment",
        )
        if "ck_user_department_memberships_type" not in checks:
            batch.create_check_constraint(
                "ck_user_department_memberships_type",
                "membership_type IN ('PRIMARY', 'SECONDARY')",
            )
        if "ck_user_department_memberships_valid_window" not in checks:
            batch.create_check_constraint(
                "ck_user_department_memberships_valid_window",
                "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            )
        if "ck_user_department_memberships_assign_reason" not in checks:
            batch.create_check_constraint(
                "ck_user_department_memberships_assign_reason",
                "length(trim(assign_reason)) > 0",
            )


def _create_audit_table() -> None:
    bind = op.get_bind()
    if _AUDIT in set(sa.inspect(bind).get_table_names()):
        return
    op.create_table(
        _AUDIT,
        sa.Column("audit_id", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=80), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("department_id", sa.String(length=64), nullable=True),
        sa.Column("target_user_id", sa.String(length=36), nullable=True),
        sa.Column("membership_id", sa.String(length=64), nullable=True),
        sa.Column("old_parent_id", sa.String(length=64), nullable=True),
        sa.Column("new_parent_id", sa.String(length=64), nullable=True),
        sa.Column("previous_value_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("new_value_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.Column("authorization_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_department_membership_audit_reason",
        ),
        sa.CheckConstraint(
            "authorization_revision >= 1",
            name="ck_department_membership_audit_authorization_revision",
        ),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    op.create_index("ix_department_membership_audit_entity_type", _AUDIT, ["entity_type"])
    op.create_index("ix_department_membership_audit_entity_id", _AUDIT, ["entity_id"])
    op.create_index("ix_department_membership_audit_action", _AUDIT, ["action"])
    op.create_index("ix_department_membership_audit_actor_user_id", _AUDIT, ["actor_user_id"])
    op.create_index("ix_department_membership_audit_department_id", _AUDIT, ["department_id"])
    op.create_index("ix_department_membership_audit_target_user_id", _AUDIT, ["target_user_id"])
    op.create_index("ix_department_membership_audit_membership_id", _AUDIT, ["membership_id"])
    op.create_index(
        "ix_department_membership_audit_authorization_revision",
        _AUDIT,
        ["authorization_revision"],
    )
    op.create_index("ix_department_membership_audit_created_at", _AUDIT, ["created_at"])


def _assert_downgrade_is_lossless() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    missing = {_DEPARTMENTS, _MEMBERSHIPS} - tables
    if missing:
        raise RuntimeError("0032 downgrade requires tables: " + ", ".join(sorted(missing)))

    if _AUDIT in tables and bind.execute(sa.text(f"SELECT count(*) FROM {_AUDIT}")).scalar_one():
        raise RuntimeError("0032 downgrade would discard Department Membership audit history")

    hierarchy_changed = bind.execute(
        sa.text(
            "SELECT count(*) FROM departments "
            "WHERE parent_id IS NOT NULL OR sort_order <> 0"
        )
    ).scalar_one()
    if hierarchy_changed:
        raise RuntimeError("0032 downgrade would discard Department hierarchy state")

    membership_changed = bind.execute(
        sa.text(
            "SELECT count(*) FROM user_department_memberships WHERE "
            "access_enabled <> 0 OR valid_from IS NOT NULL OR valid_until IS NOT NULL OR "
            "assigned_by <> created_by OR assign_reason <> :migration_reason OR "
            "(is_primary = 1 AND membership_type <> 'PRIMARY') OR "
            "(is_primary = 0 AND membership_type <> 'SECONDARY')"
        ),
        {"migration_reason": _MIGRATION_REASON},
    ).scalar_one()
    if membership_changed:
        raise RuntimeError("0032 downgrade would discard hardened Membership authority data")


def _drop_department_grant_triggers() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_DEPARTMENT_GRANT_INSERT}")
    op.execute(f"DROP TRIGGER IF EXISTS {_DEPARTMENT_GRANT_UPDATE}")


def _install_department_grant_triggers() -> None:
    if _GRANTS not in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_INSERT}
        BEFORE INSERT ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_UPDATE}
        BEFORE UPDATE OF subject_type, subject_id ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
