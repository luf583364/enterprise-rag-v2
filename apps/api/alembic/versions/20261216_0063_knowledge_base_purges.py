"""Reserve an exact archived KB before irreversible cleanup."""

from alembic import op
import sqlalchemy as sa

from app.infrastructure.persistence.tables import _SQLITE_IMMUTABILITY_DDL, purge_guarded_ddl

revision = "20261216_0063"
down_revision = "20261209_0062"
branch_labels = depends_on = None


def _install(guarded: bool) -> None:
    for table, original in _SQLITE_IMMUTABILITY_DDL:
        ddl = purge_guarded_ddl(table, original)
        if ddl != original:
            name = original.split("IF NOT EXISTS ", 1)[1].split()[0]
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
            op.execute(ddl if guarded else original)


def upgrade():
    op.create_table(
        "knowledge_base_purges",
        sa.Column("kb_id", sa.String(64), sa.ForeignKey("knowledge_bases.kb_id"), primary_key=True),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("plan_hash", sa.String(64), nullable=False),
        sa.Column("profile_ids", sa.JSON(), nullable=False),
        sa.Column("file_stamps", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.String(64), nullable=False),
        sa.Column("completed_at", sa.String(64), nullable=True),
    )
    _install(True)


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM knowledge_bases WHERE status IN ('archived', 'purging', 'deleted')")):
        raise RuntimeError("Cannot roll back while reserved knowledge base IDs exist")
    _install(False)
    op.drop_table("knowledge_base_purges")
