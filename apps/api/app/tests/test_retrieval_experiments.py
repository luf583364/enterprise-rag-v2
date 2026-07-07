"""Experiment-platform passthrough + IR-metric + reranker unit tests.

Proves the three things the platform upgrade claims:
1. IR metric math is correct (hand-computed expectations).
2. `req.top_k` / `req.reranker` genuinely reach the retrieval call — different
   configs produce different metrics on the same corpus (no more display-only
   parameters).
3. The cross-encoder reranker reorders by score, caps work at top_n, and
   degrades to the incoming order on failure (never breaks retrieval).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application import experiment_service
from app.domain.evaluation.ir_metrics import doc_recall_at_k, mrr, ndcg_at_k
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker
from app.schemas.console import ModelExperimentRunRequest

# --- IR metric math -----------------------------------------------------------


def test_doc_recall_counts_unique_files_within_k():
    ranked = ["a.pdf", "b.pdf", "r1.pdf", "r1.pdf", "r2.pdf"]
    relevant = ["r1.pdf", "r2.pdf"]
    assert doc_recall_at_k(ranked, relevant, 2) == 0.0
    assert doc_recall_at_k(ranked, relevant, 3) == 0.5
    assert doc_recall_at_k(ranked, relevant, 5) == 1.0
    assert doc_recall_at_k(ranked, [], 5) == 0.0


def test_mrr_is_reciprocal_rank_of_first_relevant():
    assert mrr(["x.pdf", "r.pdf"], ["r.pdf"]) == 0.5
    assert mrr(["r.pdf"], ["r.pdf"]) == 1.0
    assert mrr(["x.pdf"], ["r.pdf"]) == 0.0


def test_ndcg_binary_gains_against_all_relevant_ideal():
    assert ndcg_at_k(["r.pdf"], ["r.pdf"], 1) == pytest.approx(1.0)
    # DCG = 1/log2(3); IDCG@2 = 1 + 1/log2(3)
    expected = (1 / 1.584962500721156) / (1 + 1 / 1.584962500721156)
    assert ndcg_at_k(["x.pdf", "r.pdf"], ["r.pdf"], 2) == pytest.approx(expected)
    # truncated result list is penalized against the same fixed ideal
    assert ndcg_at_k(["r.pdf"], ["r.pdf"], 10) < ndcg_at_k(["r.pdf"], ["r.pdf"], 1)


# --- cross-encoder reranker -----------------------------------------------------


def _item(name: str, text: str = "t") -> EvidenceItem:
    return EvidenceItem(text=text, source_type="chunk", kb_id="kb", file_id=name, file_name=name)


def test_cross_encoder_reorders_by_score_and_updates_scores():
    reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=lambda pairs: [0.1, 0.9, 0.5],
    )
    out = reranker.rerank("q", [_item("a"), _item("b"), _item("c")])
    assert [i.file_name for i in out] == ["b", "c", "a"]
    assert [i.score for i in out] == [0.9, 0.5, 0.1]


def test_cross_encoder_top_n_caps_scoring_and_keeps_tail():
    reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused", top_n=2),
        scorer=lambda pairs: [0.1, 0.9][: len(pairs)],
    )
    out = reranker.rerank("q", [_item("a"), _item("b"), _item("c")])
    assert [i.file_name for i in out] == ["b", "a", "c"]  # only head reordered


def test_cross_encoder_failure_degrades_to_original_order():
    def boom(pairs):
        raise RuntimeError("model exploded")

    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="unused"), scorer=boom)
    items = [_item("a"), _item("b")]
    assert reranker.rerank("q", items) == items


# --- experiment passthrough -----------------------------------------------------


class _FakePlanner:
    """Fixed ranking; records every requested top_k. Relevant doc at rank 5."""

    RANKING = ["x1.pdf", "x2.pdf", "x3.pdf", "x4.pdf", "relevant.pdf", "x5.pdf"]

    def __init__(self) -> None:
        self.seen_top_k: list[int] = []

    def plan(self, query, kb_id, *, company=None, top_k=5):
        self.seen_top_k.append(top_k)
        items = [_item(name) for name in self.RANKING[:top_k]]
        return EvidencePack(query=query, items=items, vector_hits=len(items))


class _ReverseReranker:
    def rerank(self, query, items):
        return list(reversed(items))


def _write_dataset(tmp_path: Path) -> Path:
    path = tmp_path / "retrieval_cases_test.jsonl"
    case = {
        "id": "t1",
        "query": "q",
        "kb_id": "kb",
        "relevant_files": ["relevant.pdf"],
    }
    path.write_text(json.dumps(case) + "\n", encoding="utf-8")
    return path


def _run(req_top_k: int, reranker_choice: str, live, monkeypatch, tmp_path):
    monkeypatch.setattr(experiment_service, "RETRIEVAL_DATASET_PATH", _write_dataset(tmp_path))
    monkeypatch.setattr(experiment_service, "load_frozen_cases", lambda: [])
    store = SimpleNamespace(runs=[], add=lambda run: store.runs.append(run))
    service = experiment_service.ExperimentService(store)
    req = ModelExperimentRunRequest(
        dataset_id="retrieval-v1-files",
        index_id="kb",
        baseline_id="b",
        router_mode="two-stage",
        top_k=req_top_k,
        reranker=reranker_choice,
        generator_model="none",
    )
    return service.run(req, live=live)


def _fake_live(planner, reranker=None):
    return SimpleNamespace(
        retrieval_planner=planner,
        reranker=reranker,
        jobs={},
        kb_registry=SimpleNamespace(list=lambda: [SimpleNamespace(kb_id="kb")]),
    )


def test_top_k_reaches_planner_and_changes_metrics(monkeypatch, tmp_path):
    planner = _FakePlanner()
    live = _fake_live(planner)

    shallow = _run(3, "none", live, monkeypatch, tmp_path)
    deep = _run(6, "none", live, monkeypatch, tmp_path)

    assert planner.seen_top_k == [3, 6]  # the form value really reached retrieval
    c_shallow, c_deep = shallow.candidates[0], deep.candidates[0]
    assert c_shallow.recall10 == 0.0  # relevant doc at rank 5, truncated at 3
    assert c_deep.recall10 == 1.0
    assert c_deep.mrr == pytest.approx(1 / 5)
    assert c_shallow.ndcg < c_deep.ndcg


def test_reranker_choice_changes_ranking_metrics(monkeypatch, tmp_path):
    live = _fake_live(_FakePlanner(), reranker=_ReverseReranker())

    plain = _run(6, "none", live, monkeypatch, tmp_path)
    reranked = _run(6, "bge-reranker", live, monkeypatch, tmp_path)

    # reversed ranking moves relevant.pdf from rank 5 to rank 2 (of 6)
    assert plain.candidates[0].mrr == pytest.approx(1 / 5)
    assert reranked.candidates[0].mrr == pytest.approx(1 / 2)
    assert "bge-reranker-v2-m3" in reranked.candidates[0].name
    assert "none" in plain.candidates[0].name


def test_requested_reranker_unavailable_is_visible_not_silent(monkeypatch, tmp_path):
    live = _fake_live(_FakePlanner(), reranker=None)
    run = _run(6, "bge-reranker", live, monkeypatch, tmp_path)
    assert "unavailable" in run.candidates[0].name


def test_no_live_container_degrades_to_zero_metrics(monkeypatch, tmp_path):
    run = _run(6, "none", None, monkeypatch, tmp_path)
    candidate = run.candidates[0]
    assert candidate.recall5 == 0.0
    assert candidate.mrr == 0.0
    assert "未评估" in candidate.summary


# --- retrieval-analysis KPI passthrough ------------------------------------------


def _stored_run(run_id: str, created_at: str, recall5: float, ndcg: float):
    from app.schemas.console import ExperimentCandidate, ExperimentRun

    return ExperimentRun(
        id=run_id,
        name=run_id,
        dataset_id="retrieval-v1-files",
        dataset="d",
        baseline_id="b",
        index_id="kb",
        status="completed",
        created_at=created_at,
        summary="s",
        candidates=[
            ExperimentCandidate(
                id=f"{run_id}-c",
                name="c",
                summary="s",
                status="completed",
                route_acc=1.0,
                recall5=recall5,
                recall10=recall5,
                mrr=recall5,
                ndcg=ndcg,
                citation=1.0,
                unsupported=0.0,
                p95=100.0,
            )
        ],
        failures=[],
    )


def test_analysis_kpis_surface_newest_run_with_delta():
    from app.application.retrieval_analysis_service import RetrievalAnalysisService

    store = SimpleNamespace(
        list=lambda: [  # newest-first, matching both store implementations
            _stored_run("exp-new", "2026-07-06T02:00:00+00:00", recall5=0.95, ndcg=0.881),
            _stored_run("exp-old", "2026-07-06T01:00:00+00:00", recall5=1.0, ndcg=0.719),
        ]
    )
    kpis = {k.id: k for k in RetrievalAnalysisService(store, SimpleNamespace()).build().kpis}

    assert kpis["recall5"].value == "95.0%"
    assert kpis["recall5"].delta == "-5.0pp"
    assert kpis["recall5"].delta_up is False
    assert kpis["ndcg"].value == "0.881"
    assert kpis["ndcg"].delta == "+0.162"
    assert kpis["ndcg"].delta_up is True


def test_analysis_kpis_stay_na_with_empty_store():
    from app.application.retrieval_analysis_service import RetrievalAnalysisService

    store = SimpleNamespace(list=lambda: [])
    payload = RetrievalAnalysisService(store, SimpleNamespace()).build()
    ir = [k for k in payload.kpis if k.id in {"recall5", "recall10", "mrr", "ndcg"}]
    assert all(k.value == "—" and k.delta == "—" for k in ir)


def test_offline_container_audit_paths_are_dead_ends():
    """Iron law #5 pin (2026-07-07 smoke finding): the behavioral track's
    throwaway container must not hold ANY live observability reference —
    including the sink+outbox that Container.__init__ hands to DbService."""
    from app.application.experiment_service import _offline_container
    from app.domain.observability.sink import NullSink

    offline = _offline_container()

    assert isinstance(offline.observability_sink, NullSink)
    assert isinstance(offline.db_service._observability_sink, NullSink)
    assert offline.db_service._outbox is None
