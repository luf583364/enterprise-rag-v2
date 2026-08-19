"""repair create_all bootstrap integrity for entity-registry releases

Revision ID: 20260815_0024
Revises: 20260813_0023
Create Date: 2026-08-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0024"
down_revision: str | None = "20260813_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ENTITY_REGISTRY_COLUMNS = {
    "entity_registry_drafts": {
        "entity_id",
        "revision",
        "enabled",
        "draft_json",
        "created_at",
        "updated_at",
    },
    "entity_registry_releases": {
        "release_id",
        "release_version",
        "content_sha256",
        "entity_content_version",
        "snapshot_json",
        "idempotency_key",
        "published_at",
        "published_by",
        "change_summary",
    },
    "entity_registry_runtime_pointer": {
        "pointer_id",
        "active_release_id",
        "active_release_version",
        "entity_content_version",
        "updated_at",
        "updated_by",
    },
    "entity_registry_audit": {
        "audit_id",
        "action",
        "actor_id",
        "entity_id",
        "release_id",
        "detail_json",
        "created_at",
    },
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for table_name, required_columns in _ENTITY_REGISTRY_COLUMNS.items():
        if table_name not in tables:
            raise RuntimeError(f"0023 preflight failed: missing table {table_name}")
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        missing_columns = required_columns - actual_columns
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise RuntimeError(f"0023 preflight failed: {table_name} missing {missing}")

    # 0023 created these triggers only when it created the table. A database
    # bootstrapped earlier through Base.metadata.create_all() already had the
    # table, so the trigger branch was skipped. Install the promised invariant
    # for both histories. Existing legacy table_facts/vector_records are left
    # untouched because audited orphan rows make retroactive FKs unsafe.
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


def downgrade() -> None:
    # These triggers are part of 0023's intended invariant. Removing them would
    # make a create_all -> stamp history weaker than a migration-created one.
    pass
