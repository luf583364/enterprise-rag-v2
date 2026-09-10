"""Add durable historical Analysis output closures for ad-hoc reports.

Revision ID: 20260909_0041
Revises: 20260908_0040
Create Date: 2026-09-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260909_0041"
down_revision = "20260908_0040"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "historical_analysis_artifacts",
        sa.Column("analysis_output_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("owner_actor_id", sa.String(length=256), nullable=False),
        sa.Column("analysis_output_hash", sa.String(length=64), nullable=False),
        sa.Column("closure_hash", sa.String(length=64), nullable=False),
        sa.Column("artifact_payload_json", sa.JSON(), nullable=False),
        sa.Column("scope_projection_hash", sa.String(length=64), nullable=False),
        sa.Column("produced_at", sa.String(length=64), nullable=False),
        sa.Column("stored_at", sa.String(length=64), nullable=False),
        sa.CheckConstraint("revision >= 1", name="ck_historical_analysis_revision"),
        sa.PrimaryKeyConstraint("analysis_output_id", "revision"),
    )
    op.create_index(
        "ix_historical_analysis_owner_produced",
        "historical_analysis_artifacts",
        ["organization_id", "owner_actor_id", "produced_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_historical_analysis_owner_produced",
        table_name="historical_analysis_artifacts",
    )
    op.drop_table("historical_analysis_artifacts")
