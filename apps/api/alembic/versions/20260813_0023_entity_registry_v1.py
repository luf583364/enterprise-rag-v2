"""add versioned entity-registry application state

Revision ID: 20260813_0023
Revises: 20260812_0022
Create Date: 2026-08-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260813_0023"
down_revision: str | None = "20260812_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    if "entity_registry_drafts" not in existing:
        op.create_table(
            "entity_registry_drafts",
            sa.Column("entity_id", sa.String(length=80), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("draft_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("updated_at", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("entity_id"),
        )
        for name in ("enabled", "created_at", "updated_at"):
            _create_index_if_missing(
                f"ix_entity_registry_drafts_{name}",
                "entity_registry_drafts",
                [name],
            )
    if "entity_registry_releases" not in existing:
        op.create_table(
            "entity_registry_releases",
            sa.Column("release_id", sa.String(length=80), nullable=False),
            sa.Column("release_version", sa.Integer(), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("entity_content_version", sa.String(length=128), nullable=False),
            sa.Column("snapshot_json", sa.JSON(), nullable=False),
            sa.Column("idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("published_at", sa.String(length=64), nullable=False),
            sa.Column("published_by", sa.String(length=128), nullable=False),
            sa.Column("change_summary", sa.String(length=512), nullable=False, server_default=""),
            sa.PrimaryKeyConstraint("release_id"),
            sa.UniqueConstraint("release_version", name="uq_entity_registry_release_version"),
            sa.UniqueConstraint("idempotency_key", name="uq_entity_registry_release_idempotency"),
        )
        for name in ("content_sha256", "entity_content_version", "published_at", "published_by"):
            _create_index_if_missing(
                f"ix_entity_registry_releases_{name}",
                "entity_registry_releases",
                [name],
            )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_entity_registry_releases_immutable_update
            BEFORE UPDATE ON entity_registry_releases
            BEGIN
                SELECT RAISE(ABORT, 'entity registry releases are immutable');
            END
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_entity_registry_releases_immutable_delete
            BEFORE DELETE ON entity_registry_releases
            BEGIN
                SELECT RAISE(ABORT, 'entity registry releases are immutable');
            END
            """
        )
    if "entity_registry_runtime_pointer" not in existing:
        op.create_table(
            "entity_registry_runtime_pointer",
            sa.Column("pointer_id", sa.String(length=32), nullable=False),
            sa.Column("active_release_id", sa.String(length=80), nullable=True),
            sa.Column("active_release_version", sa.Integer(), nullable=True),
            sa.Column("entity_content_version", sa.String(length=128), nullable=True),
            sa.Column("updated_at", sa.String(length=64), nullable=False),
            sa.Column("updated_by", sa.String(length=128), nullable=False),
            sa.CheckConstraint(
                "pointer_id = 'entity_registry_v1'",
                name="ck_entity_registry_runtime_pointer_singleton",
            ),
            sa.PrimaryKeyConstraint("pointer_id"),
        )
        _create_index_if_missing(
            "ix_entity_registry_runtime_pointer_updated_at",
            "entity_registry_runtime_pointer",
            ["updated_at"],
        )
    if "entity_registry_audit" not in existing:
        op.create_table(
            "entity_registry_audit",
            sa.Column("audit_id", sa.String(length=80), nullable=False),
            sa.Column("action", sa.String(length=48), nullable=False),
            sa.Column("actor_id", sa.String(length=128), nullable=False),
            sa.Column("entity_id", sa.String(length=80), nullable=True),
            sa.Column("release_id", sa.String(length=80), nullable=True),
            sa.Column("detail_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("audit_id"),
        )
        for name in ("action", "actor_id", "entity_id", "release_id", "created_at"):
            _create_index_if_missing(
                f"ix_entity_registry_audit_{name}",
                "entity_registry_audit",
                [name],
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    if "entity_registry_releases" in existing:
        op.execute("DROP TRIGGER IF EXISTS trg_entity_registry_releases_immutable_update")
        op.execute("DROP TRIGGER IF EXISTS trg_entity_registry_releases_immutable_delete")
    for table_name in (
        "entity_registry_audit",
        "entity_registry_runtime_pointer",
        "entity_registry_releases",
        "entity_registry_drafts",
    ):
        if table_name in existing:
            op.drop_table(table_name)


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str]) -> None:
    existing_indexes = {
        index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table_name)
    }
    if index_name not in existing_indexes:
        op.create_index(index_name, table_name, columns, unique=False)
