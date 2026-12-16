"""Reconcile early 0063 databases that predate purge file stamps."""

import sqlalchemy as sa
from alembic import op

revision = "20261216_0064"
down_revision = "20261216_0063"
branch_labels = depends_on = None


def upgrade():
    connection = op.get_bind()
    columns = sa.inspect(connection).get_columns("knowledge_base_purges")
    if any(column["name"] == "file_stamps" for column in columns):
        return
    if connection.scalar(sa.text("SELECT 1 FROM knowledge_base_purges LIMIT 1")):
        raise RuntimeError("Existing purge receipts lack file stamps; manual review required")
    op.add_column("knowledge_base_purges", sa.Column("file_stamps", sa.JSON(), nullable=False))


def downgrade():
    # The current 0063 definition already includes this column. Preserve receipts.
    pass
