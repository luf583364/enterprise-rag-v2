"""add content hash to ingestion jobs"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260706_0001"
down_revision = "20260706_0000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ingestion_jobs", sa.Column("content_hash", sa.String(64), nullable=True))
    op.create_index("ix_ingestion_jobs_content_hash", "ingestion_jobs", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_ingestion_jobs_content_hash", table_name="ingestion_jobs")
    op.drop_column("ingestion_jobs", "content_hash")
