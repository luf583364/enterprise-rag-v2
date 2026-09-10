"""Add immutable ReportSnapshotV4 lifecycle storage.

Revision ID: 20260908_0038
Revises: 20260908_0037
Create Date: 2026-09-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260908_0038"
down_revision = "20260908_0037"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_snapshot_v4_records",
        sa.Column("report_snapshot_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("series_key", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("report_family", sa.String(length=64), nullable=False),
        sa.Column("period_granularity", sa.String(length=16), nullable=False),
        sa.Column("period_mode", sa.String(length=32), nullable=False),
        sa.Column("period_start", sa.String(length=64), nullable=False),
        sa.Column("period_end_exclusive", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=256), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.Column("data_as_of", sa.String(length=64), nullable=False),
        sa.Column("snapshot_payload_json", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("canonical_html", sa.LargeBinary(), nullable=False),
        sa.Column("canonical_html_sha256", sa.String(length=64), nullable=False),
        sa.Column("template_id", sa.String(length=256), nullable=False),
        sa.Column("template_version", sa.String(length=64), nullable=False),
        sa.Column("renderer_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("supersedes_report_snapshot_id", sa.String(length=256), nullable=True),
        sa.Column("supersedes_revision", sa.Integer(), nullable=True),
        sa.Column("is_latest", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("archived_at", sa.String(length=64), nullable=True),
        sa.Column("archived_by", sa.String(length=256), nullable=True),
        sa.Column("runtime_retry_metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint(
            "report_snapshot_id",
            "revision",
            name="pk_report_snapshot_v4_records",
        ),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_report_snapshot_v4_idempotency",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_report_snapshot_v4_revision"),
        sa.CheckConstraint(
            "status = 'generated'",
            name="ck_report_snapshot_v4_generated",
        ),
        sa.CheckConstraint(
            "(is_archived = 0 AND archived_at IS NULL AND archived_by IS NULL) OR "
            "(is_archived = 1 AND archived_at IS NOT NULL AND archived_by IS NOT NULL)",
            name="ck_report_snapshot_v4_archive_metadata",
        ),
    )
    op.create_index(
        "ix_report_snapshot_v4_series_revision",
        "report_snapshot_v4_records",
        ["series_key", "revision"],
    )
    op.create_index(
        "ix_report_snapshot_v4_owner_created",
        "report_snapshot_v4_records",
        ["created_by", "created_at"],
    )
    op.create_index(
        "uq_report_snapshot_v4_latest_series",
        "report_snapshot_v4_records",
        ["series_key"],
        unique=True,
        sqlite_where=sa.text("is_latest = 1"),
    )


def downgrade() -> None:
    count = op.get_bind().scalar(sa.text("SELECT count(*) FROM report_snapshot_v4_records"))
    if count:
        raise RuntimeError(
            "nonempty ReportSnapshotV4 lifecycle cannot be downgraded: preserve immutable reports"
        )
    op.drop_table("report_snapshot_v4_records")
