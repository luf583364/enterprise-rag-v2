"""add immutable report export artifacts

Revision ID: 20260714_0004
Revises: 20260714_0003
Create Date: 2026-07-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260714_0004"
down_revision: str | None = "20260714_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_export_artifacts" in set(inspector.get_table_names()):
        return
    op.create_table(
        "report_export_artifacts",
        sa.Column("artifact_id", sa.String(length=64), nullable=False),
        sa.Column("report_id", sa.String(length=64), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint("artifact_id"),
    )
    op.create_index(
        op.f("ix_report_export_artifacts_report_id"),
        "report_export_artifacts",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_report_export_artifacts_format"),
        "report_export_artifacts",
        ["format"],
        unique=False,
    )
    op.create_index(
        op.f("ix_report_export_artifacts_content_hash"),
        "report_export_artifacts",
        ["content_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_report_export_artifacts_created_at"),
        "report_export_artifacts",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_report_export_artifacts_status"),
        "report_export_artifacts",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_report_export_artifacts_status"), table_name="report_export_artifacts")
    op.drop_index(
        op.f("ix_report_export_artifacts_created_at"), table_name="report_export_artifacts"
    )
    op.drop_index(
        op.f("ix_report_export_artifacts_content_hash"), table_name="report_export_artifacts"
    )
    op.drop_index(op.f("ix_report_export_artifacts_format"), table_name="report_export_artifacts")
    op.drop_index(
        op.f("ix_report_export_artifacts_report_id"), table_name="report_export_artifacts"
    )
    op.drop_table("report_export_artifacts")
