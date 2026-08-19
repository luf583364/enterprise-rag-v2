"""add private durable server Citation catalogs

Revision ID: 20260816_0026
Revises: 20260815_0025
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260816_0026"
down_revision: str | None = "20260815_0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "private_server_citation_catalogs"
_UPDATE_TRIGGER = "trg_private_server_citation_catalogs_immutable_update"
_DELETE_TRIGGER = "trg_private_server_citation_catalogs_immutable_delete"
_RELEASE_DOMAIN_TABLES = (
    "knowledge_base_documents",
    "knowledge_base_document_revisions",
    "knowledge_base_content_versions",
    "knowledge_base_profile_versions",
    "knowledge_base_profile_index_versions",
    "knowledge_base_document_index_versions",
    "knowledge_base_table_fact_index_versions",
    "knowledge_base_releases",
    "knowledge_base_change_jobs",
    "knowledge_base_activation_events",
)


def upgrade() -> None:
    if _TABLE not in set(sa.inspect(op.get_bind()).get_table_names()):
        op.create_table(
            _TABLE,
            sa.Column("catalog_id", sa.String(length=64), nullable=False),
            sa.Column("schema_version", sa.String(length=64), nullable=False),
            sa.Column("evidence_bundle_id", sa.String(length=256), nullable=False),
            sa.Column("evidence_bundle_revision", sa.Integer(), nullable=False),
            sa.Column("evidence_bundle_hash", sa.String(length=64), nullable=False),
            sa.Column("catalog_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("retain_until", sa.String(length=64), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.CheckConstraint(
                "evidence_bundle_revision >= 1",
                name="ck_private_server_citation_catalog_bundle_revision",
            ),
            sa.CheckConstraint(
                "length(evidence_bundle_hash) = 64 AND length(catalog_hash) = 64",
                name="ck_private_server_citation_catalog_hashes",
            ),
            sa.PrimaryKeyConstraint("catalog_id"),
            sa.UniqueConstraint(
                "evidence_bundle_id",
                "evidence_bundle_revision",
                "evidence_bundle_hash",
                name="uq_private_server_citation_catalog_bundle",
            ),
            sa.UniqueConstraint(
                "catalog_hash",
                name="uq_private_server_citation_catalog_hash",
            ),
        )
        op.create_index(
            f"ix_{_TABLE}_evidence_bundle_id",
            _TABLE,
            ["evidence_bundle_id"],
        )
        op.create_index(f"ix_{_TABLE}_created_at", _TABLE, ["created_at"])
        op.create_index(f"ix_{_TABLE}_retain_until", _TABLE, ["retain_until"])
    _install_immutability_triggers()


def downgrade() -> None:
    if _TABLE not in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    retained = int(op.get_bind().execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one())
    if retained:
        raise RuntimeError(
            "refusing downgrade: private Citation catalog reproduction data is retained"
        )
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table_name in _RELEASE_DOMAIN_TABLES:
        if table_name not in existing_tables:
            continue
        row_count = int(
            op.get_bind().execute(sa.text(f'SELECT count(*) FROM "{table_name}"')).scalar_one()
        )
        if row_count:
            raise RuntimeError("refusing downgrade: knowledge-base Release lineage is retained")
    _drop_immutability_triggers()
    op.drop_table(_TABLE)


def _install_immutability_triggers() -> None:
    _drop_immutability_triggers()
    op.execute(
        f"""
        CREATE TRIGGER {_UPDATE_TRIGGER}
        BEFORE UPDATE ON {_TABLE}
        BEGIN SELECT RAISE(ABORT, 'private server Citation catalogs are immutable'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_DELETE_TRIGGER}
        BEFORE DELETE ON {_TABLE}
        BEGIN SELECT RAISE(ABORT, 'private server Citation catalogs are immutable'); END
        """
    )


def _drop_immutability_triggers() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_UPDATE_TRIGGER}")
    op.execute(f"DROP TRIGGER IF EXISTS {_DELETE_TRIGGER}")
