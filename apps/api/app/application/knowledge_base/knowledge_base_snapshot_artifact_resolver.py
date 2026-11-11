"""Resolve pinned KB snapshot refs through Batch3 immutable descriptors."""

from __future__ import annotations

from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotDocumentLineageInspection,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.ingestion.index_rebuild_service import (
    KnowledgeBaseCandidateIndexArtifactReader,
)
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.ports import KnowledgeBaseVersionReader
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.planner import RetrievalIndexBinding


class DescriptorKnowledgeBaseSnapshotArtifactResolver:
    """Reopen exact document/table descriptors; never resolve an active index."""

    def __init__(
        self,
        reader: KnowledgeBaseCandidateIndexArtifactReader,
        version_reader: KnowledgeBaseVersionReader,
    ) -> None:
        self._reader = reader
        self._version_reader = version_reader

    def resolve_knowledge_base_snapshot(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts:
        lineage_inspection = self.inspect_snapshot_document_lineage(snapshot_ref)
        try:
            document_version = self._version_reader.get_document_index_version(
                snapshot_ref.kb_id,
                snapshot_ref.document_index_version_id,
            )
            table_version = self._version_reader.get_table_fact_index_version(
                snapshot_ref.kb_id,
                snapshot_ref.table_fact_index_version_id,
            )
            document_inspection, backend_ref = self._reader.resolve_document_index_artifact(
                snapshot_ref.kb_id,
                snapshot_ref.document_index_version_id,
            )
            table_inspection, table_facts = self._reader.resolve_table_fact_index_artifact(
                snapshot_ref.kb_id,
                snapshot_ref.table_fact_index_version_id,
            )
        except Exception as exc:
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_UNAVAILABLE"
            ) from exc
        if document_version is None or table_version is None:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_VERSION_MISSING")
        enabled_manifest = lineage_inspection.content_version_manifest
        expected_document_ids = tuple(item.document_id for item in enabled_manifest)
        if (
            document_version.status != "ready"
            or table_version.status != "ready"
            or document_version.kb_id != snapshot_ref.kb_id
            or table_version.kb_id != snapshot_ref.kb_id
            or document_version.document_index_version_id != snapshot_ref.document_index_version_id
            or table_version.table_fact_index_version_id != snapshot_ref.table_fact_index_version_id
            or document_version.content_version_id != snapshot_ref.content_version_id
            or table_version.content_version_id != snapshot_ref.content_version_id
            or document_version.content_manifest_hash != table_version.content_manifest_hash
            or lineage_inspection.content_manifest_hash != document_version.content_manifest_hash
            or document_version.artifact_hash != document_inspection.artifact_hash
            or table_version.artifact_hash != table_inspection.artifact_hash
            or document_version.chunk_count != document_inspection.chunk_count
            or table_version.fact_count != table_inspection.fact_count
            or document_inspection.kb_id != snapshot_ref.kb_id
            or table_inspection.kb_id != snapshot_ref.kb_id
            or document_inspection.content_version_id != snapshot_ref.content_version_id
            or table_inspection.content_version_id != snapshot_ref.content_version_id
            or document_inspection.content_manifest_hash != document_version.content_manifest_hash
            or table_inspection.content_manifest_hash != table_version.content_manifest_hash
            or document_inspection.document_ids != expected_document_ids
            or not set(table_inspection.document_ids).issubset(expected_document_ids)
        ):
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_BINDING_MISMATCH")
        return ResolvedKnowledgeBaseRetrievalArtifacts(
            snapshot_ref=snapshot_ref,
            document_index_binding=RetrievalIndexBinding(
                collection=backend_ref,
                index_version=snapshot_ref.document_index_version_id,
            ),
            document_chunk_ids=document_inspection.chunk_ids,
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            table_facts=table_facts,
            content_version_manifest=enabled_manifest,
        )

    def inspect_snapshot_document_lineage(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> KnowledgeBaseSnapshotDocumentLineageInspection:
        """Read only the exact immutable ContentVersion; do not open index artifacts."""

        try:
            content_version = self._version_reader.get_content_version(
                snapshot_ref.kb_id,
                snapshot_ref.content_version_id,
            )
        except Exception as exc:
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_SNAPSHOT_CONTENT_VERSION_UNAVAILABLE"
            ) from exc
        if (
            content_version is None
            or content_version.status != "ready"
            or content_version.kb_id != snapshot_ref.kb_id
            or content_version.content_version_id != snapshot_ref.content_version_id
        ):
            raise KnowledgeBaseSnapshotError(
                "KNOWLEDGE_BASE_SNAPSHOT_CONTENT_VERSION_BINDING_MISMATCH"
            )
        return KnowledgeBaseSnapshotDocumentLineageInspection(
            snapshot_ref=snapshot_ref,
            content_manifest_hash=content_version.manifest_hash,
            content_version_manifest=tuple(
                item for item in content_version.manifest if item.enabled
            ),
        )
