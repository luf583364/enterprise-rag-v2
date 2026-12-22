"""SQLite consistent-read adapter for authorized KB Release snapshots."""

from __future__ import annotations

from sqlalchemy import select

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotRecord,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    KnowledgeBaseContentVersion,
)
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.index_registry import (
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
    ProfileIndexMember,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import disabled_document_ids
from app.infrastructure.persistence.tables import (
    IndexVersionRow,
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseProfileIndexMemberRow,
    KnowledgeBaseProfileIndexVersionRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
)

_DOCUMENT_INDEX_SCHEMA = "knowledge-base-document-index-version.v1"


class SqliteAuthorizedKnowledgeBaseSnapshotSource:
    """Read exact grant IDs and all active bindings in one SQLite snapshot."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def read_authorized_release_records(
        self,
        knowledge_base_ids: tuple[str, ...],
    ) -> tuple[AuthorizedKnowledgeBaseSnapshotRecord, ...]:
        if not knowledge_base_ids or knowledge_base_ids != tuple(sorted(set(knowledge_base_ids))):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SCOPE_INVALID")
        try:
            with self._sessions() as session:
                # BEGIN DEFERRED is read-only here. The first SELECT fixes one
                # SQLite read snapshot shared by every subsequent lineage read.
                session.connection().exec_driver_sql("BEGIN")
                kb_rows = session.scalars(
                    select(KnowledgeBaseRow)
                    .where(KnowledgeBaseRow.kb_id.in_(knowledge_base_ids))
                    .order_by(KnowledgeBaseRow.kb_id)
                ).all()
                if tuple(row.kb_id for row in kb_rows) != knowledge_base_ids:
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SCOPE_MISMATCH")
                records = tuple(self._load_record(session, row) for row in kb_rows)
                session.rollback()
                return records
        except KnowledgeBaseSnapshotError:
            raise
        except Exception as exc:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SOURCE_UNAVAILABLE") from exc

    def list_published_release_ids(self) -> tuple[str, ...]:
        """List candidates for the platform-manager read-only catalog only."""

        try:
            with self._sessions() as session:
                rows = session.scalars(
                    select(KnowledgeBaseRow.kb_id)
                    .where(
                        KnowledgeBaseRow.status == "active",
                        KnowledgeBaseRow.migration_state == "release_v1",
                        KnowledgeBaseRow.active_release_id.is_not(None),
                        KnowledgeBaseRow.emergency_disabled.is_(False),
                    )
                    .order_by(KnowledgeBaseRow.kb_id)
                ).all()
                return tuple(rows)
        except Exception as exc:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_SOURCE_UNAVAILABLE") from exc

    def _load_record(
        self,
        session: object,
        kb_row: KnowledgeBaseRow,
    ) -> AuthorizedKnowledgeBaseSnapshotRecord:
        if kb_row.status != "active":
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_KB_UNAVAILABLE")
        if kb_row.migration_state != "release_v1" or not kb_row.active_release_id:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN")
        kb_id = kb_row.kb_id
        release_row = session.get(
            KnowledgeBaseReleaseRow,
            (kb_id, kb_row.active_release_id),
        )
        if release_row is None:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_MISSING")
        release = _release(release_row)
        if release.status != "ready":
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY")
        if release.manifest_hash != release_row.manifest_hash:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")

        content_row = session.get(
            KnowledgeBaseContentVersionRow,
            (kb_id, release.content_version_id),
        )
        document_index_row = session.scalar(
            select(IndexVersionRow).where(
                IndexVersionRow.kb_id == kb_id,
                IndexVersionRow.index_id == release.document_index_version_id,
            )
        )
        table_index_row = session.get(
            KnowledgeBaseTableFactIndexVersionRow,
            (kb_id, release.table_fact_index_version_id),
        )
        profile_row = session.get(
            KnowledgeBaseProfileVersionRow,
            (kb_id, release.profile_version_id),
        )
        profile_index_row = session.get(
            KnowledgeBaseProfileIndexVersionRow,
            release.profile_index_version_id,
        )
        if any(
            row is None
            for row in (
                content_row,
                document_index_row,
                table_index_row,
                profile_row,
                profile_index_row,
            )
        ):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")
        if document_index_row.schema_version != _DOCUMENT_INDEX_SCHEMA:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")

        manifest_rows = session.scalars(
            select(KnowledgeBaseContentManifestItemRow)
            .where(
                KnowledgeBaseContentManifestItemRow.kb_id == kb_id,
                KnowledgeBaseContentManifestItemRow.content_version_id
                == release.content_version_id,
            )
            .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
        ).all()
        member_rows = session.scalars(
            select(KnowledgeBaseProfileIndexMemberRow)
            .where(
                KnowledgeBaseProfileIndexMemberRow.profile_index_version_id
                == release.profile_index_version_id
            )
            .order_by(KnowledgeBaseProfileIndexMemberRow.ordinal)
        ).all()
        content = KnowledgeBaseContentVersion(
            schema_version=content_row.schema_version,
            content_version_id=content_row.content_version_id,
            kb_id=content_row.kb_id,
            version=content_row.version,
            status=content_row.status,
            manifest=tuple(
                ContentVersionManifestItem(
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    revision_number=item.revision_number,
                    content_hash=item.content_hash,
                    display_name=item.display_name,
                    enabled=item.enabled,
                )
                for item in manifest_rows
            ),
            created_at=content_row.created_at,
            retain_until=content_row.retain_until,
            failure_code=content_row.failure_code,
        )
        if content.manifest_hash != content_row.manifest_hash:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")
        tombstones = session.scalars(
            select(KnowledgeBaseDocumentRow.document_id)
            .where(
                KnowledgeBaseDocumentRow.kb_id == kb_id,
                (
                    KnowledgeBaseDocumentRow.tombstoned_at.is_not(None)
                    | KnowledgeBaseDocumentRow.emergency_disabled.is_(True)
                    | KnowledgeBaseDocumentRow.document_id.in_(disabled_document_ids(kb_id))
                ),
                KnowledgeBaseDocumentRow.document_id.in_(
                    select(KnowledgeBaseContentManifestItemRow.document_id).where(
                        KnowledgeBaseContentManifestItemRow.kb_id == kb_id,
                        KnowledgeBaseContentManifestItemRow.content_version_id
                        == release.content_version_id,
                        KnowledgeBaseContentManifestItemRow.enabled.is_(True),
                    )
                ),
            )
            .order_by(KnowledgeBaseDocumentRow.document_id)
        ).all()
        return AuthorizedKnowledgeBaseSnapshotRecord(
            tombstoned_manifest_documents=tuple(tombstones),
            knowledge_base=KnowledgeBase(
                kb_id=kb_id,
                name=kb_row.name,
                owner_actor_id=kb_row.owner_actor_id,
                owner_display_name=kb_row.owner_display_name,
                collection_name=kb_row.collection_name,
                created_at=kb_row.created_at,
                updated_at=kb_row.updated_at,
                active_release_id=kb_row.active_release_id,
                row_version=kb_row.row_version,
                emergency_disabled=kb_row.emergency_disabled,
                migration_state=kb_row.migration_state,
            ),
            release=release,
            content_version=content,
            document_index_version=KnowledgeBaseDocumentIndexVersion(
                schema_version=document_index_row.schema_version,
                document_index_version_id=document_index_row.index_id,
                kb_id=document_index_row.kb_id,
                content_version_id=document_index_row.content_version_id,
                version=document_index_row.version,
                status=document_index_row.status,
                content_manifest_hash=document_index_row.content_manifest_hash,
                artifact_hash=document_index_row.artifact_hash,
                embedding_fingerprint=document_index_row.embedding_fingerprint,
                chunk_count=document_index_row.chunk_count,
                created_at=document_index_row.created_at,
                ready_at=document_index_row.ready_at,
                retain_until=document_index_row.retain_until,
                failure_code=document_index_row.failure_code,
            ),
            table_fact_index_version=KnowledgeBaseTableFactIndexVersion(
                schema_version=table_index_row.schema_version,
                table_fact_index_version_id=table_index_row.table_fact_index_version_id,
                kb_id=table_index_row.kb_id,
                content_version_id=table_index_row.content_version_id,
                version=table_index_row.version,
                status=table_index_row.status,
                content_manifest_hash=table_index_row.content_manifest_hash,
                artifact_hash=table_index_row.artifact_hash,
                fact_count=table_index_row.fact_count,
                created_at=table_index_row.created_at,
                ready_at=table_index_row.ready_at,
                retain_until=table_index_row.retain_until,
                failure_code=table_index_row.failure_code,
            ),
            profile_version=KnowledgeBaseProfileVersion(
                schema_version=profile_row.schema_version,
                profile_version_id=profile_row.profile_version_id,
                kb_id=profile_row.kb_id,
                version=profile_row.version,
                name=profile_row.name,
                description=profile_row.description,
                routing_terms=tuple(profile_row.routing_terms_json),
                business_domains=tuple(profile_row.business_domains_json),
                entity_types=tuple(profile_row.entity_types_json),
                approved_by=profile_row.approved_by,
                approved_at=profile_row.approved_at,
                retain_until=profile_row.retain_until,
            ),
            profile_index_version=KnowledgeBaseProfileIndexVersion(
                schema_version=profile_index_row.schema_version,
                profile_index_version_id=profile_index_row.profile_index_version_id,
                version=profile_index_row.version,
                status=profile_index_row.status,
                members=tuple(
                    ProfileIndexMember(
                        kb_id=member.kb_id,
                        profile_version_id=member.profile_version_id,
                    )
                    for member in member_rows
                ),
                artifact_hash=profile_index_row.artifact_hash,
                embedding_fingerprint=profile_index_row.embedding_fingerprint,
                created_at=profile_index_row.created_at,
                ready_at=profile_index_row.ready_at,
                retain_until=profile_index_row.retain_until,
                failure_code=profile_index_row.failure_code,
            ),
        )


def _release(row: KnowledgeBaseReleaseRow) -> KnowledgeBaseRelease:
    return KnowledgeBaseRelease(
        schema_version=row.schema_version,
        release_id=row.release_id,
        kb_id=row.kb_id,
        release_number=row.release_number,
        status=row.status,
        content_version_id=row.content_version_id,
        document_index_version_id=row.document_index_version_id,
        table_fact_index_version_id=row.table_fact_index_version_id,
        profile_version_id=row.profile_version_id,
        profile_index_version_id=row.profile_index_version_id,
        created_at=row.created_at,
        ready_at=row.ready_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )
