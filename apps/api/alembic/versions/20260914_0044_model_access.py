"""Model access drafts, immutable releases, encrypted credentials and audit.

Revision ID: 20260914_0044
Revises: 20260911_0043

No credentials are imported and no account or role receives permissions.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260914_0044"
down_revision = "20260911_0043"
branch_labels = depends_on = None

_TABLES = (
    "model_access_workspaces",
    "model_access_releases",
    "model_access_credentials",
    "model_access_audit",
    "model_access_observations",
)


def _scope(*, primary_key: bool = False) -> list[sa.Column]:
    return [
        sa.Column(name, sa.String(128), nullable=False, primary_key=primary_key)
        for name in ("workspace_id", "data_profile_id")
    ]


def upgrade() -> None:
    op.create_table(
        "model_access_workspaces",
        *_scope(primary_key=True),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("draft_payload", sa.JSON(), nullable=True),
        sa.Column("activation_revision", sa.Integer(), nullable=False),
        sa.Column("state_payload", sa.JSON(), nullable=False),
    )
    op.create_table(
        "model_access_releases",
        sa.Column("release_id", sa.String(64), primary_key=True),
        *_scope(),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index(
        "ix_model_access_releases_workspace_id", "model_access_releases", ["workspace_id"]
    )
    op.create_table(
        "model_access_credentials",
        sa.Column("credential_ref", sa.String(80), primary_key=True),
        *_scope(),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("key_id", sa.String(128), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.UniqueConstraint("workspace_id", "data_profile_id", "connection_id", "revision"),
    )
    op.create_table(
        "model_access_audit",
        sa.Column("audit_id", sa.String(64), primary_key=True),
        *_scope(),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("trace_id", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(40), nullable=False),
        sa.Column("object_id", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(80), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_model_access_audit_workspace_id", "model_access_audit", ["workspace_id"])
    op.create_table(
        "model_access_observations",
        *_scope(primary_key=True),
        sa.Column("kind", sa.String(20), primary_key=True),
        sa.Column("observation_key", sa.String(512), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    if op.get_bind().dialect.name == "sqlite":
        for table in ("model_access_releases", "model_access_credentials", "model_access_audit"):
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_{operation.lower()} "
                    f"BEFORE {operation} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'model access history is immutable'); END"
                )


def downgrade() -> None:
    bind = op.get_bind()
    # Never erase pinned releases, encrypted records, or mandatory audit history.
    if any(bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first() for table in _TABLES):
        raise RuntimeError(
            "model access data exists; restore a pre-migration backup to roll back schema"
        )
    for table in reversed(_TABLES):
        op.drop_table(table)
