import time
from pathlib import Path
from threading import Event

import pytest
import yaml

from app.application.orchestration.answer_service import AnswerService
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.core.config import FeatureFlags
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.retrieval.policy import RetrievalProfile
from app.domain.retrieval.rerank import NoopReranker
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.rerank import cross_encoder
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests._configuration_surface_fixtures import configuration_surface_path


class _CountingEmbedding:
    fingerprint = "test-embedding.v1"

    def __init__(self) -> None:
        self.query_calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, _text: str) -> list[float]:
        self.query_calls += 1
        return [1.0, 0.0]


@pytest.mark.parametrize(
    "scores", [[], [0.1], [0.1, 0.2, 0.3], [float("nan"), 0.2], [0.1, float("inf")]]
)
def test_invalid_reranker_scores_preserve_authorized_candidates(scores, caplog):
    items = [
        EvidenceItem(
            text=f"evidence {n}", source_type="chunk", kb_id="kb", file_id=f"f{n}", score=0.5
        )
        for n in range(2)
    ]
    reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"), scorer=lambda _: scores
    )
    result = reranker.rerank_candidates_with_trace("question", items)
    assert result.items is items
    assert result.invocation_count == 1
    assert not result.applied
    assert all(item.score == 0.5 for item in result.items)
    assert "failed (ValueError); keeping original order" in caplog.text


class _CountingReranker:
    def __init__(self) -> None:
        self.calls = 0
        self.batch_sizes: list[int] = []

    def rerank(self, _query: str, items: list[EvidenceItem]) -> list[EvidenceItem]:
        self.calls += 1
        self.batch_sizes.append(len(items))
        return [
            item.model_copy(update={"score": float(len(items) - index)})
            for index, item in enumerate(reversed(items))
        ]


def _services(
    *,
    strategy: str = "global",
    enabled: bool = True,
    reranker=None,
) -> tuple[AnswerService, RetrievalService, _CountingEmbedding, _CountingReranker]:
    embedder = _CountingEmbedding()
    store = InMemoryVectorStore(embedder)
    store.upsert(
        "documents",
        [
            VectorRecord(
                id=f"{kb_id}-chunk-{index:02d}",
                text=f"东华能源 {kb_id} evidence {index:02d}",
                metadata={
                    "kb_id": kb_id,
                    "file_id": f"{kb_id}-file-{index // 4}",
                    "enabled": True,
                },
            )
            for kb_id in ("kb-a", "kb-b", "kb-c")
            for index in range(24)
        ],
    )
    reranker = reranker if reranker is not None else _CountingReranker()
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            store,
            collection="documents",
        ),
        reranker=reranker,
        query_policy={
            "single_fact": {
                "candidate_k": 15,
                "rerank_top_n": 8,
                "context_top_n": 4,
                "max_context_tokens": 6000,
            },
            "introduction": {
                "candidate_k": 30,
                "rerank_top_n": 20,
                "context_top_n": 10,
                "max_context_tokens": 12000,
            },
        },
        context_config={"default_top_n": 10, "max_context_tokens": 16000},
        multi_kb_profile=RetrievalProfile(
            rerank_strategy=strategy,  # type: ignore[arg-type]
            per_resource_recall_top_k=20,
            global_rerank_top_n=30,
        ),
        global_kb_rerank_enabled=enabled,
    )
    return AnswerService(retrieval), retrieval, embedder, reranker


@pytest.mark.parametrize("path", ["explicit", "policy", "global"])
@pytest.mark.parametrize("valid", [True, False])
def test_retrieval_reports_actual_rerank_outcome(path, valid):
    batch_sizes = []

    def score(pairs):
        batch_sizes.append(len(pairs))
        return [0.5] * len(pairs) if valid else []

    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="unused", top_n=2), scorer=score)
    _, retrieval, _, _ = _services(reranker=reranker)
    query = "东华能源资料"
    if path == "global":
        raw = [retrieval.retrieve_raw(query, kb) for kb in ("kb-a", "kb-b")]
        pack = retrieval.finalize_multi_kb(query, raw, searched_resource_ids=("kb-a", "kb-b"))
    else:
        pack = retrieval.retrieve(query, "kb-a", top_k=5 if path == "explicit" else None)

    assert pack.items
    assert pack.reranked is valid
    assert pack.rerank_invocation_count == 1
    assert len(batch_sizes) == 1
    if path == "explicit":
        assert batch_sizes == [2]


def test_global_multi_kb_recall_embeds_once_and_batch_reranks_once() -> None:
    answer, _retrieval, embedder, reranker = _services()

    result = answer.answer(
        "介绍一下东华能源",
        "unused",
        resource_ids=("kb-a", "kb-b", "kb-c"),
    )

    assert embedder.query_calls == 1
    assert reranker.calls == 1
    assert reranker.batch_sizes == [20]
    assert result.evidence.embedding_call_count == 1
    assert result.evidence.rerank_strategy == "global"
    assert result.evidence.rerank_invocation_count == 1
    assert result.evidence.candidate_k == 60
    assert result.evidence.rerank_input_count == 20
    assert result.evidence.context_selected_count == 10
    assert len(result.evidence.resource_traces) == 3
    assert [trace.candidate_count for trace in result.evidence.resource_traces] == [20, 20, 20]


@pytest.mark.parametrize("failure", ["crash", "hang"])
def test_global_rerank_worker_failure_keeps_retrieval_available(monkeypatch, tmp_path, failure):
    # Load a tiny model substitute in the real child and exercise the private pipe.
    (tmp_path / "sentence_transformers.py").write_text(
        """
import os
import time

class CrossEncoder:
    def __init__(self, path, **kwargs):
        assert path == "local-model"
        assert kwargs["local_files_only"] and not kwargs["trust_remote_code"]
        print("synthetic library stdout")

    def predict(self, pairs, **kwargs):
        query = pairs[0][0]
        if query.startswith("crash"):
            os._exit(73)
        if query.startswith("hang"):
            time.sleep(30)
        return list(range(len(pairs)))
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(cross_encoder, "_REQUEST_TIMEOUT_SECONDS", 1.0)
    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="local-model"))
    recovery_started = Event()
    allow_recovery = Event()
    score = reranker._worker.score

    def wait_before_recovery(pairs, *, timeout):
        if reranker._recovering:
            recovery_started.set()
            assert allow_recovery.wait(timeout=5)
        return score(pairs, timeout=timeout)

    monkeypatch.setattr(reranker._worker, "score", wait_before_recovery)
    _, retrieval, _, _ = _services(reranker=reranker)
    _, without_rerank, _, _ = _services(reranker=NoopReranker())
    kb_ids = ("kb-a", "kb-b")
    query = f"{failure} 东华能源资料"
    raw = tuple(retrieval.retrieve_raw(query, kb) for kb in kb_ids)
    expected = without_rerank.finalize_multi_kb(query, raw, searched_resource_ids=kb_ids)
    try:
        reranker.warmup()
        worker = reranker._worker._process
        assert worker is not None and worker.poll() is None
        started = time.monotonic()
        result = retrieval.finalize_multi_kb(query, raw, searched_resource_ids=kb_ids)
        assert time.monotonic() - started < 5
        assert result.items == expected.items
        assert result.rerank_invocation_count == 1
        assert not result.reranked
        assert worker.poll() is not None

        assert recovery_started.wait(timeout=3)
        next_query = "东华能源资料"
        next_raw = tuple(retrieval.retrieve_raw(next_query, kb) for kb in kb_ids)
        during_recovery = retrieval.finalize_multi_kb(
            next_query, next_raw, searched_resource_ids=kb_ids
        )
        assert during_recovery.items and not during_recovery.reranked
        assert during_recovery.rerank_invocation_count == 0

        allow_recovery.set()
        reranker.warmup()  # Wait for background warmup to release the worker lock.
        monkeypatch.setattr(cross_encoder, "_REQUEST_TIMEOUT_SECONDS", 6.0)
        next_result = retrieval.finalize_multi_kb(
            next_query, next_raw, searched_resource_ids=kb_ids
        )
        assert next_result.reranked and next_result.items
        replacement = reranker._worker._process
        assert replacement is not None and replacement is not worker
        reranker.close()
        assert replacement.poll() is not None
    finally:
        allow_recovery.set()
        reranker.close()


def test_global_rerank_backfills_empty_kb_quota_without_losing_scope_trace() -> None:
    _answer, retrieval, embedder, reranker = _services()
    query = "介绍一下东华能源"
    selected = ("kb-a", "kb-empty-b", "kb-empty-c")
    context = retrieval.prepare_request_context(query)
    raw = tuple(retrieval.retrieve_raw(query, kb_id, request_context=context) for kb_id in selected)

    pack = retrieval.finalize_multi_kb(query, raw, searched_resource_ids=selected)

    assert embedder.query_calls == 1
    assert reranker.calls == 1
    assert reranker.batch_sizes == [20]
    assert pack.rerank_input_count == 20
    assert tuple(pack.searched_resource_ids) == selected
    assert [trace.kb_id for trace in pack.resource_traces] == list(selected)
    assert [trace.candidate_count for trace in pack.resource_traces] == [20, 0, 0]
    assert pack.failed_resource_ids == []
    assert not pack.partial_result
    assert all(item.kb_id == "kb-a" for item in pack.items)


def test_required_subject_survives_global_fusion_and_context_budgets() -> None:
    _, retrieval, _, _ = _services()
    query = "样本企业的法人是谁？"
    raw = retrieval.retrieve_raw(query, "kb-a")
    anchor = raw.pack.items[-1]
    raw.pack.items[-1] = anchor.model_copy(update={"text": "样本企业的法人为张某。"})
    original = retrieval.finalize_multi_kb(query, (raw,), searched_resource_ids=("kb-a",))
    covered = retrieval.finalize_multi_kb(
        query,
        (raw,),
        searched_resource_ids=("kb-a",),
        required_subjects=("样本企业",),
    )
    assert all("样本企业" not in item.text for item in original.items)
    assert any("样本企业" in item.text for item in covered.items)
    assert covered.rerank_input_count == original.rerank_input_count == 8
    assert covered.context_selected_count == original.context_selected_count == 4


@pytest.mark.parametrize(
    ("strategy", "enabled"),
    [("global", False), ("per_resource", True)],
)
def test_profile_or_feature_flag_rolls_back_to_per_resource_rerank(
    strategy: str, enabled: bool
) -> None:
    answer, _retrieval, embedder, reranker = _services(strategy=strategy, enabled=enabled)

    result = answer.answer(
        "介绍一下东华能源",
        "unused",
        resource_ids=("kb-a", "kb-b", "kb-c"),
    )

    assert embedder.query_calls == 1
    assert reranker.calls == 3
    assert result.evidence.rerank_strategy == "per_resource"
    assert result.evidence.rerank_invocation_count == 3


def test_public_retrieve_top_k_compatibility_stays_per_resource() -> None:
    _answer, retrieval, embedder, reranker = _services()

    pack = retrieval.retrieve("介绍一下东华能源", "kb-a", top_k=5)

    assert embedder.query_calls == 1
    assert reranker.calls == 1
    assert reranker.batch_sizes == [5]
    assert len(pack.items) == 5


@pytest.mark.parametrize("top_k", [None, 5])
def test_request_level_rerank_guard_refuses_unpinned_model_input(top_k: int | None) -> None:
    _answer, retrieval, _embedder, reranker = _services()

    with pytest.raises(ValueError, match="rerank input requires pinned authorized scope"):
        retrieval.retrieve("query", "kb-a", top_k=top_k, revalidate_before_rerank=True)

    assert reranker.calls == 0


def test_cross_encoder_trace_reports_one_batch_invocation() -> None:
    calls: list[int] = []

    def scorer(pairs: list[tuple[str, str]]) -> list[float]:
        calls.append(len(pairs))
        return [float(index) for index, _pair in enumerate(pairs)]

    reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused-test-model", batch_size=16),
        scorer=scorer,
    )
    items = [
        EvidenceItem(
            text=f"candidate {index}",
            source_type="chunk",
            kb_id="kb-a",
            file_id=f"file-{index}",
        )
        for index in range(30)
    ]

    traced = reranker.rerank_candidates_with_trace("query", items)

    assert calls == [30]
    assert traced.invocation_count == 1
    assert traced.queue_wait_ms >= 0
    assert traced.inference_ms >= 0
    assert len(traced.items) == 30


def test_global_rerank_flag_and_profile_have_safe_mirrors() -> None:
    root = Path(__file__).resolve().parents[4]
    local = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert FeatureFlags(_env_file=None).global_kb_rerank_v1 is False
    assert FeatureFlags(
        _env_file=None,
        authorized_resource_routing=True,
        global_kb_rerank_v1=True,
    ).global_kb_rerank_v1
    with pytest.raises(ValueError, match="AUTHORIZED_RESOURCE_ROUTING"):
        FeatureFlags(_env_file=None, global_kb_rerank_v1=True)
    assert local["feature_flags"]["global_kb_rerank_v1"] is True
    assert local["retrieval"]["multi_kb_profile"] == {
        "rerank_strategy": "global",
        "per_resource_recall_top_k": 20,
        "global_rerank_top_n": 30,
    }
    assert example["feature_flags"]["global_kb_rerank_v1"] is False
    assert example["retrieval"]["multi_kb_profile"]["rerank_strategy"] == "per_resource"
    assert "FF_V2_GLOBAL_KB_RERANK_V1=false" in (root / ".env.example").read_text(encoding="utf-8")
