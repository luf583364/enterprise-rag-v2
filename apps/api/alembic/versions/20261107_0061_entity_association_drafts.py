"""Association drafts share entity registry publication, history and audit."""
import sqlalchemy as sa
from alembic import op

revision = "20261107_0061"
down_revision = "20261107_0060"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "entity_registry_association_drafts",
        sa.Column("association_id", sa.String(80), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM entity_registry_association_drafts LIMIT 1")).first():
        raise RuntimeError("Archive associations before downgrade; disable the feature for a safe rollback")
    op.drop_table("entity_registry_association_drafts")
