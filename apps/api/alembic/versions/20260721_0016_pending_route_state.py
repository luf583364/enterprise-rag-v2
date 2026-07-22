"""add bounded pending route states

Revision ID: 20260721_0016
Revises: 20260720_0015
Create Date: 2026-07-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260721_0016"
down_revision: str | None = "20260720_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "pending_route_states" in set(inspector.get_table_names()):
        return
    op.create_table(
        "pending_route_states",
        sa.Column("pending_state_id", sa.String(length=80), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_session_id", sa.String(length=64), nullable=False),
        sa.Column("route_plan_id", sa.String(length=80), nullable=False),
        sa.Column("route_plan_revision", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("resume_token_hash", sa.String(length=64), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.String(length=64), nullable=False),
        sa.Column("closed_at", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("pending_state_id"),
    )
    for name in (
        "actor_id",
        "conversation_session_id",
        "route_plan_id",
        "status",
        "created_at",
        "expires_at",
    ):
        op.create_index(
            f"ix_pending_route_states_{name}",
            "pending_route_states",
            [name],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "pending_route_states" in set(inspector.get_table_names()):
        op.drop_table("pending_route_states")
