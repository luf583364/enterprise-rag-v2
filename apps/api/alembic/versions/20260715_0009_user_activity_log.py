"""add account-level user activity log

Revision ID: 20260715_0009
Revises: 20260715_0008
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0009"
down_revision: str | None = "20260715_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "user_activity_log" in set(inspector.get_table_names()):
        return
    op.create_table(
        "user_activity_log",
        sa.Column("activity_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("action", sa.String(length=48), nullable=False),
        sa.Column("module", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("activity_id"),
    )
    op.create_index("ix_user_activity_log_user_id", "user_activity_log", ["user_id"])
    op.create_index("ix_user_activity_log_action", "user_activity_log", ["action"])
    op.create_index("ix_user_activity_log_outcome", "user_activity_log", ["outcome"])
    op.create_index("ix_user_activity_log_created_at", "user_activity_log", ["created_at"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "user_activity_log" in set(inspector.get_table_names()):
        op.drop_table("user_activity_log")
