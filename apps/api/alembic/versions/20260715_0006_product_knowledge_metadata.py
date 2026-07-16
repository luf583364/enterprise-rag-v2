"""add product knowledge metadata to ingestion jobs

Revision ID: 20260715_0006
Revises: 20260715_0005
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0006"
down_revision: str | None = "20260715_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "ingestion_jobs" not in inspector.get_table_names():
        return
    if "knowledge_metadata_json" in {
        column["name"] for column in inspector.get_columns("ingestion_jobs")
    }:
        return
    op.add_column(
        "ingestion_jobs",
        sa.Column("knowledge_metadata_json", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "ingestion_jobs" not in inspector.get_table_names():
        return
    if "knowledge_metadata_json" not in {
        column["name"] for column in inspector.get_columns("ingestion_jobs")
    }:
        return
    op.drop_column("ingestion_jobs", "knowledge_metadata_json")
