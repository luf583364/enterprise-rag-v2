"""add account-level user preferences

Revision ID: 20260715_0008
Revises: 20260715_0007
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0008"
down_revision: str | None = "20260715_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "user_preferences" in set(inspector.get_table_names()):
        return
    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("default_kb_id", sa.String(length=64), nullable=True),
        sa.Column("page_size", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("streaming_output", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "user_preferences" in set(inspector.get_table_names()):
        op.drop_table("user_preferences")
