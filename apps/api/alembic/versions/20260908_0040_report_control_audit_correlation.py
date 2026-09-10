"""Add governed report audit correlation and outcome.

Revision ID: 20260908_0040
Revises: 20260908_0039
Create Date: 2026-09-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260908_0040"
down_revision = "20260908_0039"
branch_labels = depends_on = None


def upgrade() -> None:
    op.add_column(
        "report_control_audit_events",
        sa.Column("request_id", sa.String(length=256), nullable=True),
    )
    op.add_column(
        "report_control_audit_events",
        sa.Column("trace_id", sa.String(length=256), nullable=True),
    )
    op.add_column(
        "report_control_audit_events",
        sa.Column(
            "outcome",
            sa.String(length=32),
            nullable=False,
            server_default="succeeded",
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("report_control_audit_events") as batch:
        batch.drop_column("outcome")
        batch.drop_column("trace_id")
        batch.drop_column("request_id")
