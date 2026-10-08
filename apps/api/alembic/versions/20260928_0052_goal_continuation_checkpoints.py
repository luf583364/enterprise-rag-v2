"""Short-lived encrypted execution continuation, not a retrieval cache.

Revision ID: 20260928_0052
Revises: 20260925_0051
"""

import sqlalchemy as sa
from alembic import op

revision = "20260928_0052"
down_revision = "20260925_0051"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "goal_continuation_checkpoints",
        sa.Column("checkpoint_id", sa.String(80), primary_key=True),
        sa.Column("original_request_id", sa.String(256), nullable=False),
        sa.Column("route_plan_id", sa.String(256), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("conversation_session_id", sa.String(256), nullable=False),
        sa.Column("authority_hash", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
    )
    for column in ("original_request_id", "expires_at"):
        op.create_index(f"ix_goal_continuation_checkpoints_{column}",
                        "goal_continuation_checkpoints", [column])
    op.create_table(
        "goal_continuation_audit",
        sa.Column("audit_id", sa.String(80), primary_key=True),
        sa.Column("checkpoint_id", sa.String(80), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_goal_continuation_audit_checkpoint_id", "goal_continuation_audit",
                    ["checkpoint_id"])


def downgrade() -> None:
    for table in ("goal_continuation_checkpoints", "goal_continuation_audit"):
        if op.get_bind().scalar(sa.text(f"SELECT COUNT(*) FROM {table}")):
            raise RuntimeError("continuation data or audit prevents destructive downgrade")
    op.drop_table("goal_continuation_audit")
    op.drop_table("goal_continuation_checkpoints")
