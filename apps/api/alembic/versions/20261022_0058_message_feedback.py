"""Owner-approved message feedback linked to existing BadCase and account audit."""

import sqlalchemy as sa
from alembic import op

revision = "20261022_0058"
down_revision = "20261022_0057"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "message_feedback",
        sa.Column("feedback_id", sa.String(64), primary_key=True),
        sa.Column("actor_id", sa.String(64), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.String(64), sa.ForeignKey("chat_messages.message_id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", sa.String(64), sa.ForeignKey("bad_cases.case_id", ondelete="SET NULL"), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("value", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("correction", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("actor_id", "message_id", name="uq_feedback_actor_message"),
        sa.CheckConstraint("revision >= 1", name="ck_feedback_revision"),
        sa.CheckConstraint("value IN ('like', 'dislike', 'withdrawn')", name="ck_feedback_value"),
    )
    op.create_index("ix_message_feedback_text_expires_at", "message_feedback", ["text_expires_at"])


def downgrade() -> None:
    # Roll back the flag without deleting feedback; schema downgrade requires an empty table.
    if op.get_bind().execute(sa.text("SELECT 1 FROM message_feedback LIMIT 1")).first():
        raise RuntimeError("retain feedback: disable the flag; archive data before schema downgrade")
    op.drop_index("ix_message_feedback_text_expires_at", table_name="message_feedback")
    op.drop_table("message_feedback")
