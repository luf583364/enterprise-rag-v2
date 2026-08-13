"""persist typed governed report narrative snapshots

Revision ID: 20260812_0022
Revises: 20260725_0021
Create Date: 2026-08-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260812_0022"
down_revision: str | None = "20260725_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_snapshots" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("report_snapshots")}
    if "narratives_snapshot_json" not in columns:
        op.add_column(
            "report_snapshots",
            sa.Column(
                "narratives_snapshot_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_snapshots" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("report_snapshots")}
    if "narratives_snapshot_json" in columns:
        op.drop_column("report_snapshots", "narratives_snapshot_json")
