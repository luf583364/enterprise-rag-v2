from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.application.orchestration import answer_service as answer_service_module
from app.application.orchestration.answer_service import (
    AnswerService,
    AuthorizedResourceRetrievalError,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.knowledge_base.errors import (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
)
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.retrieval.errors import RetrievalOperationalError
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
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


def test_pinned_operational_timeout_returns_partial_answer_with_generic_limitation() -> None:
    retrieval = _OneFailureRetrieval()
    generator = _CountingGenerator("可用资料中的结论")

    result = AnswerService(retrieval, generator=generator).answer(
        "policy",
        "unused",
        resource_ids=("kb-a", "kb-b"),
        knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
    )

    assert result.refused is False
    assert result.evidence.partial_result is True
    assert result.evidence.unavailable_source_count == 1
    assert result.evidence.failed_resource_ids == ["kb-b"]
    assert "部分知识源暂时不可用，回答基于当前可用资料。" in result.answer
    assert "kb-b" not in result.answer
    assert "provider-secret" not in result.answer
    assert generator.calls == 1


def test_pinned_partial_stream_appends_one_generic_limitation() -> None:
    generator = _CountingGenerator("流式可用资料结论")

    stream = AnswerService(_OneFailureRetrieval(), generator=generator).stream_answer(
        "policy",
        "unused",
        resource_ids=("kb-a", "kb-b"),
        knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
    )
    text = "".join(stream.chunks)

    assert stream.refused is False
    assert stream.evidence.partial_result is True
    assert text.count("部分知识源暂时不可用，回答基于当前可用资料。") == 1
    assert "kb-b" not in text
    assert "provider-secret" not in text
    assert generator.calls == 1


def test_typed_backend_failure_keeps_other_target_evidence() -> None:
    generator = _CountingGenerator("可用目标回答")
    result = AnswerService(
        _SelectiveOutcomeRetrieval(
            operational_failures={
                "kb-b": RetrievalOperationalError("RETRIEVAL_BACKEND_UNAVAILABLE")
            }
        ),
        generator=generator,
    ).answer(
        "policy",
        "unused",
        resource_ids=("kb-a", "kb-b"),
        knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
    )

    assert result.evidence.hit_resource_ids == ["kb-a"]
    assert result.evidence.failed_resource_ids == ["kb-b"]
    assert result.evidence.unavailable_source_count == 1
    assert generator.calls == 1


@pytest.mark.parametrize("target_count", [8, 10])
def test_pinned_request_executes_every_target_with_at_most_three_workers(
    target_count: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kb_ids = tuple(f"kb-{index:02d}" for index in range(target_count))
    retrieval = _QueuedPinnedRetrieval()
    generator = _CountingGenerator("统一回答")
    fusion_calls = 0
    original_fusion = answer_service_module.reciprocal_rank_fusion

    def record_fusion(rankings: Any, **kwargs: Any):
        nonlocal fusion_calls
        fusion_calls += 1
        return original_fusion(rankings, **kwargs)

    monkeypatch.setattr(answer_service_module, "reciprocal_rank_fusion", record_fusion)

    result = AnswerService(retrieval, generator=generator).answer(
        "policy",
        "unused",
        resource_ids=kb_ids,
        knowledge_base_snapshot=_snapshot(kb_ids),
    )

    assert len(retrieval.calls) == target_count
    assert set(retrieval.calls) == set(kb_ids)
    assert retrieval.max_active <= 3
    assert set(retrieval.snapshot_refs) == set(kb_ids)
    assert [item.kb_id for item in result.evidence.items] == list(kb_ids)
    assert generator.calls == 1
    assert fusion_calls == 1


def test_one_pinned_target_executes_once_with_its_exact_snapshot() -> None:
    retrieval = _RecordingRetrieval()
    generator = _CountingGenerator("单库回答")

    result = AnswerService(retrieval, generator=generator).answer(
        "policy",
        "unused",
        resource_ids=("kb-a",),
        knowledge_base_snapshot=_snapshot(("kb-a",)),
    )

    assert retrieval.calls == 1
    assert retrieval.snapshot_refs["kb-a"].release_id == "release-kb-a"
    assert result.evidence.hit_resource_ids == ["kb-a"]
    assert generator.calls == 1


def test_pinned_request_rejects_more_than_ten_targets_before_retrieval() -> None:
    retrieval = _RecordingRetrieval()
    kb_ids = tuple(f"kb-{index:02d}" for index in range(11))

    with pytest.raises(AuthorizedResourceRetrievalError) as captured:
        AnswerService(retrieval).answer(
            "policy",
            "unused",
            resource_ids=kb_ids,
            knowledge_base_snapshot=_snapshot(kb_ids),
        )

    assert retrieval.calls == 0
    assert captured.value.failure_types == ("ResourceLimitViolation",) * 11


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


def test_different_targets_keep_their_own_release_and_profile_index_refs() -> None:
    retrieval = _RecordingRetrieval()
    kb_ids = ("kb-a", "kb-b")

    AnswerService(retrieval).answer(
        "policy",
        "unused",
        resource_ids=kb_ids,
        knowledge_base_snapshot=_snapshot(kb_ids),
    )

    assert retrieval.snapshot_refs["kb-a"].release_id == "release-kb-a"
    assert retrieval.snapshot_refs["kb-b"].release_id == "release-kb-b"
    assert (
        retrieval.snapshot_refs["kb-a"].profile_index_version_id
        != retrieval.snapshot_refs["kb-b"].profile_index_version_id
    )


def test_no_hit_is_not_an_operational_failure_when_another_target_hits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retrieval = _SelectiveOutcomeRetrieval(no_hit_ids={"kb-a"})
    generator = _CountingGenerator("命中回答")
    fusion_inputs: list[tuple[str, ...]] = []
    original_fusion = answer_service_module.reciprocal_rank_fusion

    def record_fusion(rankings: Any, **kwargs: Any):
        fusion_inputs.append(tuple(kb_id for kb_id, _items in rankings))
        return original_fusion(rankings, **kwargs)

    monkeypatch.setattr(answer_service_module, "reciprocal_rank_fusion", record_fusion)

    result = AnswerService(retrieval, generator=generator).answer(
        "policy",
        "unused",
        resource_ids=("kb-a", "kb-b"),
        knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
    )

    assert result.refused is False
    assert result.evidence.hit_resource_ids == ["kb-b"]
    assert result.evidence.failed_resource_ids == []
    assert result.evidence.partial_result is False
    assert result.evidence.unavailable_source_count == 0
    assert generator.calls == 1
    assert fusion_inputs == [("kb-b",)]


def test_all_no_hit_targets_refuse_without_calling_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kb_ids = ("kb-a", "kb-b")
    generator = _ForbiddenGenerator()
    fusion_calls = 0

    def forbidden_fusion(*_args: Any, **_kwargs: Any):
        nonlocal fusion_calls
        fusion_calls += 1
        raise AssertionError("NO_HIT targets must not enter RRF")

    monkeypatch.setattr(answer_service_module, "reciprocal_rank_fusion", forbidden_fusion)

    result = AnswerService(
        _SelectiveOutcomeRetrieval(no_hit_ids=set(kb_ids)),
        generator=generator,
    ).answer(
        "policy",
        "unused",
        resource_ids=kb_ids,
        knowledge_base_snapshot=_snapshot(kb_ids),
    )

    assert result.refused is True
    assert result.evidence.partial_result is False
    assert result.evidence.hit_resource_ids == []
    assert generator.calls == 0
    assert fusion_calls == 0


def test_partial_failure_with_remaining_no_hit_refuses_without_generation() -> None:
    generator = _ForbiddenGenerator()
    result = AnswerService(
        _SelectiveOutcomeRetrieval(
            no_hit_ids={"kb-a"},
            operational_failures={
                "kb-b": RetrievalOperationalError("RETRIEVAL_BACKEND_UNAVAILABLE")
            },
        ),
        generator=generator,
    ).answer(
        "policy",
        "unused",
        resource_ids=("kb-a", "kb-b"),
        knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
    )

    assert result.refused is True
    assert result.evidence.partial_result is True
    assert result.evidence.unavailable_source_count == 1
    assert "部分知识源暂时不可用" in result.answer
    assert generator.calls == 0


def test_all_operational_failures_refuse_without_generation() -> None:
    generator = _ForbiddenGenerator()
    kb_ids = ("kb-a", "kb-b")

    with pytest.raises(AuthorizedResourceRetrievalError):
        AnswerService(
            _SelectiveOutcomeRetrieval(
                operational_failures={
                    kb_id: RetrievalOperationalError("RETRIEVAL_READ_FAILURE") for kb_id in kb_ids
                },
            ),
            generator=generator,
        ).answer(
            "policy",
            "unused",
            resource_ids=kb_ids,
            knowledge_base_snapshot=_snapshot(kb_ids),
        )

    assert generator.calls == 0


@pytest.mark.parametrize(
    "failure",
    [
        KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED"),
        KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE"),
        KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_ARTIFACT_MISMATCH"),
        RuntimeError("unclassified-provider-secret"),
    ],
)
def test_security_and_unknown_failures_fail_closed_without_generation(
    failure: Exception,
) -> None:
    generator = _ForbiddenGenerator()

    with pytest.raises(
        (
            KnowledgeBaseRealtimeAccessDenied,
            KnowledgeBaseSnapshotError,
            AuthorizedResourceRetrievalError,
        )
    ):
        AnswerService(
            _SelectiveOutcomeRetrieval(fatal_failures={"kb-b": failure}),
            generator=generator,
        ).answer(
            "policy",
            "unused",
            resource_ids=("kb-a", "kb-b"),
            knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
        )

    assert generator.calls == 0


@pytest.mark.parametrize(
    "cause", ["session", "department_grant", "organization_grant", "emergency"]
)
def test_post_retrieval_access_revalidation_happens_before_fusion_and_generation(
    cause: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retrieval = _RevalidatingRetrieval(
        post_failure=KnowledgeBaseRealtimeAccessDenied(
            "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE"
            if cause == "emergency"
            else "KNOWLEDGE_BASE_ACCESS_REVOKED"
        )
    )
    generator = _ForbiddenGenerator()
    fusion_calls = 0

    def forbidden_fusion(*_args: Any, **_kwargs: Any):
        nonlocal fusion_calls
        fusion_calls += 1
        raise AssertionError("RRF must not run after access revocation")

    monkeypatch.setattr(
        "app.application.orchestration.answer_service.reciprocal_rank_fusion",
        forbidden_fusion,
    )
    grant, bindings = _guard_context(("kb-a", "kb-b"))

    with pytest.raises(KnowledgeBaseRealtimeAccessDenied):
        AnswerService(
            retrieval,
            generator=generator,
            knowledge_base_access_revalidator=retrieval.revalidate_snapshot_access,
        ).answer(
            "policy",
            "unused",
            resource_ids=("kb-a", "kb-b"),
            knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
            knowledge_base_scope_grant=grant,
            knowledge_base_source_bindings=bindings,
            knowledge_base_auth_session_id="session-batch5",
            knowledge_base_identity_version="identity.v1",
        )

    assert retrieval.revalidation_stages == ["backend_read", "evidence_ingress"]
    assert retrieval.calls == ["kb-a", "kb-b"]
    assert fusion_calls == 0
    assert generator.calls == 0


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
        self.snapshot_refs: dict[str, KnowledgeBaseSnapshotRef] = {}

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        self.calls += 1
        self.snapshot_refs[kb_id] = kwargs["snapshot_ref"]
        return _pack(query, kb_id, kwargs["snapshot_ref"])


class _QueuedPinnedRetrieval:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0
        self.calls: list[str] = []
        self.snapshot_refs: dict[str, KnowledgeBaseSnapshotRef] = {}

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        with self._lock:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
            self.calls.append(kb_id)
            self.snapshot_refs[kb_id] = kwargs["snapshot_ref"]
        try:
            time.sleep(0.01)
            return _pack(query, kb_id, kwargs["snapshot_ref"])
        finally:
            with self._lock:
                self._active -= 1


class _SelectiveOutcomeRetrieval:
    def __init__(
        self,
        *,
        no_hit_ids: set[str] | None = None,
        operational_failures: dict[str, Exception] | None = None,
        fatal_failures: dict[str, Exception] | None = None,
    ) -> None:
        self._no_hit_ids = no_hit_ids or set()
        self._operational_failures = operational_failures or {}
        self._fatal_failures = fatal_failures or {}

    def retrieve(self, query: str, kb_id: str, **kwargs: Any) -> EvidencePack:
        if kb_id in self._fatal_failures:
            raise self._fatal_failures[kb_id]
        if kb_id in self._operational_failures:
            raise self._operational_failures[kb_id]
        ref = kwargs["snapshot_ref"]
        if kb_id in self._no_hit_ids:
            return EvidencePack(query=query, index_version=ref.document_index_version_id)
        return _pack(query, kb_id, ref)


class _RevalidatingRetrieval(_QueuedPinnedRetrieval):
    def __init__(self, *, post_failure: Exception) -> None:
        super().__init__()
        self._post_failure = post_failure
        self.revalidation_stages: list[str] = []

    def revalidate_snapshot_access(self, *, stage: str, **_kwargs: Any) -> None:
        self.revalidation_stages.append(stage)
        if stage == "evidence_ingress":
            raise self._post_failure


class _ForbiddenGenerator:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, *_args: Any, **_kwargs: Any) -> str:
        self.calls += 1
        return "forbidden"

    def stream_generate(self, *_args: Any, **_kwargs: Any):
        self.calls += 1
        yield "forbidden"


class _CountingGenerator(_ForbiddenGenerator):
    def __init__(self, text: str) -> None:
        super().__init__()
        self._text = text

    def generate(self, *_args: Any, **_kwargs: Any) -> str:
        self.calls += 1
        return self._text

    def stream_generate(self, *_args: Any, **_kwargs: Any):
        self.calls += 1
        yield self._text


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
        profile_index_version_id=f"profile-index-{kb_id}",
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


def _guard_context(
    kb_ids: tuple[str, ...],
) -> tuple[AuthorizedScopeGrant, tuple[KnowledgeBaseSourceBinding, ...]]:
    now = datetime(2026, 8, 18, tzinfo=UTC)
    source_ids = tuple(f"source-{kb_id}" for kb_id in kb_ids)
    grant = AuthorizedScopeGrant(
        grant_id="grant-batch5",
        request_id="request-batch5",
        trace_id="request-batch5",
        actor_id="actor-batch5",
        role="analyst",
        workspace="knowledge",
        capability_registry_version="capability.v1",
        data_profile_version="profile.v1",
        source_binding_version="binding.v1",
        requested_goal_types=("knowledge.question_answer",),
        authorized_goal_types=("knowledge.question_answer",),
        authorized_capability_ids=("knowledge_search",),
        authorized_source_ids=tuple(sorted(source_ids)),
        knowledge_base_ids=tuple(sorted(kb_ids)),
        scope_outcome="full",
        issued_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=5),
    )
    bindings = tuple(
        sorted(
            (
                KnowledgeBaseSourceBinding(
                    source_id=f"source-{kb_id}",
                    kb_id=kb_id,
                )
                for kb_id in kb_ids
            ),
            key=lambda item: (item.source_id, item.kb_id),
        )
    )
    return grant, bindings
