"""Network policy state, immutable session bindings and version egress grants.

Revision ID: 20260914_0045
Revises: 20260914_0044

No existing session, role, source, or grant is promoted to network authorization.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260914_0045"
down_revision = "20260914_0044"
branch_labels = depends_on = None

_TABLES = (
    "network_policy_state",
    "session_network_bindings",
    "egress_grants",
    "network_turn_admissions",
    "network_policy_audit",
)


def _scope(primary_key: bool = False) -> list[sa.Column]:
    return [
        sa.Column("workspace_id", sa.String(128), nullable=False, primary_key=primary_key),
        sa.Column("data_profile_version", sa.String(256), nullable=False, primary_key=primary_key),
    ]


def upgrade() -> None:
    op.create_table(
        "network_policy_state",
        *_scope(True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("network_cutover_at", sa.String(40), nullable=True),
    )
    op.create_table(
        "session_network_bindings",
        sa.Column("session_id", sa.String(64), primary_key=True),
        *_scope(),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_table(
        "egress_grants",
        sa.Column("grant_id", sa.String(64), primary_key=True),
        *_scope(),
        sa.Column("source_kind", sa.String(20), nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("revoked_by", sa.String(128), nullable=True),
        sa.Column("revoked_at", sa.String(40), nullable=True),
        sa.CheckConstraint("status IN ('ACTIVE','REVOKED')", name="ck_egress_grant_status"),
        sa.CheckConstraint("revision >= 1", name="ck_egress_grant_revision"),
    )
    op.create_index(
        "ix_egress_grants_source",
        "egress_grants",
        ["workspace_id", "data_profile_version", "source_kind", "source_id"],
    )
    op.create_table(
        "network_turn_admissions",
        *_scope(True),
        sa.Column("request_id", sa.String(128), primary_key=True),
        sa.Column("source_id", sa.String(256), primary_key=True),
        sa.Column("source_version", sa.String(256), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_network_turn_session", "network_turn_admissions", ["session_id", "request_id"]
    )
    op.create_table(
        "network_policy_audit",
        sa.Column("event_id", sa.String(64), primary_key=True),
        *_scope(),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("trace_id", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("object_id", sa.String(256), nullable=False),
        sa.Column("policy_revision", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(80), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    if op.get_bind().dialect.name == "sqlite":
        for table in (
            "session_network_bindings",
            "network_turn_admissions",
            "network_policy_audit",
        ):
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_{operation.lower()} BEFORE {operation} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'network policy history is immutable'); END"
                )
        op.execute(
            "CREATE TRIGGER trg_network_policy_cutover_immutable "
            "BEFORE UPDATE OF network_cutover_at ON network_policy_state "
            "WHEN OLD.network_cutover_at IS NOT NULL AND NEW.network_cutover_at IS NOT OLD.network_cutover_at "
            "BEGIN SELECT RAISE(ABORT, 'network cutover is immutable'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_network_policy_state_no_delete BEFORE DELETE ON network_policy_state "
            "BEGIN SELECT RAISE(ABORT, 'network policy state cannot be deleted'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_egress_grants_identity_immutable "
            "BEFORE UPDATE OF payload,workspace_id,data_profile_version,source_kind,source_id,grant_id ON egress_grants "
            "BEGIN SELECT RAISE(ABORT, 'egress grant identity is immutable'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_egress_grants_no_delete BEFORE DELETE ON egress_grants "
            "BEGIN SELECT RAISE(ABORT, 'egress grant history cannot be deleted'); END"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if any(bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first() for table in _TABLES):
        raise RuntimeError(
            "network policy data exists; restore a pre-migration backup to roll back schema"
        )
    for table in reversed(_TABLES):
        op.drop_table(table)
