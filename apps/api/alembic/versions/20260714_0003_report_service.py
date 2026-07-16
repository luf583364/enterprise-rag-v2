"""add report jobs and immutable report snapshots

Revision ID: 20260714_0003
Revises: 20260713_0002
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260714_0003"
down_revision = "20260713_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "report_jobs" not in tables:
        op.create_table(
            "report_jobs",
            sa.Column("job_id", sa.String(64), primary_key=True),
            sa.Column("report_request_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("report_id", sa.String(64), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.String(64), nullable=False),
            sa.Column("updated_at", sa.String(64), nullable=False),
        )
    _create_missing_indexes(
        "report_jobs",
        {
            "ix_report_jobs_status": ["status"],
            "ix_report_jobs_report_id": ["report_id"],
        },
    )

    if "report_snapshots" not in tables:
        op.create_table(
            "report_snapshots",
            sa.Column("report_id", sa.String(64), primary_key=True),
            sa.Column("report_type", sa.String(64), nullable=False),
            sa.Column("period_type", sa.String(16), nullable=False),
            sa.Column("period_start", sa.String(10), nullable=False),
            sa.Column("period_end", sa.String(10), nullable=False),
            sa.Column("data_as_of", sa.String(64), nullable=False),
            sa.Column("template_id", sa.String(64), nullable=False),
            sa.Column("template_version", sa.String(32), nullable=False),
            sa.Column("metrics_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("charts_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("tables_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("narrative", sa.Text(), nullable=False),
            sa.Column("source_query_ids_json", sa.JSON(), nullable=False),
            sa.Column("release_id", sa.String(64), nullable=True),
            sa.Column("workspace_mode", sa.String(16), nullable=False, server_default="business"),
            sa.Column("created_at", sa.String(64), nullable=False),
            sa.Column("created_by", sa.String(128), nullable=False),
            sa.Column("created_by_role", sa.String(64), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="ready"),
            sa.Column("export_artifacts_json", sa.JSON(), nullable=False),
            sa.Column("content_hash", sa.String(64), nullable=False),
            sa.Column("is_latest", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    _create_missing_indexes(
        "report_snapshots",
        {
            f"ix_report_snapshots_{name}": [name]
            for name in (
                "report_type",
                "period_type",
                "period_start",
                "period_end",
                "created_at",
                "content_hash",
                "is_latest",
            )
        },
    )


def _create_missing_indexes(table_name: str, indexes: dict[str, list[str]]) -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {index["name"] for index in inspector.get_indexes(table_name)}
    for name, columns in indexes.items():
        if name not in existing:
            op.create_index(name, table_name, columns)


def downgrade() -> None:
    op.drop_table("report_snapshots")
    op.drop_table("report_jobs")
