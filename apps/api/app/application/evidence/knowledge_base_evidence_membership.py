"""Server-only immutable membership checks for pinned knowledge-base Evidence."""

from __future__ import annotations

from collections import defaultdict
from typing import Protocol, runtime_checkable

from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotArtifactResolver,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.ports import KnowledgeBaseVersionReader
from app.domain.knowledge_base.releases import KnowledgeBaseRelease
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef

_MAX_MEMBERSHIP_ITEMS = 2_048


class KnowledgeBaseEvidenceMembershipDenied(ValueError):
    """Typed, path-safe failure at the Execution-to-Evidence boundary."""

    _SAFE_CODES = frozenset(
        {
            "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID",
            "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
        self.code = code
        super().__init__(code)


@runtime_checkable
class KnowledgeBaseEvidenceMembershipVerifier(Protocol):
    """Verify Evidence against immutable version IDs without an active pointer."""

    def require_membership(
        self,
        lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...],
    ) -> None: ...


class ExactKnowledgeBaseEvidenceMembershipVerifier:
    """Re-open exact Release artifacts and reject the whole batch on any drift."""

    def __init__(
        self,
        *,
        version_reader: KnowledgeBaseVersionReader,
        artifact_resolver: KnowledgeBaseSnapshotArtifactResolver,
    ) -> None:
        self._versions = version_reader
        self._artifacts = artifact_resolver

    def require_membership(
        self,
        lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...],
    ) -> None:
        if (
            not isinstance(lineages, tuple)
            or not lineages
            or len(lineages) > _MAX_MEMBERSHIP_ITEMS
            or any(type(item) is not KnowledgeBaseEvidenceLineageV1 for item in lineages)
        ):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        grouped: dict[
            tuple[str, str],
            list[KnowledgeBaseEvidenceLineageV1],
        ] = defaultdict(list)
        for lineage in lineages:
            grouped[(lineage.kb_id, lineage.kb_release_id)].append(lineage)

        for key in sorted(grouped):
            self._require_release_membership(key, tuple(grouped[key]))

    def _require_release_membership(
        self,
        key: tuple[str, str],
        lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...],
    ) -> None:
        kb_id, release_id = key
        try:
            release = self._versions.get_release(kb_id, release_id)
        except Exception:
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
            ) from None
        if type(release) is not KnowledgeBaseRelease or release.status != "ready":
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        if release.kb_id != kb_id or release.release_id != release_id:
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        if any(not _lineage_matches_release(item, release) for item in lineages):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )

        snapshot_ref = KnowledgeBaseSnapshotRef(
            kb_id=release.kb_id,
            release_id=release.release_id,
            release_number=release.release_number,
            content_version_id=release.content_version_id,
            document_index_version_id=release.document_index_version_id,
            table_fact_index_version_id=release.table_fact_index_version_id,
            profile_version_id=release.profile_version_id,
            profile_index_version_id=release.profile_index_version_id,
            release_manifest_hash=release.manifest_hash,
            # Membership is version-bound, not mutable KB-row-bound. The
            # resolver never consults or compares this active-row projection.
            captured_row_version=0,
        )
        try:
            artifacts = self._artifacts.resolve_knowledge_base_snapshot(snapshot_ref)
        except Exception:
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
            ) from None
        if (
            type(artifacts) is not ResolvedKnowledgeBaseRetrievalArtifacts
            or artifacts.snapshot_ref != snapshot_ref
        ):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        _require_exact_artifact_membership(lineages, artifacts)


def _lineage_matches_release(
    lineage: KnowledgeBaseEvidenceLineageV1,
    release: KnowledgeBaseRelease,
) -> bool:
    return bool(
        lineage.kb_id == release.kb_id
        and lineage.kb_release_id == release.release_id
        and lineage.content_version_id == release.content_version_id
        and lineage.document_index_version_id == release.document_index_version_id
        and (
            lineage.source_kind != "table_fact"
            or lineage.table_fact_index_version_id == release.table_fact_index_version_id
        )
    )


def _require_exact_artifact_membership(
    lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...],
    artifacts: ResolvedKnowledgeBaseRetrievalArtifacts,
) -> None:
    manifest = {item.document_id: item for item in artifacts.content_version_manifest}
    chunk_ids = set(artifacts.document_chunk_ids)
    facts = {item.fact_id: item for item in artifacts.table_facts}
    for lineage in lineages:
        item = manifest.get(lineage.document_id)
        if (
            item is None
            or not item.enabled
            or item.revision_id != lineage.document_revision_id
            or item.content_hash != lineage.content_hash
        ):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
        if lineage.source_kind == "chunk":
            if lineage.chunk_id not in chunk_ids:
                raise KnowledgeBaseEvidenceMembershipDenied(
                    "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
                )
            continue
        fact = facts.get(lineage.table_fact_id or "")
        if (
            artifacts.table_fact_index_version_id != lineage.table_fact_index_version_id
            or fact is None
            or fact.kb_id != lineage.kb_id
            or fact.file_id != lineage.document_id
        ):
            raise KnowledgeBaseEvidenceMembershipDenied(
                "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
            )
