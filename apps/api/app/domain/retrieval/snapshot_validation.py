"""Single snapshot/returned-evidence identity check for all retrieval callers."""

from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.retrieval.evidence import EvidencePack


class SnapshotEvidenceMismatch(RuntimeError):
    pass


def require_pack_matches_snapshot(
    pack: EvidencePack, snapshot_ref: KnowledgeBaseSnapshotRef
) -> None:
    if pack.index_version != snapshot_ref.document_index_version_id:
        raise SnapshotEvidenceMismatch
    for item in pack.items:
        lineage = item.knowledge_base_lineage
        if (
            lineage is None
            or item.kb_id != snapshot_ref.kb_id
            or item.index_version != snapshot_ref.document_index_version_id
        ):
            raise SnapshotEvidenceMismatch
        require_lineage_matches_snapshot(lineage, snapshot_ref)


def require_lineage_matches_snapshot(
    lineage: KnowledgeBaseEvidenceLineageV1,
    snapshot_ref: KnowledgeBaseSnapshotRef,
) -> None:
    """The same immutable identity predicate for retrieval and typed ingress."""
    if (
        lineage.kb_id != snapshot_ref.kb_id
        or lineage.kb_release_id != snapshot_ref.release_id
        or lineage.content_version_id != snapshot_ref.content_version_id
        or lineage.document_index_version_id != snapshot_ref.document_index_version_id
        or (
            lineage.source_kind == "table_fact"
            and lineage.table_fact_index_version_id != snapshot_ref.table_fact_index_version_id
        )
    ):
        raise SnapshotEvidenceMismatch
