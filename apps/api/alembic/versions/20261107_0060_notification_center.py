"""Global notification read receipts and explicitly published system notices."""
import sqlalchemy as sa
from alembic import op

revision = "20261107_0060"
down_revision = "20261022_0059"
branch_labels = depends_on = None


def upgrade():
    op.create_table("system_announcements",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("publication_key", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("published_at", sa.String(64), nullable=False),
        sa.Column("withdrawn_at", sa.String(64), nullable=True))
    op.create_index("ix_system_announcements_published_at", "system_announcements", ["published_at"])
    op.create_table("notification_receipts",
        sa.Column("actor_id", sa.String(64), primary_key=True),
        sa.Column("notification_id", sa.String(320), primary_key=True),
        sa.Column("read_at", sa.String(64), nullable=False))


def downgrade():
    for name in ("system_announcements", "notification_receipts"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {name} LIMIT 1")).first():
            raise RuntimeError("Archive notification records before downgrade; disable the flag to roll back safely")
    op.drop_table("notification_receipts")
    op.drop_index("ix_system_announcements_published_at", table_name="system_announcements")
    op.drop_table("system_announcements")
