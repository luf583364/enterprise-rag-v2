"""add AN-06 analysis shadow human reviews

Revision ID: 20260725_0020
Revises: 20260724_0019
Create Date: 2026-07-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260725_0020"
down_revision: str | None = "20260724_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "analysis_shadow_reviews" in inspector.get_table_names():
        return
    op.create_table(
        "analysis_shadow_reviews",
        sa.Column("review_id", sa.String(length=80), nullable=False),
        sa.Column("comparison_id", sa.String(length=80), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("judgement", sa.String(length=24), nullable=False),
        sa.Column("reviewer_actor_id", sa.String(length=64), nullable=False),
        sa.Column("fault_layers_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=80), nullable=False),
        sa.Column("record_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["analysis_shadow_comparisons.comparison_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("review_id"),
        sa.UniqueConstraint(
            "comparison_id",
            name="uq_analysis_shadow_reviews_comparison_id",
        ),
    )
    for column in (
        "comparison_id",
        "judgement",
        "reviewer_actor_id",
        "created_at",
        "updated_at",
        "expires_at",
    ):
        op.create_index(
            f"ix_analysis_shadow_reviews_{column}",
            "analysis_shadow_reviews",
            [column],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "analysis_shadow_reviews" in inspector.get_table_names():
        op.drop_table("analysis_shadow_reviews")
