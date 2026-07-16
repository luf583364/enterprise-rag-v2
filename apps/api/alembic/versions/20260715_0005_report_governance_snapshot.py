"""add governed report snapshot metadata

Revision ID: 20260715_0005
Revises: 20260714_0004
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0005"
down_revision: str | None = "20260714_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_snapshots" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("report_snapshots")}
    columns = {
        "plans_snapshot_json": sa.Column(
            "plans_snapshot_json", sa.JSON(), nullable=False, server_default="[]"
        ),
        "detail_projection_json": sa.Column(
            "detail_projection_json", sa.JSON(), nullable=False, server_default="[]"
        ),
        "source_snapshot_json": sa.Column(
            "source_snapshot_json", sa.JSON(), nullable=False, server_default="{}"
        ),
        "metric_versions_json": sa.Column(
            "metric_versions_json", sa.JSON(), nullable=False, server_default="{}"
        ),
        "trace_id": sa.Column("trace_id", sa.String(length=64), nullable=True),
    }
    for name, column in columns.items():
        if name not in existing:
            op.add_column("report_snapshots", column)

    inspector = sa.inspect(op.get_bind())
    index_name = op.f("ix_report_snapshots_trace_id")
    existing_indexes = {index["name"] for index in inspector.get_indexes("report_snapshots")}
    if index_name not in existing_indexes:
        op.create_index(index_name, "report_snapshots", ["trace_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_report_snapshots_trace_id"), table_name="report_snapshots")
    op.drop_column("report_snapshots", "trace_id")
    op.drop_column("report_snapshots", "metric_versions_json")
    op.drop_column("report_snapshots", "source_snapshot_json")
    op.drop_column("report_snapshots", "detail_projection_json")
    op.drop_column("report_snapshots", "plans_snapshot_json")
