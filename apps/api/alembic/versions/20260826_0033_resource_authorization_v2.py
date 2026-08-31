"""Harden the existing knowledge-base grant authority for Resource Authorization V2.

Revision ID: 20260826_0033
Revises: 20260826_0032
Create Date: 2026-08-26

The P0 Department/Organization QUERY rows remain in
``knowledge_base_access_grants``.  This revision extends that existing truth
in place; it intentionally does not alter the frozen V1 scope reader or
ScopeGrant.  Existing rows are given inert compatibility metadata so their V1
outcome is exactly unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260826_0033"
down_revision: str | None = "20260826_0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GRANTS = "knowledge_base_access_grants"
_AUDIT = "resource_grant_audit"
_KB = "knowledge_bases"
_USERS = "users"
_DEPARTMENTS = "departments"
_LEGACY_REASON = "Migrated from P0 QUERY grant"
_DEPARTMENT_GRANT_INSERT = "trg_kb_access_grants_department_insert"
_DEPARTMENT_GRANT_UPDATE = "trg_kb_access_grants_department_update"
_USER_GRANT_INSERT = "trg_kb_access_grants_user_insert"
_USER_GRANT_UPDATE = "trg_kb_access_grants_user_update"


def upgrade() -> None:
    _assert_preconditions()
    _drop_subject_triggers()
    _upgrade_grant_table()
    _install_subject_triggers()
    _create_audit_table()


def downgrade() -> None:
    _assert_downgrade_is_lossless()
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _AUDIT in tables:
        op.drop_table(_AUDIT)

    if _GRANTS not in tables:
        return
    _drop_subject_triggers()
    _downgrade_grant_table()
    _install_legacy_department_triggers()


def _assert_preconditions() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    missing = {_GRANTS, _KB, _USERS, _DEPARTMENTS} - tables
    if missing:
        raise RuntimeError(
            "Resource Authorization V2 requires tables: " + ", ".join(sorted(missing))
        )
    columns = {item["name"] for item in inspector.get_columns(_GRANTS)}
    required = {
        "grant_id",
        "subject_type",
        "subject_id",
        "knowledge_base_id",
        "capability",
        "status",
        "revision",
        "created_at",
        "created_by",
        "updated_at",
        "updated_by",
    }
    if required - columns:
        raise RuntimeError("unexpected pre-0033 grant schema; refusing unsafe in-place migration")


def _upgrade_grant_table() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(_GRANTS)}
    checks = {item["name"] for item in inspector.get_check_constraints(_GRANTS)}
    foreign_keys = {
        item.get("name"): item
        for item in inspector.get_foreign_keys(_GRANTS)
        if item.get("name")
    }

    with op.batch_alter_table(_GRANTS) as batch:
        if "resource_type" not in columns:
            batch.add_column(
                sa.Column(
                    "resource_type",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'KNOWLEDGE_BASE'"),
                )
            )
        if "valid_from" not in columns:
            batch.add_column(sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True))
        if "valid_until" not in columns:
            batch.add_column(sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True))
        if "grant_reason" not in columns:
            batch.add_column(
                sa.Column(
                    "grant_reason",
                    sa.String(length=256),
                    nullable=False,
                    server_default=sa.text(f"'{_LEGACY_REASON}'"),
                )
            )
        if "revoked_at" not in columns:
            batch.add_column(sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
        if "revoked_by" not in columns:
            batch.add_column(sa.Column("revoked_by", sa.String(length=64), nullable=True))

        for constraint_name in (
            "ck_kb_access_grants_subject_type",
            "ck_kb_access_grants_status",
        ):
            if constraint_name in checks:
                batch.drop_constraint(constraint_name, type_="check")
        fk = foreign_keys.get("fk_kb_access_grants_knowledge_base")
        if fk is None:
            raise RuntimeError("knowledge_base_access_grants knowledge-base foreign key is required")
        batch.drop_constraint("fk_kb_access_grants_knowledge_base", type_="foreignkey")
        batch.create_foreign_key(
            "fk_kb_access_grants_knowledge_base",
            _KB,
            ["knowledge_base_id"],
            ["kb_id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint(
            "ck_kb_access_grants_subject_type",
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION', 'USER')",
        )
        batch.create_check_constraint(
            "ck_kb_access_grants_status",
            "status IN ('ACTIVE', 'INACTIVE', 'REVOKED')",
        )
        if "ck_kb_access_grants_resource_type" not in checks:
            batch.create_check_constraint(
                "ck_kb_access_grants_resource_type",
                "resource_type = 'KNOWLEDGE_BASE'",
            )
        if "ck_kb_access_grants_valid_window" not in checks:
            batch.create_check_constraint(
                "ck_kb_access_grants_valid_window",
                "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            )
        if "ck_kb_access_grants_user_valid_until" not in checks:
            batch.create_check_constraint(
                "ck_kb_access_grants_user_valid_until",
                "subject_type <> 'USER' OR valid_until IS NOT NULL",
            )
        if "ck_kb_access_grants_revocation_state" not in checks:
            batch.create_check_constraint(
                "ck_kb_access_grants_revocation_state",
                "(status = 'REVOKED' AND revoked_at IS NOT NULL AND "
                "revoked_by IS NOT NULL AND length(trim(revoked_by)) > 0) OR "
                "(status IN ('ACTIVE', 'INACTIVE') AND revoked_at IS NULL AND revoked_by IS NULL)",
            )
        if "ck_kb_access_grants_grant_reason" not in checks:
            batch.create_check_constraint(
                "ck_kb_access_grants_grant_reason",
                "length(trim(grant_reason)) > 0",
            )

    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_GRANTS)}
    if "ix_knowledge_base_access_grants_valid_until" not in indexes:
        op.create_index("ix_knowledge_base_access_grants_valid_until", _GRANTS, ["valid_until"])


def _downgrade_grant_table() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(_GRANTS)}
    checks = {item["name"] for item in inspector.get_check_constraints(_GRANTS)}
    indexes = {item["name"] for item in inspector.get_indexes(_GRANTS)}
    if "ix_knowledge_base_access_grants_valid_until" in indexes:
        op.drop_index("ix_knowledge_base_access_grants_valid_until", table_name=_GRANTS)

    with op.batch_alter_table(_GRANTS) as batch:
        batch.drop_constraint("fk_kb_access_grants_knowledge_base", type_="foreignkey")
        batch.create_foreign_key(
            "fk_kb_access_grants_knowledge_base",
            _KB,
            ["knowledge_base_id"],
            ["kb_id"],
            ondelete="CASCADE",
        )
        for constraint_name in (
            "ck_kb_access_grants_grant_reason",
            "ck_kb_access_grants_revocation_state",
            "ck_kb_access_grants_user_valid_until",
            "ck_kb_access_grants_valid_window",
            "ck_kb_access_grants_resource_type",
            "ck_kb_access_grants_subject_type",
            "ck_kb_access_grants_status",
        ):
            if constraint_name in checks:
                batch.drop_constraint(constraint_name, type_="check")
        batch.create_check_constraint(
            "ck_kb_access_grants_subject_type",
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION')",
        )
        batch.create_check_constraint(
            "ck_kb_access_grants_status",
            "status IN ('ACTIVE', 'INACTIVE')",
        )
        for column_name in (
            "revoked_by",
            "revoked_at",
            "grant_reason",
            "valid_until",
            "valid_from",
            "resource_type",
        ):
            if column_name in columns:
                batch.drop_column(column_name)


def _create_audit_table() -> None:
    if _AUDIT in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        _AUDIT,
        sa.Column("audit_id", sa.String(length=80), nullable=False),
        sa.Column("grant_id", sa.String(length=64), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("subject_type", sa.String(length=16), nullable=False),
        sa.Column("subject_id", sa.String(length=64), nullable=False),
        sa.Column(
            "resource_type",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'KNOWLEDGE_BASE'"),
        ),
        sa.Column("knowledge_base_id", sa.String(length=64), nullable=False),
        sa.Column("capability", sa.String(length=16), nullable=False, server_default="QUERY"),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.Column("authorization_revision", sa.Integer(), nullable=False),
        sa.Column(
            "previous_value_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "new_value_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION', 'USER')",
            name="ck_resource_grant_audit_subject_type",
        ),
        sa.CheckConstraint(
            "resource_type = 'KNOWLEDGE_BASE'",
            name="ck_resource_grant_audit_resource_type",
        ),
        sa.CheckConstraint(
            "capability = 'QUERY'",
            name="ck_resource_grant_audit_capability",
        ),
        sa.CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_resource_grant_audit_valid_window",
        ),
        sa.CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_resource_grant_audit_reason",
        ),
        sa.CheckConstraint(
            "authorization_revision >= 1",
            name="ck_resource_grant_audit_authorization_revision",
        ),
        sa.ForeignKeyConstraint(
            ["grant_id"],
            [f"{_GRANTS}.grant_id"],
            name="fk_resource_grant_audit_grant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            [f"{_KB}.kb_id"],
            name="fk_resource_grant_audit_knowledge_base",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    for index_name, column_name in (
        ("ix_resource_grant_audit_grant_id", "grant_id"),
        ("ix_resource_grant_audit_actor_user_id", "actor_user_id"),
        ("ix_resource_grant_audit_subject_type", "subject_type"),
        ("ix_resource_grant_audit_subject_id", "subject_id"),
        ("ix_resource_grant_audit_knowledge_base_id", "knowledge_base_id"),
        ("ix_resource_grant_audit_action", "action"),
        ("ix_resource_grant_audit_authorization_revision", "authorization_revision"),
        ("ix_resource_grant_audit_created_at", "created_at"),
    ):
        op.create_index(index_name, _AUDIT, [column_name])


def _assert_downgrade_is_lossless() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _GRANTS not in tables:
        raise RuntimeError("0033 downgrade requires knowledge_base_access_grants")
    if _AUDIT in tables and bind.execute(sa.text(f"SELECT count(*) FROM {_AUDIT}")).scalar_one():
        raise RuntimeError("0033 downgrade would discard Resource Grant audit history")

    v2_only = bind.execute(
        sa.text(
            "SELECT count(*) FROM knowledge_base_access_grants WHERE "
            "subject_type = 'USER' OR resource_type <> 'KNOWLEDGE_BASE' OR "
            "valid_from IS NOT NULL OR valid_until IS NOT NULL OR status = 'REVOKED' OR "
            "revoked_at IS NOT NULL OR revoked_by IS NOT NULL OR grant_reason <> :legacy_reason"
        ),
        {"legacy_reason": _LEGACY_REASON},
    ).scalar_one()
    if v2_only:
        raise RuntimeError("0033 downgrade would discard Resource Authorization V2 grant data")


def _drop_subject_triggers() -> None:
    for trigger_name in (
        _DEPARTMENT_GRANT_INSERT,
        _DEPARTMENT_GRANT_UPDATE,
        _USER_GRANT_INSERT,
        _USER_GRANT_UPDATE,
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger_name}")


def _install_subject_triggers() -> None:
    _drop_subject_triggers()
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_INSERT}
        BEFORE INSERT ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM {_DEPARTMENTS} d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_UPDATE}
        BEFORE UPDATE OF subject_type, subject_id ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM {_DEPARTMENTS} d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_USER_GRANT_INSERT}
        BEFORE INSERT ON {_GRANTS}
        WHEN NEW.subject_type = 'USER' AND NOT EXISTS (
            SELECT 1 FROM {_USERS} u WHERE u.user_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'user grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_USER_GRANT_UPDATE}
        BEFORE UPDATE OF subject_type, subject_id ON {_GRANTS}
        WHEN NEW.subject_type = 'USER' AND NOT EXISTS (
            SELECT 1 FROM {_USERS} u WHERE u.user_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'user grant subject must be canonical'); END
        """
    )


def _install_legacy_department_triggers() -> None:
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_INSERT}
        BEFORE INSERT ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM {_DEPARTMENTS} d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_UPDATE}
        BEFORE UPDATE OF subject_type, subject_id ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM {_DEPARTMENTS} d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
