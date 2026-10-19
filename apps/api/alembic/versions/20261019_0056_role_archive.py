"""Audited role archive and deletion tombstones.

Revision ID: 20261019_0056
Revises: 20261019_0055
"""

import sqlalchemy as sa
from alembic import op

revision = "20261019_0056"
down_revision = "20261019_0055"
branch_labels = depends_on = None


def upgrade():
    op.add_column("roles", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("roles", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    bind = op.get_bind()
    if bind.execute(
        sa.text(
            "SELECT 1 FROM roles WHERE archived_at IS NOT NULL OR deleted_at IS NOT NULL LIMIT 1"
        )
    ).first():
        raise RuntimeError(
            "Cannot discard role archive/deletion history; disable the feature instead"
        )
    op.drop_column("roles", "deleted_at")
    op.drop_column("roles", "archived_at")
