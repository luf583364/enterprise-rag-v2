"""Retain the actual vector space without modifying document artifact metadata.

Revision ID: 20260914_0046
Revises: 20260914_0045
"""

import sqlalchemy as sa
from alembic import op

revision = "20260914_0046"
down_revision = "20260914_0045"
branch_labels = depends_on = None


def upgrade() -> None:
    op.add_column(
        "vector_records", sa.Column("embedding_fingerprint", sa.String(256), nullable=True)
    )


def downgrade() -> None:
    # Dropping provenance would make retained published vectors look like legacy data.
    if op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM vector_records WHERE embedding_fingerprint IS NOT NULL")
    ):
        raise RuntimeError("retained vector space provenance prevents destructive downgrade")
    op.drop_column("vector_records", "embedding_fingerprint")
