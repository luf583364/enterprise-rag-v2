"""add payload-free execution evidence comparisons

Revision ID: 20260722_0018
Revises: 20260722_0017
Create Date: 2026-07-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260722_0018"
down_revision: str | None = "20260722_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "execution_evidence_comparisons" in inspector.get_table_names():
        return
    op.create_table(
        "execution_evidence_comparisons",
        sa.Column("comparison_id", sa.String(length=80), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("agent_run_id", sa.String(length=80), nullable=False),
        sa.Column("verdict", sa.String(length=40), nullable=False),
        sa.Column("comparability", sa.String(length=24), nullable=False),
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column("runtime_data_profile_id", sa.String(length=80), nullable=False),
        sa.Column("capability_ids_json", sa.JSON(), nullable=False),
        sa.Column("data_control_block_count", sa.Integer(), nullable=False),
        sa.Column("latency_delta_ms", sa.Integer(), nullable=False),
        sa.Column("record_hash", sa.String(length=80), nullable=False),
        sa.Column("record_json", sa.JSON(), nullable=False),
        sa.Column("graph_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("comparison_id"),
    )
    for column in (
        "request_id",
        "trace_id",
        "agent_run_id",
        "verdict",
        "comparability",
        "release_id",
        "runtime_data_profile_id",
        "created_at",
        "expires_at",
    ):
        op.create_index(
            f"ix_execution_evidence_comparisons_{column}",
            "execution_evidence_comparisons",
            [column],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "execution_evidence_comparisons" in inspector.get_table_names():
        op.drop_table("execution_evidence_comparisons")
