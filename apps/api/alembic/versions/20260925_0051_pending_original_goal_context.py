"""Short-lived encrypted original context for V4 document clarification.

Revision ID: 20260925_0051
Revises: 20260917_0050
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260925_0051"
down_revision = "20260917_0050"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "pending_original_goal_contexts",
        sa.Column("context_id", sa.String(80), primary_key=True),
        sa.Column("initial_pending_state_id", sa.String(256), nullable=False),
        sa.Column("original_request_id", sa.String(256), nullable=False),
        sa.Column("route_plan_id", sa.String(256), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("conversation_session_id", sa.String(256), nullable=False),
        sa.Column("query_envelope_hash", sa.String(64), nullable=False),
        sa.Column("scope_seal_hash", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("key_version", sa.String(32), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.UniqueConstraint(
            "original_request_id", "route_plan_id", "actor_id", "conversation_session_id",
            name="uq_pending_original_goal_context_chain",
        ),
    )
    for column in (
        "initial_pending_state_id", "original_request_id", "route_plan_id", "actor_id",
        "conversation_session_id", "expires_at",
    ):
        op.create_index(
            f"ix_pending_original_goal_contexts_{column}",
            "pending_original_goal_contexts", [column],
        )
    op.create_table(
        "pending_original_goal_context_audit",
        sa.Column("audit_id", sa.String(80), primary_key=True),
        sa.Column("pending_state_id", sa.String(256), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    for column in ("pending_state_id", "actor_id", "created_at"):
        op.create_index(
            f"ix_pending_original_goal_context_audit_{column}",
            "pending_original_goal_context_audit", [column],
        )


def downgrade() -> None:
    for table in (
        "pending_original_goal_contexts", "pending_original_goal_context_audit",
    ):
        if op.get_bind().scalar(sa.text(f"SELECT COUNT(*) FROM {table}")):
            raise RuntimeError("pending original context or audit prevents destructive downgrade")
    op.drop_table("pending_original_goal_context_audit")
    op.drop_table("pending_original_goal_contexts")
