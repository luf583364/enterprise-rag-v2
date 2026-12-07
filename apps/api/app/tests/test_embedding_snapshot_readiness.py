from types import SimpleNamespace

import pytest

from app.application.knowledge_base.embedding_snapshot_readiness import (
    KnowledgeBaseEmbeddingSnapshotReadiness,
)
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
)
from app.domain.model_access.embedding_snapshots import (
    EmbeddingSnapshotActivationTargetV1,
    EmbeddingSnapshotReadinessError,
    ModelAccessEmbeddingSnapshotBindingV1,
)


FINGERPRINT = f"model-access-embedding.v1:{'a' * 64}"
BINDING = ModelAccessEmbeddingSnapshotBindingV1(
    model_access_snapshot_id="snapshot-1",
    network_mode="connected",
    model_entry_id="embedding-model-1",
    model_revision=1,
    embedding_fingerprint=FINGERPRINT,
)
TARGET = EmbeddingSnapshotActivationTargetV1(kb_id="kb-1", document_index_version_id="index-1")


class _Versions:
    fingerprint = FINGERPRINT

    def get_document_index_version(self, kb_id, version_id):
        assert (kb_id, version_id) == ("kb-1", "index-1")
        return SimpleNamespace(status="ready", embedding_fingerprint=self.fingerprint)


class _Artifacts:
    binding = BINDING

    def get_document_index_artifact(self, kb_id, version_id):
        assert (kb_id, version_id) == ("kb-1", "index-1")
        return DocumentIndexArtifactInspectionV1(
            kb_id=kb_id,
            content_version_id="content-1",
            content_manifest_hash="b" * 64,
            artifact_hash="c" * 64,
            chunk_count=1,
            embedded_chunk_count=1,
            embedding_fingerprint=self.binding.embedding_fingerprint,
            model_access_embedding_snapshot=self.binding,
            chunk_ids=("chunk-1",),
            document_ids=("doc-1",),
            smoke_document_ids=("doc-1",),
        )


def test_exact_snapshot_bound_candidate_is_ready() -> None:
    gate = KnowledgeBaseEmbeddingSnapshotReadiness(
        version_store=_Versions(), artifact_reader=_Artifacts()
    )

    gate.require_ready(BINDING, (TARGET,))


def test_mismatched_snapshot_or_empty_targets_fail_closed() -> None:
    artifacts = _Artifacts()
    artifacts.binding = BINDING.model_copy(update={"model_access_snapshot_id": "snapshot-2"})
    gate = KnowledgeBaseEmbeddingSnapshotReadiness(
        version_store=_Versions(), artifact_reader=artifacts
    )

    with pytest.raises(EmbeddingSnapshotReadinessError, match="MODEL_INDEX_INCOMPATIBLE"):
        gate.require_ready(BINDING, (TARGET,))
    with pytest.raises(EmbeddingSnapshotReadinessError, match="MODEL_INDEX_TARGETS_INVALID"):
        gate.require_ready(BINDING, ())


def test_t03_structured_file_query_survives_embedding_snapshot_activation() -> None:
    gate = KnowledgeBaseEmbeddingSnapshotReadiness(
        version_store=_Versions(), artifact_reader=_Artifacts()
    )
    gate.require_ready(BINDING, (TARGET,))

    from app.tests import test_automatic_record_source_binding as routing
    from app.tests import test_fixed_e0_table_delivery as delivery

    _, _, _, resolution = routing._planned(query=delivery.QUERY)
    assert resolution.target == "document"

    runtime, membership = delivery._runtime(delivery._TableRetrieval())
    result = delivery._deliver(runtime, delivery._table_packet())
    view = result.delivery_artifact.answer_view
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert len(table.rows) == 19
    assert len(view.citations) == len(membership.seen) == 19
