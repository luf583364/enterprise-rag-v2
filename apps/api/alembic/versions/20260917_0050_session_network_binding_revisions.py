"""Append-only answer-method revisions for an existing session binding.

Revision ID: 20260917_0050
Revises: 20260916_0049
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260917_0050"
down_revision = "20260916_0049"
branch_labels = depends_on = None

_TABLE = "session_network_binding_revisions"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("session_id", sa.String(64), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.String(128), nullable=False),
        sa.Column("data_profile_version", sa.String(256), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    if op.get_bind().dialect.name == "sqlite":
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER trg_{_TABLE}_{operation.lower()} "
                f"BEFORE {operation} ON {_TABLE} "
                "BEGIN SELECT RAISE(ABORT, 'network policy history is immutable'); END"
            )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(f"SELECT COUNT(*) FROM {_TABLE}")):
        raise RuntimeError("session binding revisions prevent destructive downgrade")
    op.drop_table(_TABLE)
