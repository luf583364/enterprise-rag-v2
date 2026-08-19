from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.application.answer_service import AnswerService, AuthorizedResourceRetrievalError
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.embedding.providers import (
    SentenceTransformerConfig,
    SentenceTransformerEmbeddingProvider,
)
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker


def test_three_pinned_kbs_retrieve_concurrently_and_fuse_in_route_order() -> None:
    retrieval = _ConcurrentPinnedRetrieval(("kb-c", "kb-a", "kb-b"))
    snapshot = _snapshot(("kb-c", "kb-a", "kb-b"))

    result = AnswerService(retrieval).answer(
        "policy",
        "unused",
        resource_ids=("kb-c", "kb-a", "kb-b"),
        knowledge_base_snapshot=snapshot,
    )

    assert retrieval.max_active == 3
    assert retrieval.snapshot_refs == {
        kb_id: _snapshot_ref(kb_id) for kb_id in ("kb-c", "kb-a", "kb-b")
    }
    assert [item.kb_id for item in result.evidence.items] == ["kb-c", "kb-a", "kb-b"]
    assert all(item.score == pytest.approx(1 / 61) for item in result.evidence.items)


def test_pinned_failure_rejects_the_whole_answer_before_generation() -> None:
    retrieval = _OneFailureRetrieval()
    generator = _ForbiddenGenerator()

    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        AnswerService(retrieval, generator=generator).answer(
            "policy",
            "unused",
            resource_ids=("kb-a", "kb-b"),
            knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
        )

    assert captured.value.failed_resource_ids == ("kb-b",)
    assert captured.value.failure_types == ("TimeoutError",)
    assert generator.calls == 0
    assert "provider-secret" not in str(captured.value)


def test_pinned_request_rejects_more_than_three_kbs_before_retrieval() -> None:
    retrieval = _RecordingRetrieval()
    kb_ids = ("kb-a", "kb-b", "kb-c", "kb-d")

    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        AnswerService(retrieval).answer(
            "policy",
            "unused",
            resource_ids=kb_ids,
            knowledge_base_snapshot=_snapshot(kb_ids),
        )

    assert retrieval.calls == 0
    assert captured.value.failure_types == ("ResourceLimitViolation",) * 4


def test_legacy_non_snapshot_request_keeps_more_than_three_resource_compatibility() -> None:
    class LegacyRetrieval:
        def __init__(self) -> None:
            self._lock = threading.Lock()
            self.calls = 0

        def retrieve(self, query: str, kb_id: str, **_kwargs: Any) -> EvidencePack:
            with self._lock:
                self.calls += 1
            return EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text=f"legacy-{kb_id}",
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id=f"doc-{kb_id}",
                    )
                ],
            )

    retrieval = LegacyRetrieval()
    kb_ids = ("kb-a", "kb-b", "kb-c", "kb-d")

    result = AnswerService(retrieval).answer(
        "policy",
        "unused",
        resource_ids=kb_ids,
    )

    assert retrieval.calls == 4
    assert result.evidence.searched_resource_ids == list(kb_ids)


def test_pinned_result_lineage_must_match_its_exact_snapshot_ref() -> None:
    class MisboundRetrieval:
        def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
            ref = kwargs["snapshot_ref"].model_copy(update={"release_id": "release-other"})
            return _pack(query, kb_id, ref)

    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        AnswerService(MisboundRetrieval()).answer(
            "policy",
            "unused",
            resource_ids=("kb-a",),
            knowledge_base_snapshot=_snapshot(("kb-a",)),
        )

    assert captured.value.failed_resource_ids == ("kb-a",)
    assert captured.value.failure_types == ("SnapshotEvidenceMismatch",)


def test_shared_local_reranker_serializes_one_model_instance() -> None:
    tracker = _ConcurrencyTracker()

    def scorer(pairs: list[tuple[str, str]]) -> list[float]:
        with tracker.active_call():
            time.sleep(0.02)
            return [0.5 for _ in pairs]

    reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused-test-model"),
        scorer=scorer,
    )
    item = EvidenceItem(
        text="evidence",
        source_type="chunk",
        kb_id="kb-a",
        file_id="doc-a",
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = tuple(executor.submit(reranker.rerank, "query", [item]) for _ in range(2))
        for future in futures:
            future.result()

    assert tracker.max_active == 1


def test_shared_local_embedding_serializes_load_and_encode() -> None:
    tracker = _ConcurrencyTracker()

    class FakeModel:
        def encode(self, texts: list[str], **_kwargs: Any) -> list[list[float]]:
            with tracker.active_call():
                time.sleep(0.02)
                return [[1.0] for _ in texts]

    provider = SentenceTransformerEmbeddingProvider(
        SentenceTransformerConfig(model_name="unused-test-model")
    )
    provider._model = FakeModel()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = tuple(executor.submit(provider.embed_query, "query") for _ in range(2))
        assert [future.result() for future in futures] == [[1.0], [1.0]]

    assert tracker.max_active == 1


class _ConcurrentPinnedRetrieval:
    def __init__(self, kb_ids: tuple[str, ...]) -> None:
        self._barrier = threading.Barrier(len(kb_ids))
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0
        self.snapshot_refs: dict[str, KnowledgeBaseSnapshotRef] = {}

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        ref = kwargs["snapshot_ref"]
        with self._lock:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
            self.snapshot_refs[kb_id] = ref
        try:
            self._barrier.wait(timeout=2)
            time.sleep({"kb-c": 0.03, "kb-a": 0.02, "kb-b": 0.0}[kb_id])
            return _pack(query, kb_id, ref)
        finally:
            with self._lock:
                self._active -= 1


class _OneFailureRetrieval:
    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        if kb_id == "kb-b":
            raise TimeoutError("provider-secret")
        return _pack(query, kb_id, kwargs["snapshot_ref"])


class _RecordingRetrieval:
    def __init__(self) -> None:
        self.calls = 0

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        self.calls += 1
        return _pack(query, kb_id, kwargs["snapshot_ref"])


class _ForbiddenGenerator:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, *_args: Any, **_kwargs: Any) -> str:
        self.calls += 1
        return "forbidden"

    def stream_generate(self, *_args: Any, **_kwargs: Any):
        self.calls += 1
        yield "forbidden"


class _ConcurrencyTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0

    def active_call(self):
        tracker = self

        class _ActiveCall:
            def __enter__(self) -> None:
                with tracker._lock:
                    tracker._active += 1
                    tracker.max_active = max(tracker.max_active, tracker._active)

            def __exit__(self, *_args: Any) -> None:
                with tracker._lock:
                    tracker._active -= 1

        return _ActiveCall()


def _snapshot(kb_ids: tuple[str, ...]) -> AuthorizedKnowledgeBaseCatalogSnapshot:
    now = datetime(2026, 8, 18, tzinfo=UTC)
    return AuthorizedKnowledgeBaseCatalogSnapshot(
        snapshot_id="snapshot-batch5",
        request_id="request-batch5",
        trace_id="request-batch5",
        scope_grant_id="grant-batch5",
        scope_grant_hash="b" * 64,
        knowledge_bases=tuple(_snapshot_ref(kb_id) for kb_id in sorted(kb_ids)),
        captured_at=now,
        expires_at=now + timedelta(minutes=5),
    )


def _snapshot_ref(kb_id: str) -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id=kb_id,
        release_id=f"release-{kb_id}",
        release_number=1,
        content_version_id=f"content-{kb_id}",
        document_index_version_id=f"index-{kb_id}",
        table_fact_index_version_id=f"table-index-{kb_id}",
        profile_version_id=f"profile-{kb_id}",
        profile_index_version_id="profile-index-shared",
        release_manifest_hash="c" * 64,
        captured_row_version=1,
    )


def _pack(query: str, kb_id: str, ref: KnowledgeBaseSnapshotRef) -> EvidencePack:
    document_id = f"doc-{kb_id}"
    lineage = KnowledgeBaseEvidenceLineageV1(
        source_kind="chunk",
        kb_id=kb_id,
        kb_release_id=ref.release_id,
        content_version_id=ref.content_version_id,
        document_index_version_id=ref.document_index_version_id,
        document_id=document_id,
        document_revision_id=f"revision-{kb_id}",
        chunk_id=f"chunk-{kb_id}",
        content_hash="d" * 64,
    )
    return EvidencePack(
        query=query,
        index_version=ref.document_index_version_id,
        items=[
            EvidenceItem(
                text=f"evidence-{kb_id}",
                score=999.0,
                retrieval_score=999.0,
                source_type="chunk",
                kb_id=kb_id,
                file_id=document_id,
                index_version=ref.document_index_version_id,
                knowledge_base_lineage=lineage,
            )
        ],
    )
