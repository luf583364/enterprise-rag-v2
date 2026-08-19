"""add immutable knowledge-base release/version control-plane schema

Revision ID: 20260815_0025
Revises: 20260815_0024
Create Date: 2026-08-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_0025"
down_revision: str | None = "20260815_0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_INDEX_SCHEMA = "legacy-index-version.v0"
_SCHEMA_REPAIR_TABLE = "knowledge_base_schema_repairs"
_CREATED_INDEX_REPAIR = "0025-created-index-versions"
_RELEASE_DATA_TABLES = (
    "knowledge_base_documents",
    "document_revisions",
    "knowledge_base_content_versions",
    "knowledge_base_content_manifest_items",
    "knowledge_base_table_fact_index_versions",
    "knowledge_base_profile_drafts",
    "knowledge_base_profile_versions",
    "knowledge_base_profile_index_versions",
    "knowledge_base_profile_index_members",
    "knowledge_base_releases",
    "knowledge_base_change_jobs",
    "knowledge_base_activation_events",
)


def upgrade() -> None:
    _ensure_schema_repair_table()
    _add_knowledge_base_columns()
    _create_document_tables()
    _extend_index_versions()
    _create_profile_and_release_tables()
    _add_active_release_constraint()
    _install_immutability_triggers()


def downgrade() -> None:
    _assert_release_schema_empty_for_downgrade()
    created_index_versions = _has_schema_repair(_CREATED_INDEX_REPAIR)
    _drop_immutability_triggers()
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "knowledge_bases" in tables:
        columns = _column_names("knowledge_bases")
        check_names = _check_names("knowledge_bases")
        foreign_key_names = _foreign_key_names("knowledge_bases")
        with op.batch_alter_table("knowledge_bases") as batch:
            if "fk_knowledge_bases_active_release" in foreign_key_names:
                batch.drop_constraint("fk_knowledge_bases_active_release", type_="foreignkey")
            if "ck_knowledge_bases_release_pointer_state" in check_names:
                batch.drop_constraint("ck_knowledge_bases_release_pointer_state", type_="check")
            if "ck_knowledge_bases_row_version" in check_names:
                batch.drop_constraint("ck_knowledge_bases_row_version", type_="check")

    for table_name in (
        "knowledge_base_activation_events",
        "knowledge_base_releases",
        "knowledge_base_profile_index_members",
        "knowledge_base_profile_index_versions",
        "knowledge_base_change_jobs",
        "knowledge_base_table_fact_index_versions",
        "knowledge_base_profile_versions",
        "knowledge_base_profile_drafts",
    ):
        if table_name in set(sa.inspect(bind).get_table_names()):
            op.drop_table(table_name)

    if "index_versions" in set(sa.inspect(bind).get_table_names()):
        columns = _column_names("index_versions")
        if "schema_version" in columns:
            op.execute(
                "DELETE FROM index_versions "
                "WHERE schema_version='knowledge-base-document-index-version.v1'"
            )
        unique_names = _unique_names("index_versions")
        foreign_key_names = _foreign_key_names("index_versions")
        with op.batch_alter_table("index_versions") as batch:
            if "fk_index_versions_content_version" in foreign_key_names:
                batch.drop_constraint("fk_index_versions_content_version", type_="foreignkey")
            if "ck_index_versions_release_state" in _check_names("index_versions"):
                batch.drop_constraint("ck_index_versions_release_state", type_="check")
            for name in (
                "uq_index_versions_kb_id_version",
                "uq_index_versions_kb_id_index_id",
            ):
                if name in unique_names:
                    batch.drop_constraint(name, type_="unique")
            for name in (
                "failure_code",
                "retain_until",
                "ready_at",
                "artifact_hash",
                "content_manifest_hash",
                "content_version_id",
                "schema_version",
            ):
                if name in columns:
                    batch.drop_column(name)
            if "collection" in columns:
                batch.alter_column(
                    "collection",
                    existing_type=sa.String(length=128),
                    nullable=False,
                )
            if "index_id" in columns:
                batch.alter_column(
                    "index_id",
                    existing_type=sa.String(length=256),
                    type_=sa.String(length=96),
                    nullable=False,
                )

    for table_name in (
        "knowledge_base_content_manifest_items",
        "knowledge_base_content_versions",
        "document_revisions",
        "knowledge_base_documents",
    ):
        if table_name in set(sa.inspect(bind).get_table_names()):
            op.drop_table(table_name)

    if "knowledge_bases" in set(sa.inspect(bind).get_table_names()):
        columns = _column_names("knowledge_bases")
        with op.batch_alter_table("knowledge_bases") as batch:
            for name in (
                "migration_state",
                "emergency_disabled",
                "row_version",
                "active_release_id",
                "updated_at",
            ):
                if name in columns:
                    batch.drop_column(name)
    if created_index_versions and "index_versions" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("index_versions")
    if _SCHEMA_REPAIR_TABLE in set(sa.inspect(bind).get_table_names()):
        op.drop_table(_SCHEMA_REPAIR_TABLE)


def _ensure_schema_repair_table() -> None:
    if _SCHEMA_REPAIR_TABLE not in set(sa.inspect(op.get_bind()).get_table_names()):
        op.create_table(
            _SCHEMA_REPAIR_TABLE,
            sa.Column("repair_key", sa.String(length=128), nullable=False),
            sa.PrimaryKeyConstraint("repair_key"),
        )


def _add_knowledge_base_columns() -> None:
    if "knowledge_bases" not in set(sa.inspect(op.get_bind()).get_table_names()):
        raise RuntimeError("knowledge_bases must exist before 0025")
    columns = _column_names("knowledge_bases")
    additions = (
        (
            "active_release_id",
            sa.Column("active_release_id", sa.String(length=256), nullable=True),
        ),
        (
            "row_version",
            sa.Column("row_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        ),
        (
            "emergency_disabled",
            sa.Column(
                "emergency_disabled", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
        ),
        (
            "migration_state",
            sa.Column(
                "migration_state",
                sa.String(length=16),
                nullable=False,
                server_default="legacy",
            ),
        ),
    )
    for name, column in additions:
        if name not in columns:
            op.add_column("knowledge_bases", column)

    if "updated_at" not in columns:
        op.add_column(
            "knowledge_bases",
            sa.Column("updated_at", sa.String(length=64), nullable=True),
        )
        op.execute("UPDATE knowledge_bases SET updated_at=created_at WHERE updated_at IS NULL")
        with op.batch_alter_table("knowledge_bases") as batch:
            batch.alter_column(
                "updated_at",
                existing_type=sa.String(length=64),
                nullable=False,
            )


def _create_document_tables() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "knowledge_base_documents" not in existing:
        op.create_table(
            "knowledge_base_documents",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("document_id", sa.String(length=64), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("tombstoned_at", sa.String(length=64), nullable=True),
            sa.Column(
                "emergency_disabled", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_documents_kb",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "document_id"),
        )
    if "document_revisions" not in existing:
        op.create_table(
            "document_revisions",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("revision_id", sa.String(length=256), nullable=False),
            sa.Column("document_id", sa.String(length=64), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("revision_number", sa.Integer(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("byte_size", sa.Integer(), nullable=False),
            sa.Column("media_type", sa.String(length=128), nullable=False),
            sa.Column("storage_ref", sa.String(length=1024), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.ForeignKeyConstraint(
                ["kb_id", "document_id"],
                ["knowledge_base_documents.kb_id", "knowledge_base_documents.document_id"],
                name="fk_document_revisions_document",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "revision_id"),
            sa.UniqueConstraint(
                "kb_id",
                "document_id",
                "revision_number",
                name="uq_document_revisions_number",
            ),
            sa.UniqueConstraint(
                "kb_id",
                "document_id",
                "revision_id",
                "revision_number",
                "content_hash",
                name="uq_document_revisions_manifest_binding",
            ),
        )
    if "knowledge_base_content_versions" not in existing:
        op.create_table(
            "knowledge_base_content_versions",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("content_version_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("manifest_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.Column("failure_code", sa.String(length=128), nullable=True),
            sa.CheckConstraint(
                "status IN ('building', 'ready', 'failed')",
                name="ck_kb_content_versions_status",
            ),
            sa.CheckConstraint(
                "(status = 'failed' AND failure_code IS NOT NULL) OR "
                "(status != 'failed' AND failure_code IS NULL)",
                name="ck_kb_content_versions_failure",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_content_versions_kb",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "content_version_id"),
            sa.UniqueConstraint("kb_id", "version", name="uq_kb_content_versions_number"),
        )
    if "knowledge_base_content_manifest_items" not in existing:
        op.create_table(
            "knowledge_base_content_manifest_items",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("content_version_id", sa.String(length=256), nullable=False),
            sa.Column("document_id", sa.String(length=64), nullable=False),
            sa.Column("revision_id", sa.String(length=256), nullable=False),
            sa.Column("revision_number", sa.Integer(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=512), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(
                ["kb_id", "content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_kb_manifest_items_content_version",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "document_id", "revision_id", "revision_number", "content_hash"],
                [
                    "document_revisions.kb_id",
                    "document_revisions.document_id",
                    "document_revisions.revision_id",
                    "document_revisions.revision_number",
                    "document_revisions.content_hash",
                ],
                name="fk_kb_manifest_items_revision",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "content_version_id", "document_id"),
            sa.UniqueConstraint(
                "kb_id",
                "content_version_id",
                "ordinal",
                name="uq_kb_manifest_items_ordinal",
            ),
        )


def _extend_index_versions() -> None:
    if "index_versions" not in set(sa.inspect(op.get_bind()).get_table_names()):
        # Historical tests and some bootstrap databases stamped the baseline
        # after creating only the KB/ingestion subset. Converge that supported
        # sparse history without inventing any index rows.
        op.execute(
            sa.text(
                f"INSERT INTO {_SCHEMA_REPAIR_TABLE} (repair_key) VALUES (:repair_key)"
            ).bindparams(repair_key=_CREATED_INDEX_REPAIR)
        )
        op.create_table(
            "index_versions",
            sa.Column("index_id", sa.String(length=256), nullable=False),
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("collection", sa.String(length=128), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("embedding_fingerprint", sa.String(length=80), nullable=False),
            sa.Column("chunk_count", sa.Integer(), nullable=False),
            sa.Column("validation_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("activated_at", sa.String(length=64), nullable=True),
            sa.Column(
                "schema_version",
                sa.String(length=64),
                nullable=False,
                server_default=_LEGACY_INDEX_SCHEMA,
            ),
            sa.Column("content_version_id", sa.String(length=256), nullable=True),
            sa.Column("content_manifest_hash", sa.String(length=64), nullable=True),
            sa.Column("artifact_hash", sa.String(length=64), nullable=True),
            sa.Column("ready_at", sa.String(length=64), nullable=True),
            sa.Column("retain_until", sa.String(length=64), nullable=True),
            sa.Column("failure_code", sa.String(length=128), nullable=True),
            sa.ForeignKeyConstraint(
                ["kb_id", "content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_index_versions_content_version",
                ondelete="RESTRICT",
            ),
            sa.CheckConstraint(
                "schema_version != 'knowledge-base-document-index-version.v1' OR ("
                "version >= 1 AND chunk_count >= 0 AND "
                "status IN ('building', 'ready', 'failed') AND "
                "content_version_id IS NOT NULL AND content_manifest_hash IS NOT NULL AND "
                "retain_until IS NOT NULL AND ("
                "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
                "AND failure_code IS NULL) OR "
                "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
                "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)))",
                name="ck_index_versions_release_state",
            ),
            sa.PrimaryKeyConstraint("index_id"),
            sa.UniqueConstraint("kb_id", "index_id", name="uq_index_versions_kb_id_index_id"),
            sa.UniqueConstraint("kb_id", "version", name="uq_index_versions_kb_id_version"),
        )
        op.create_index("ix_index_versions_kb_id", "index_versions", ["kb_id"], unique=False)
        op.create_index("ix_index_versions_status", "index_versions", ["status"], unique=False)
        return
    columns = _column_names("index_versions")
    additions = (
        (
            "schema_version",
            sa.Column(
                "schema_version",
                sa.String(length=64),
                nullable=False,
                server_default=_LEGACY_INDEX_SCHEMA,
            ),
        ),
        (
            "content_version_id",
            sa.Column("content_version_id", sa.String(length=256), nullable=True),
        ),
        (
            "content_manifest_hash",
            sa.Column("content_manifest_hash", sa.String(length=64), nullable=True),
        ),
        ("artifact_hash", sa.Column("artifact_hash", sa.String(length=64), nullable=True)),
        ("ready_at", sa.Column("ready_at", sa.String(length=64), nullable=True)),
        ("retain_until", sa.Column("retain_until", sa.String(length=64), nullable=True)),
        ("failure_code", sa.Column("failure_code", sa.String(length=128), nullable=True)),
    )
    for name, column in additions:
        if name not in columns:
            op.add_column("index_versions", column)

    columns = _column_names("index_versions")
    collection = next(
        column
        for column in sa.inspect(op.get_bind()).get_columns("index_versions")
        if column["name"] == "collection"
    )
    unique_names = _unique_names("index_versions")
    foreign_key_names = _foreign_key_names("index_versions")
    check_names = _check_names("index_versions")
    with op.batch_alter_table("index_versions") as batch:
        batch.alter_column(
            "index_id",
            existing_type=sa.String(length=96),
            type_=sa.String(length=256),
            nullable=False,
        )
        if not collection["nullable"]:
            batch.alter_column("collection", existing_type=sa.String(length=128), nullable=True)
        if "uq_index_versions_kb_id_index_id" not in unique_names:
            batch.create_unique_constraint(
                "uq_index_versions_kb_id_index_id", ["kb_id", "index_id"]
            )
        if "uq_index_versions_kb_id_version" not in unique_names:
            batch.create_unique_constraint("uq_index_versions_kb_id_version", ["kb_id", "version"])
        if "fk_index_versions_content_version" not in foreign_key_names:
            batch.create_foreign_key(
                "fk_index_versions_content_version",
                "knowledge_base_content_versions",
                ["kb_id", "content_version_id"],
                ["kb_id", "content_version_id"],
                ondelete="RESTRICT",
            )
        if "ck_index_versions_release_state" not in check_names:
            batch.create_check_constraint(
                "ck_index_versions_release_state",
                "schema_version != 'knowledge-base-document-index-version.v1' OR ("
                "version >= 1 AND chunk_count >= 0 AND "
                "status IN ('building', 'ready', 'failed') AND "
                "content_version_id IS NOT NULL AND content_manifest_hash IS NOT NULL AND "
                "retain_until IS NOT NULL AND ("
                "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
                "AND failure_code IS NULL) OR "
                "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
                "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)))",
            )


def _create_profile_and_release_tables() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "knowledge_base_table_fact_index_versions" not in existing:
        op.create_table(
            "knowledge_base_table_fact_index_versions",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("table_fact_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("content_version_id", sa.String(length=256), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("content_manifest_hash", sa.String(length=64), nullable=False),
            sa.Column("artifact_hash", sa.String(length=64), nullable=True),
            sa.Column("fact_count", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("ready_at", sa.String(length=64), nullable=True),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.Column("failure_code", sa.String(length=128), nullable=True),
            sa.CheckConstraint(
                "status IN ('building', 'ready', 'failed')",
                name="ck_kb_table_fact_indexes_status",
            ),
            sa.CheckConstraint(
                "version >= 1 AND fact_count >= 0",
                name="ck_kb_table_fact_indexes_size",
            ),
            sa.CheckConstraint(
                "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
                "AND failure_code IS NULL) OR "
                "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
                "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
                name="ck_kb_table_fact_indexes_state",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_kb_table_fact_indexes_content_version",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "table_fact_index_version_id"),
            sa.UniqueConstraint("kb_id", "version", name="uq_kb_table_fact_indexes_number"),
        )
    if "knowledge_base_profile_drafts" not in existing:
        op.create_table(
            "knowledge_base_profile_drafts",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("profile_draft_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=256), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("routing_terms_json", sa.JSON(), nullable=False),
            sa.Column("business_domains_json", sa.JSON(), nullable=False),
            sa.Column("entity_types_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("created_by", sa.String(length=256), nullable=False),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_profile_drafts_kb",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "profile_draft_id"),
        )
    if "knowledge_base_profile_versions" not in existing:
        op.create_table(
            "knowledge_base_profile_versions",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("profile_version_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=256), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("routing_terms_json", sa.JSON(), nullable=False),
            sa.Column("business_domains_json", sa.JSON(), nullable=False),
            sa.Column("entity_types_json", sa.JSON(), nullable=False),
            sa.Column("approved_by", sa.String(length=256), nullable=False),
            sa.Column("approved_at", sa.String(length=64), nullable=False),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_profile_versions_kb",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "profile_version_id"),
            sa.UniqueConstraint("kb_id", "version", name="uq_kb_profile_versions_number"),
            sa.CheckConstraint("version >= 1", name="ck_kb_profile_versions_version"),
        )
    if "knowledge_base_profile_index_versions" not in existing:
        op.create_table(
            "knowledge_base_profile_index_versions",
            sa.Column("profile_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("artifact_hash", sa.String(length=64), nullable=True),
            sa.Column("embedding_fingerprint", sa.String(length=256), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("ready_at", sa.String(length=64), nullable=True),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.Column("failure_code", sa.String(length=128), nullable=True),
            sa.CheckConstraint(
                "status IN ('building', 'ready', 'failed')",
                name="ck_kb_profile_index_versions_status",
            ),
            sa.CheckConstraint("version >= 1", name="ck_kb_profile_index_versions_version"),
            sa.CheckConstraint(
                "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
                "AND failure_code IS NULL) OR "
                "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
                "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
                name="ck_kb_profile_index_versions_state",
            ),
            sa.PrimaryKeyConstraint("profile_index_version_id"),
            sa.UniqueConstraint("version", name="uq_kb_profile_index_versions_number"),
        )
    if "knowledge_base_profile_index_members" not in existing:
        op.create_table(
            "knowledge_base_profile_index_members",
            sa.Column("profile_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("profile_version_id", sa.String(length=256), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(
                ["profile_index_version_id"],
                ["knowledge_base_profile_index_versions.profile_index_version_id"],
                name="fk_kb_profile_index_members_index",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "profile_version_id"],
                [
                    "knowledge_base_profile_versions.kb_id",
                    "knowledge_base_profile_versions.profile_version_id",
                ],
                name="fk_kb_profile_index_members_profile",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("profile_index_version_id", "kb_id", "profile_version_id"),
            sa.UniqueConstraint(
                "profile_index_version_id",
                "ordinal",
                name="uq_kb_profile_index_members_ordinal",
            ),
            sa.CheckConstraint("ordinal >= 0", name="ck_kb_profile_index_members_ordinal"),
        )
    if "knowledge_base_change_jobs" not in existing:
        op.create_table(
            "knowledge_base_change_jobs",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("change_job_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("idempotency_key", sa.String(length=256), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("change_json", sa.JSON(), nullable=False),
            sa.Column("attempt_count", sa.Integer(), nullable=False),
            sa.Column("max_attempts", sa.Integer(), nullable=False),
            sa.Column("base_content_version_id", sa.String(length=256), nullable=True),
            sa.Column("result_content_version_id", sa.String(length=256), nullable=True),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("updated_at", sa.String(length=64), nullable=False),
            sa.Column("started_at", sa.String(length=64), nullable=True),
            sa.Column("completed_at", sa.String(length=64), nullable=True),
            sa.Column("error_json", sa.JSON(), nullable=True),
            sa.CheckConstraint(
                "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
                name="ck_kb_change_jobs_status",
            ),
            sa.CheckConstraint(
                "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
                name="ck_kb_change_jobs_attempts",
            ),
            sa.CheckConstraint("max_attempts <= 20", name="ck_kb_change_jobs_max_attempts"),
            sa.CheckConstraint(
                "status != 'failed' OR error_json IS NULL "
                "OR COALESCE(json_extract(error_json, '$.retryable'), 0) = 0 "
                "OR attempt_count = max_attempts",
                name="ck_kb_change_jobs_retryable_terminal",
            ),
            sa.CheckConstraint(
                "(status = 'queued' AND started_at IS NULL AND completed_at IS NULL "
                "AND error_json IS NULL AND result_content_version_id IS NULL) OR "
                "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL "
                "AND error_json IS NULL AND result_content_version_id IS NULL) OR "
                "(status = 'succeeded' AND started_at IS NOT NULL AND completed_at IS NOT NULL "
                "AND error_json IS NULL AND result_content_version_id IS NOT NULL) OR "
                "(status = 'failed' AND completed_at IS NOT NULL AND error_json IS NOT NULL "
                "AND result_content_version_id IS NULL) OR "
                "(status = 'cancelled' AND completed_at IS NOT NULL AND error_json IS NULL "
                "AND result_content_version_id IS NULL)",
                name="ck_kb_change_jobs_state",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_change_jobs_kb",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "base_content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_kb_change_jobs_base_content",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "result_content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_kb_change_jobs_result_content",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "change_job_id"),
            sa.UniqueConstraint("kb_id", "idempotency_key", name="uq_kb_change_jobs_idempotency"),
        )
    if "knowledge_base_releases" not in existing:
        op.create_table(
            "knowledge_base_releases",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("release_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("release_number", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("content_version_id", sa.String(length=256), nullable=False),
            sa.Column("document_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("table_fact_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("profile_version_id", sa.String(length=256), nullable=False),
            sa.Column("profile_index_version_id", sa.String(length=256), nullable=False),
            sa.Column("manifest_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("ready_at", sa.String(length=64), nullable=True),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.Column("failure_code", sa.String(length=128), nullable=True),
            sa.CheckConstraint(
                "status IN ('building', 'ready', 'failed')", name="ck_kb_releases_status"
            ),
            sa.ForeignKeyConstraint(
                ["kb_id"],
                ["knowledge_bases.kb_id"],
                name="fk_kb_releases_kb",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "content_version_id"],
                [
                    "knowledge_base_content_versions.kb_id",
                    "knowledge_base_content_versions.content_version_id",
                ],
                name="fk_kb_releases_content_version",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "document_index_version_id"],
                ["index_versions.kb_id", "index_versions.index_id"],
                name="fk_kb_releases_document_index",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "table_fact_index_version_id"],
                [
                    "knowledge_base_table_fact_index_versions.kb_id",
                    "knowledge_base_table_fact_index_versions.table_fact_index_version_id",
                ],
                name="fk_kb_releases_table_fact_index",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "profile_version_id"],
                [
                    "knowledge_base_profile_versions.kb_id",
                    "knowledge_base_profile_versions.profile_version_id",
                ],
                name="fk_kb_releases_profile_version",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["profile_index_version_id"],
                ["knowledge_base_profile_index_versions.profile_index_version_id"],
                name="fk_kb_releases_profile_index",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["profile_index_version_id", "kb_id", "profile_version_id"],
                [
                    "knowledge_base_profile_index_members.profile_index_version_id",
                    "knowledge_base_profile_index_members.kb_id",
                    "knowledge_base_profile_index_members.profile_version_id",
                ],
                name="fk_kb_releases_profile_index_member",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "release_id"),
            sa.UniqueConstraint("kb_id", "release_id", name="uq_kb_releases_kb_id_release_id"),
            sa.UniqueConstraint("kb_id", "release_number", name="uq_kb_releases_number"),
            sa.CheckConstraint("release_number >= 1", name="ck_kb_releases_number"),
            sa.CheckConstraint(
                "(status = 'ready' AND ready_at IS NOT NULL AND failure_code IS NULL) OR "
                "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
                "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
                name="ck_kb_releases_state",
            ),
        )
    if "knowledge_base_activation_events" not in existing:
        op.create_table(
            "knowledge_base_activation_events",
            sa.Column("kb_id", sa.String(length=64), nullable=False),
            sa.Column("activation_event_id", sa.String(length=256), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("action", sa.String(length=16), nullable=False),
            sa.Column("previous_release_id", sa.String(length=256), nullable=True),
            sa.Column("release_id", sa.String(length=256), nullable=False),
            sa.Column("expected_row_version", sa.Integer(), nullable=False),
            sa.Column("resulting_row_version", sa.Integer(), nullable=False),
            sa.Column("actor_id", sa.String(length=256), nullable=False),
            sa.Column("reason", sa.String(length=512), nullable=False),
            sa.Column("occurred_at", sa.String(length=64), nullable=False),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.CheckConstraint(
                "action IN ('activate', 'rollback')", name="ck_kb_activation_events_action"
            ),
            sa.CheckConstraint(
                "resulting_row_version = expected_row_version + 1",
                name="ck_kb_activation_events_row_version",
            ),
            sa.CheckConstraint(
                "expected_row_version >= 0",
                name="ck_kb_activation_events_expected_row_version",
            ),
            sa.CheckConstraint(
                "action != 'rollback' OR previous_release_id IS NOT NULL",
                name="ck_kb_activation_events_rollback_previous",
            ),
            sa.CheckConstraint(
                "previous_release_id IS NULL OR previous_release_id != release_id",
                name="ck_kb_activation_events_release_change",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "previous_release_id"],
                ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
                name="fk_kb_activation_events_previous_release",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["kb_id", "release_id"],
                ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
                name="fk_kb_activation_events_release",
                ondelete="RESTRICT",
            ),
            sa.PrimaryKeyConstraint("kb_id", "activation_event_id"),
        )


def _add_active_release_constraint() -> None:
    check_names = _check_names("knowledge_bases")
    with op.batch_alter_table("knowledge_bases") as batch:
        if "ck_knowledge_bases_release_pointer_state" not in check_names:
            batch.create_check_constraint(
                "ck_knowledge_bases_release_pointer_state",
                "(migration_state = 'legacy' AND active_release_id IS NULL) OR "
                "(migration_state = 'release_v1' AND active_release_id IS NOT NULL)",
            )
        if "ck_knowledge_bases_row_version" not in check_names:
            batch.create_check_constraint(
                "ck_knowledge_bases_row_version",
                "row_version >= 0",
            )


_TRIGGERS: tuple[tuple[str, str], ...] = (
    (
        "trg_knowledge_bases_active_release_ready_insert",
        "BEFORE INSERT ON knowledge_bases "
        "WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM knowledge_base_releases r WHERE r.kb_id=NEW.kb_id "
        "AND r.release_id=NEW.active_release_id AND r.status='ready') "
        "BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END",
    ),
    (
        "trg_knowledge_bases_active_release_ready_update",
        "BEFORE UPDATE OF active_release_id, migration_state ON knowledge_bases "
        "WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM knowledge_base_releases r WHERE r.kb_id=NEW.kb_id "
        "AND r.release_id=NEW.active_release_id AND r.status='ready') "
        "BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END",
    ),
    (
        "trg_document_revisions_immutable_update",
        "BEFORE UPDATE ON document_revisions "
        "BEGIN SELECT RAISE(ABORT, 'document revisions are immutable'); END",
    ),
    (
        "trg_document_revisions_immutable_delete",
        "BEFORE DELETE ON document_revisions "
        "BEGIN SELECT RAISE(ABORT, 'document revisions are immutable'); END",
    ),
    (
        "trg_kb_content_versions_terminal_update",
        "BEFORE UPDATE ON knowledge_base_content_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal content versions are immutable'); END",
    ),
    (
        "trg_kb_content_versions_terminal_delete",
        "BEFORE DELETE ON knowledge_base_content_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal content versions are immutable'); END",
    ),
    (
        "trg_kb_manifest_items_terminal_insert",
        "BEFORE INSERT ON knowledge_base_content_manifest_items "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_content_versions v "
        "WHERE v.kb_id=NEW.kb_id AND v.content_version_id=NEW.content_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END",
    ),
    (
        "trg_kb_manifest_items_terminal_update",
        "BEFORE UPDATE ON knowledge_base_content_manifest_items "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_content_versions v "
        "WHERE v.kb_id=OLD.kb_id AND v.content_version_id=OLD.content_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END",
    ),
    (
        "trg_kb_manifest_items_terminal_delete",
        "BEFORE DELETE ON knowledge_base_content_manifest_items "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_content_versions v "
        "WHERE v.kb_id=OLD.kb_id AND v.content_version_id=OLD.content_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END",
    ),
    (
        "trg_index_versions_release_terminal_update",
        "BEFORE UPDATE ON index_versions "
        "WHEN OLD.schema_version='knowledge-base-document-index-version.v1' "
        "AND OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal document index versions are immutable'); END",
    ),
    (
        "trg_index_versions_release_terminal_delete",
        "BEFORE DELETE ON index_versions "
        "WHEN OLD.schema_version='knowledge-base-document-index-version.v1' "
        "AND OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal document index versions are immutable'); END",
    ),
    (
        "trg_kb_table_fact_indexes_terminal_update",
        "BEFORE UPDATE ON knowledge_base_table_fact_index_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal table fact index versions are immutable'); END",
    ),
    (
        "trg_kb_table_fact_indexes_terminal_delete",
        "BEFORE DELETE ON knowledge_base_table_fact_index_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal table fact index versions are immutable'); END",
    ),
    (
        "trg_kb_profile_versions_immutable_update",
        "BEFORE UPDATE ON knowledge_base_profile_versions "
        "BEGIN SELECT RAISE(ABORT, 'profile versions are immutable'); END",
    ),
    (
        "trg_kb_profile_versions_immutable_delete",
        "BEFORE DELETE ON knowledge_base_profile_versions "
        "BEGIN SELECT RAISE(ABORT, 'profile versions are immutable'); END",
    ),
    (
        "trg_kb_profile_indexes_terminal_update",
        "BEFORE UPDATE ON knowledge_base_profile_index_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal profile index versions are immutable'); END",
    ),
    (
        "trg_kb_profile_indexes_terminal_delete",
        "BEFORE DELETE ON knowledge_base_profile_index_versions "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal profile index versions are immutable'); END",
    ),
    (
        "trg_kb_profile_index_members_terminal_insert",
        "BEFORE INSERT ON knowledge_base_profile_index_members "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_profile_index_versions v "
        "WHERE v.profile_index_version_id=NEW.profile_index_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END",
    ),
    (
        "trg_kb_profile_index_members_terminal_update",
        "BEFORE UPDATE ON knowledge_base_profile_index_members "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_profile_index_versions v "
        "WHERE v.profile_index_version_id=OLD.profile_index_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END",
    ),
    (
        "trg_kb_profile_index_members_terminal_delete",
        "BEFORE DELETE ON knowledge_base_profile_index_members "
        "WHEN EXISTS (SELECT 1 FROM knowledge_base_profile_index_versions v "
        "WHERE v.profile_index_version_id=OLD.profile_index_version_id "
        "AND v.status IN ('ready', 'failed')) "
        "BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END",
    ),
    (
        "trg_kb_releases_terminal_update",
        "BEFORE UPDATE ON knowledge_base_releases "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal knowledge base releases are immutable'); END",
    ),
    (
        "trg_kb_releases_terminal_delete",
        "BEFORE DELETE ON knowledge_base_releases "
        "WHEN OLD.status IN ('ready', 'failed') "
        "BEGIN SELECT RAISE(ABORT, 'terminal knowledge base releases are immutable'); END",
    ),
    (
        "trg_kb_change_jobs_terminal_update",
        "BEFORE UPDATE ON knowledge_base_change_jobs "
        "WHEN OLD.status IN ('succeeded', 'failed', 'cancelled') "
        "BEGIN SELECT RAISE(ABORT, 'terminal knowledge base change jobs are immutable'); END",
    ),
    (
        "trg_kb_change_jobs_terminal_delete",
        "BEFORE DELETE ON knowledge_base_change_jobs "
        "WHEN OLD.status IN ('succeeded', 'failed', 'cancelled') "
        "BEGIN SELECT RAISE(ABORT, 'terminal knowledge base change jobs are immutable'); END",
    ),
    (
        "trg_kb_activation_events_immutable_update",
        "BEFORE UPDATE ON knowledge_base_activation_events "
        "BEGIN SELECT RAISE(ABORT, 'knowledge base activation events are immutable'); END",
    ),
    (
        "trg_kb_activation_events_immutable_delete",
        "BEFORE DELETE ON knowledge_base_activation_events "
        "BEGIN SELECT RAISE(ABORT, 'knowledge base activation events are immutable'); END",
    ),
)


def _install_immutability_triggers() -> None:
    for trigger_name, body in _TRIGGERS:
        op.execute(f"CREATE TRIGGER IF NOT EXISTS {trigger_name} {body}")


def _drop_immutability_triggers() -> None:
    for trigger_name, _body in reversed(_TRIGGERS):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger_name}")


def _assert_release_schema_empty_for_downgrade() -> None:
    """Never turn a migration downgrade into an unannounced lineage purge."""

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    retained: list[str] = []
    for table_name in _RELEASE_DATA_TABLES:
        if table_name not in tables:
            continue
        if bind.execute(sa.text(f'SELECT 1 FROM "{table_name}" LIMIT 1')).first() is not None:
            retained.append(table_name)

    if "index_versions" in tables and "schema_version" in _column_names("index_versions"):
        release_index = bind.execute(
            sa.text("SELECT 1 FROM index_versions WHERE schema_version=:schema_version LIMIT 1"),
            {"schema_version": "knowledge-base-document-index-version.v1"},
        ).first()
        if release_index is not None:
            retained.append("index_versions(release_v1)")
        if _has_schema_repair(_CREATED_INDEX_REPAIR):
            any_index = bind.execute(sa.text("SELECT 1 FROM index_versions LIMIT 1")).first()
            if any_index is not None:
                retained.append("index_versions(created by 0025)")

    if "knowledge_bases" in tables:
        columns = _column_names("knowledge_bases")
        required = {
            "migration_state",
            "active_release_id",
            "row_version",
            "emergency_disabled",
            "updated_at",
            "created_at",
        }
        if required <= columns:
            changed_pointer = bind.execute(
                sa.text(
                    "SELECT 1 FROM knowledge_bases WHERE "
                    "migration_state != 'legacy' OR active_release_id IS NOT NULL OR "
                    "row_version != 0 OR emergency_disabled != 0 OR "
                    "updated_at != created_at LIMIT 1"
                )
            ).first()
            if changed_pointer is not None:
                retained.append("knowledge_bases(release control state)")

    if retained:
        raise RuntimeError(
            "refusing downgrade: retained knowledge-base release data would be deleted; "
            "export or remove it through the controlled retention workflow first "
            f"({', '.join(retained)})"
        )


def _has_schema_repair(repair_key: str) -> bool:
    bind = op.get_bind()
    if _SCHEMA_REPAIR_TABLE not in set(sa.inspect(bind).get_table_names()):
        return False
    return (
        bind.execute(
            sa.text(f"SELECT 1 FROM {_SCHEMA_REPAIR_TABLE} WHERE repair_key=:repair_key LIMIT 1"),
            {"repair_key": repair_key},
        ).first()
        is not None
    )


def _column_names(table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)}


def _check_names(table_name: str) -> set[str]:
    return {
        constraint["name"]
        for constraint in sa.inspect(op.get_bind()).get_check_constraints(table_name)
        if constraint["name"]
    }


def _foreign_key_names(table_name: str) -> set[str]:
    return {
        constraint["name"]
        for constraint in sa.inspect(op.get_bind()).get_foreign_keys(table_name)
        if constraint["name"]
    }


def _unique_names(table_name: str) -> set[str]:
    return {
        constraint["name"]
        for constraint in sa.inspect(op.get_bind()).get_unique_constraints(table_name)
        if constraint["name"]
    }
