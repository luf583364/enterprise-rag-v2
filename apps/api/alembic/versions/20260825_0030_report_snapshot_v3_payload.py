"""Add nullable ReportSnapshotV3 payload columns.

Revision ID: 20260825_0030
Revises: 20260821_0029
Create Date: 2026-08-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260825_0030"
down_revision = "20260821_0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {
        item["name"] for item in sa.inspect(op.get_bind()).get_columns("report_snapshots")
    }
    if "schema_version" not in columns:
        op.add_column(
            "report_snapshots",
            sa.Column("schema_version", sa.String(length=64), nullable=True),
        )
    if "snapshot_payload_json" not in columns:
        op.add_column(
            "report_snapshots",
            sa.Column("snapshot_payload_json", sa.JSON(), nullable=True),
        )


def downgrade() -> None:
    columns = {
        item["name"] for item in sa.inspect(op.get_bind()).get_columns("report_snapshots")
    }
    if "snapshot_payload_json" in columns:
        op.drop_column("report_snapshots", "snapshot_payload_json")
    if "schema_version" in columns:
        op.drop_column("report_snapshots", "schema_version")
