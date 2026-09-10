"""Private catalog with durable deletion markers; no file migration."""

from alembic import op
import sqlalchemy as sa

revision = "20260908_0037"
down_revision = "20260908_0036"
branch_labels = depends_on = None


def upgrade() -> None:
    strings = {
        "attachment_ref": 64,
        "actor_id": 64,
        "source_session_id": 64,
        "file_name": 512,
        "content_type": 255,
        "source_type": 16,
        "created_at": 64,
        "updated_at": 64,
        "content_sha256": 64,
        "state": 16,
    }
    op.create_table(
        "chat_attachment_catalog",
        *(
            sa.Column(name, sa.String(size), nullable=False, primary_key=name == "attachment_ref")
            for name, size in strings.items()
        ),
        *(
            sa.Column(name, sa.String(64), nullable=True)
            for name in (
                "source_job_id",
                "delete_requested_at",
                "cleanup_after",
                "last_cleanup_error_code",
            )
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_truncated", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cleanup_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "state IN ('staging','ready','unavailable','delete_pending','deleted')",
            name="ck_attachment_catalog_state",
        ),
        sa.CheckConstraint(
            "size_bytes >= 0 AND revision >= 0", name="ck_attachment_catalog_bounds"
        ),
    )
    op.create_index(
        "ix_attachment_catalog_owner_page",
        "chat_attachment_catalog",
        ["actor_id", "state", "created_at", "attachment_ref"],
    )
    op.create_index(
        "ix_attachment_catalog_session_page",
        "chat_attachment_catalog",
        ["actor_id", "source_session_id", "created_at", "attachment_ref"],
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM chat_attachment_catalog")):
        raise RuntimeError(
            "nonempty attachment catalog cannot be downgraded: preserve revocation markers"
        )
    op.drop_table("chat_attachment_catalog")
