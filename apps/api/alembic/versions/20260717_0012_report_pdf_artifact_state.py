"""add durable PDF export idempotency and failure state

Revision ID: 20260717_0012
Revises: 20260716_0011
Create Date: 2026-07-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260717_0012"
down_revision: str | None = "20260716_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    if "idempotency_key" not in existing:
        op.add_column(
            "report_export_artifacts",
            sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        )
    if "error_message" not in existing:
        op.add_column(
            "report_export_artifacts",
            sa.Column("error_message", sa.Text(), nullable=True),
        )
    indexes = {index["name"] for index in inspector.get_indexes("report_export_artifacts")}
    if "uq_report_export_artifact_idempotency" not in indexes:
        op.create_index(
            "uq_report_export_artifact_idempotency",
            "report_export_artifacts",
            ["idempotency_key"],
            unique=True,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return
    indexes = {index["name"] for index in inspector.get_indexes("report_export_artifacts")}
    if "uq_report_export_artifact_idempotency" in indexes:
        op.drop_index(
            "uq_report_export_artifact_idempotency",
            table_name="report_export_artifacts",
        )
    existing = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    if "error_message" in existing:
        op.drop_column("report_export_artifacts", "error_message")
    if "idempotency_key" in existing:
        op.drop_column("report_export_artifacts", "idempotency_key")
