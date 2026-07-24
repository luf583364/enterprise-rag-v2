"""add admin-safe analysis shadow comparisons

Revision ID: 20260724_0019
Revises: 20260722_0018
Create Date: 2026-07-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260724_0019"
down_revision: str | None = "20260722_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "analysis_shadow_comparisons" in inspector.get_table_names():
        return
    op.create_table(
        "analysis_shadow_comparisons",
        sa.Column("comparison_id", sa.String(length=80), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("agent_run_id", sa.String(length=80), nullable=False),
        sa.Column("analysis_kind", sa.String(length=40), nullable=True),
        sa.Column("capability_id", sa.String(length=80), nullable=False),
        sa.Column("verdict", sa.String(length=48), nullable=False),
        sa.Column("record_hash", sa.String(length=80), nullable=False),
        sa.Column("record_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("comparison_id"),
    )
    for column in (
        "request_id",
        "trace_id",
        "agent_run_id",
        "analysis_kind",
        "capability_id",
        "verdict",
        "created_at",
        "expires_at",
    ):
        op.create_index(
            f"ix_analysis_shadow_comparisons_{column}",
            "analysis_shadow_comparisons",
            [column],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "analysis_shadow_comparisons" in inspector.get_table_names():
        op.drop_table("analysis_shadow_comparisons")

