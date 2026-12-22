"""Disposable, scope-bound aggregate snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "20261209_0062"
down_revision = "20261107_0061"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "period_data_snapshots",
        sa.Column("scope_key", sa.String(64), primary_key=True),
        sa.Column("revision", sa.String(36), nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_period_data_snapshots_expires_at", "period_data_snapshots", ["expires_at"])


def downgrade():
    op.drop_table("period_data_snapshots")
