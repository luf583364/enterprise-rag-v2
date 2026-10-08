"""Immutable per-Release document business date review sidecar.

Revision ID: 20260929_0053
Revises: 20260928_0052
"""

import sqlalchemy as sa
from alembic import op

revision = "20260929_0053"
down_revision = "20260928_0052"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "release_business_date_reviews",
        sa.Column("kb_id", sa.String(64), primary_key=True),
        sa.Column("release_id", sa.String(256), primary_key=True),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("release_manifest_hash", sa.String(64), nullable=False),
        sa.Column("content_version_id", sa.String(256), nullable=False),
        sa.Column("content_manifest_hash", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("review_hash", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["kb_id", "release_id"],
            ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
            name="fk_release_business_date_review_release",
            ondelete="RESTRICT",
        ),
    )
    if op.get_bind().dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_release_business_date_reviews_no_update
            BEFORE UPDATE ON release_business_date_reviews
            BEGIN SELECT RAISE(ABORT, 'release business date reviews are immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_release_business_date_reviews_no_delete
            BEFORE DELETE ON release_business_date_reviews
            BEGIN SELECT RAISE(ABORT, 'release business date reviews are immutable'); END
        """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM release_business_date_reviews")):
        raise RuntimeError("business date reviews prevent destructive downgrade")
    op.drop_table("release_business_date_reviews")
