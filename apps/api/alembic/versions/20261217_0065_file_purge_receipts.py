"""Reserve archived document identities across interrupted physical cleanup."""

from alembic import op
import sqlalchemy as sa

revision = "20261217_0065"
down_revision = "20261216_0064"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "knowledge_base_file_purges",
        sa.Column("kb_id", sa.String(64), sa.ForeignKey("knowledge_bases.kb_id"), primary_key=True),
        sa.Column("document_id", sa.String(64), primary_key=True),
        sa.Column("source_content_version_id", sa.String(256), nullable=False),
        sa.Column("actor_id", sa.String(256), nullable=False),
        sa.Column("file_stamps", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.String(64), nullable=False),
        sa.Column("completed_at", sa.String(64)),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM knowledge_base_file_purges LIMIT 1")):
        raise RuntimeError("Cannot discard irreversible file purge receipts")
    op.drop_table("knowledge_base_file_purges")
