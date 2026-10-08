"""Fail-closed readiness gate for activating a frozen embedding snapshot."""

from __future__ import annotations

from typing import Any

from app.domain.model_access.embedding_snapshots import (
    EmbeddingSnapshotActivationTargetV1,
    EmbeddingSnapshotReadinessError,
    ModelAccessEmbeddingSnapshotBindingV1,
)


class KnowledgeBaseEmbeddingSnapshotReadiness:
    def __init__(self, *, version_store: Any, artifact_reader: Any) -> None:
        self._versions = version_store
        self._artifacts = artifact_reader

    def require_ready(
        self,
        binding: ModelAccessEmbeddingSnapshotBindingV1,
        targets: tuple[EmbeddingSnapshotActivationTargetV1, ...],
    ) -> None:
        identities = tuple((target.kb_id, target.document_index_version_id) for target in targets)
        if not identities or identities != tuple(sorted(set(identities))):
            raise EmbeddingSnapshotReadinessError("MODEL_INDEX_TARGETS_INVALID")
        for target in targets:
            try:
                version = self._versions.get_document_index_version(
                    target.kb_id, target.document_index_version_id
                )
                artifact = self._artifacts.get_document_index_artifact(
                    target.kb_id, target.document_index_version_id
                )
            except Exception as exc:
                raise EmbeddingSnapshotReadinessError("MODEL_INDEX_NOT_READY") from exc
            if (
                version is None
                or version.status != "ready"
                or version.embedding_fingerprint != binding.embedding_fingerprint
                or artifact.embedding_fingerprint != binding.embedding_fingerprint
                or artifact.model_access_embedding_snapshot != binding
            ):
                raise EmbeddingSnapshotReadinessError("MODEL_INDEX_INCOMPATIBLE")
