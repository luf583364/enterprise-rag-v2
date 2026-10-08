"""Retain an original-file reference and model/network context for upload jobs.

Revision ID: 20260914_0048
Revises: 20260914_0047
"""

import sqlalchemy as sa
from alembic import op

revision = "20260914_0048"
down_revision = "20260914_0047"
branch_labels = depends_on = None


def upgrade() -> None:
    op.add_column(
        "chat_attachment_jobs", sa.Column("source_attachment_ref", sa.String(64), nullable=True)
    )
    op.add_column(
        "chat_attachment_jobs", sa.Column("network_context_json", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT COUNT(*) FROM chat_attachment_jobs "
            "WHERE source_attachment_ref IS NOT NULL OR network_context_json IS NOT NULL"
        )
    ):
        raise RuntimeError("retained attachment job contexts prevent destructive downgrade")
    op.drop_column("chat_attachment_jobs", "network_context_json")
    op.drop_column("chat_attachment_jobs", "source_attachment_ref")
