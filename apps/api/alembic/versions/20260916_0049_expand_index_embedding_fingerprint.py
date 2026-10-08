"""Allow immutable published-model embedding fingerprints on document indexes.

Revision ID: 20260916_0049
Revises: 20260914_0048
"""

import sqlalchemy as sa
from alembic import op

revision = "20260916_0049"
down_revision = "20260914_0048"
branch_labels = depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("index_versions") as batch:
        batch.alter_column(
            "embedding_fingerprint",
            existing_type=sa.String(80),
            type_=sa.String(256),
            existing_nullable=False,
        )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM index_versions WHERE length(embedding_fingerprint) > 80")
    ):
        raise RuntimeError("published embedding fingerprints prevent destructive downgrade")
    with op.batch_alter_table("index_versions") as batch:
        batch.alter_column(
            "embedding_fingerprint",
            existing_type=sa.String(256),
            type_=sa.String(80),
            existing_nullable=False,
        )
