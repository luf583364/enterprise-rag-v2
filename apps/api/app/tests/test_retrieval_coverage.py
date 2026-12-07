import asyncio
from pathlib import Path

from app.application.orchestration.answer_service import AnswerStream
from app.application.conversation.chat_service import run_chat_stream
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.retrieval.policy import RetrievalPolicy
from app.domain.retrieval.selection import CoverageSelector
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest


_POLICY = {
    "introduction": {
        "candidate_k": 30,
        "rerank_top_n": 20,
        "context_top_n": 10,
        "max_context_tokens": 12000,
    },
    "single_fact": {
        "candidate_k": 15,
        "rerank_top_n": 8,
        "context_top_n": 4,
        "max_context_tokens": 6000,
    },
    "parameter": {
        "candidate_k": 15,
        "rerank_top_n": 8,
        "context_top_n": 4,
        "max_context_tokens": 6000,
    },
    "comparison": {
        "candidate_k": 40,
        "rerank_top_n": 24,
        "context_top_n": 4,
        "max_context_tokens": 16000,
    },
    "table_aggregation": {
        "candidate_k": 40,
        "rerank_top_n": 30,
        "context_top_n": 30,
        "max_context_tokens": 16000,
    },
}


def _item(file_id: str, score: float, suffix: str = "") -> EvidenceItem:
    return EvidenceItem(
        text=f"东华能源企业资料 {file_id} {suffix}",
        score=score,
        source_type="chunk",
        kb_id="test-database",
        file_id=file_id,
    )


def _policy() -> RetrievalPolicy:
    return RetrievalPolicy(
        _POLICY,
        default_candidate_k=10,
        default_context_top_n=10,
        default_max_context_tokens=16000,
    )


def test_introduction_policy_uses_30_20_10_budget() -> None:
    budget = _policy().for_query("介绍一下东华能源")

    assert (budget.candidate_k, budget.rerank_top_n, budget.context_top_n) == (30, 20, 10)
    assert budget.target_source_count == 3


def test_coverage_selector_adds_relevant_secondary_sources() -> None:
    items = [_item("a", 1.0, str(index)) for index in range(10)]
    items += [_item("b", 0.82), _item("c", 0.75)]
    selector = CoverageSelector(min_evidence_score=0.1)

    result = selector.for_context(items, _policy().for_query("介绍一下东华能源"))

    assert {item.file_id for item in result.items} == {"a", "b", "c"}
    assert result.source_count == 3
    assert result.max_per_source <= 8


def test_coverage_selector_does_not_force_weak_sources() -> None:
    items = [_item("a", 1.0, str(index)) for index in range(10)]
    items += [_item("b", 0.59), _item("c", 0.2)]

    result = CoverageSelector(min_evidence_score=0.1).for_context(
        items, _policy().for_query("介绍一下东华能源")
    )

    assert {item.file_id for item in result.items} == {"a"}


def test_coverage_uses_vector_score_after_reranker_replaces_display_score() -> None:
    items = [
        _item("a", -1.0),
        _item("b", -2.0),
        _item("c", -3.0),
    ]
    vector_scores = [1.0, 0.8, 0.7]
    items = [
        item.model_copy(update={"retrieval_score": vector_score})
        for item, vector_score in zip(items, vector_scores, strict=True)
    ]

    result = CoverageSelector(min_evidence_score=0.1).for_context(
        items, _policy().for_query("介绍一下东华能源")
    )

    assert {item.file_id for item in result.items} == {"a", "b", "c"}


def test_single_fact_keeps_relevance_order() -> None:
    items = [_item("a", 0.9), _item("b", 0.8), _item("c", 0.7)]

    result = CoverageSelector().for_context(items, _policy().for_query("东华能源成立于哪一年"))

    assert result.items == items


def test_table_aggregation_never_drops_table_fact_rows() -> None:
    facts = [
        EvidenceItem(
            text=f"型号={index}",
            score=0.9,
            source_type="table_fact",
            kb_id="test-database",
            file_id="table-a",
            row_id=str(index),
        )
        for index in range(35)
    ]

    result = CoverageSelector().for_context(facts, _policy().for_query("东华能源有哪些产品型号"))

    assert result.items == facts


class _CapturingPlanner:
    def __init__(self, items: list[EvidenceItem]) -> None:
        self.items = items
        self.top_k = 0

    def plan(self, query, kb_id, *, company=None, top_k=5):
        del company
        self.top_k = top_k
        return EvidencePack(
            query=query,
            items=self.items[:top_k],
            vector_hits=min(top_k, len(self.items)),
        )


def test_retrieval_service_applies_policy_and_records_diagnostics() -> None:
    items = [_item("a", 1.0, str(index)) for index in range(10)]
    items += [_item("b", 0.8), _item("c", 0.7)]
    planner = _CapturingPlanner(items)
    service = RetrievalService(
        planner,  # type: ignore[arg-type]
        default_top_k=10,
        query_policy=_POLICY,
        context_config={"default_top_n": 10, "max_context_tokens": 16000},
        min_evidence_score=0.1,
    )

    pack = service.retrieve("介绍一下东华能源", "test-database")

    assert planner.top_k == 30
    assert pack.candidate_k == 30
    assert pack.rerank_top_n == 20
    assert pack.context_default_top_n == 10
    assert pack.candidate_source_count == 3
    assert pack.selected_source_count == 3
    assert pack.context_selected_count == len(pack.items)
    assert pack.context_tokens > 0


def test_identifier_rows_remain_complete_beyond_default_context_top_n() -> None:
    rows = [
        EvidenceItem(
            text=f"headers: 型号 / 规格\nrow: 型号=QM4040; 规格={spec}",
            score=1.0 - index * 0.01,
            source_type="chunk",
            kb_id="pdf",
            file_id="f-pdf",
            table_id="p7-t0",
            row_id=f"r{index}",
        )
        for index, spec in enumerate(("1K", "3K", "6K", "12K", "24K", "48K"))
    ]
    planner = _CapturingPlanner(rows)
    service = RetrievalService(
        planner,  # type: ignore[arg-type]
        default_top_k=10,
        query_policy=_POLICY,
        context_config={"default_top_n": 4, "max_context_tokens": 6000},
        identifier_hybrid_enabled=True,
    )

    pack = service.retrieve("QM4040的性能指标", "pdf")

    assert len(pack.items) == 6
    assert {item.row_id for item in pack.items} == {f"r{index}" for index in range(6)}
    assert pack.context_default_top_n == 4
    assert pack.context_selection_mode == "identifier_complete_rows"


def test_multi_identifier_comparison_completes_rows_for_each_target() -> None:
    rows = [
        EvidenceItem(
            text=(
                "headers: 型号 / 规格 / 拉伸强度\n"
                f"row: 型号={model}; 规格={spec}; 拉伸强度={strength}"
            ),
            score=1.0 - index * 0.01,
            source_type="chunk",
            kb_id="pdf",
            file_id="standard",
            table_id="performance-table",
            row_id=f"{model}-{spec}",
        )
        for index, (model, spec, strength) in enumerate(
            [
                ("GQ3522", "1K", "3500"),
                ("GQ3522", "3K", "3500"),
                ("GQ3522", "6K", "3500"),
                ("GM3035", "1K", "3000"),
                ("GM3035", "3K", "3000"),
                ("GM3035", "6K", "3000"),
            ]
        )
    ]
    service = RetrievalService(
        _CapturingPlanner(rows),  # type: ignore[arg-type]
        default_top_k=10,
        query_policy=_POLICY,
        context_config={"default_top_n": 4, "max_context_tokens": 16000},
        identifier_hybrid_enabled=True,
    )

    pack = service.retrieve("对比GQ3522和GM3035的性能指标", "pdf")

    assert len(pack.items) == 6
    assert {
        identifier
        for item in pack.items
        for identifier in ("GQ3522", "GM3035")
        if identifier in item.text
    } == {"GQ3522", "GM3035"}
    assert pack.context_selection_mode == "identifier_complete_rows"


class _DiagnosticAnswerService:
    def stream_answer(self, query, kb_id, *, company=None):
        del company
        pack = EvidencePack(
            query=query,
            items=[_item("a", 0.9), _item("b", 0.8), _item("c", 0.7)],
            vector_hits=30,
            candidate_k=30,
            retrieved_count=30,
            rerank_top_n=20,
            rerank_input_count=20,
            rerank_output_count=20,
            context_default_top_n=10,
            context_selected_count=10,
            context_dropped_count=10,
            context_tokens=321,
            context_selection_mode="adaptive_source_coverage",
            candidate_source_count=6,
            selected_source_count=3,
            max_chunks_per_source=4,
            embedding_fingerprint="zhipu:embedding-3",
        )
        return AnswerStream(evidence=pack, chunks=iter(["固定回答"]), refused=False)


def test_chat_query_log_and_span_capture_retrieval_diagnostics(tmp_path: Path) -> None:
    sink = JsonlSink(tmp_path)

    async def _run() -> None:
        async for _event in run_chat_stream(
            ChatRequest(
                message="介绍一下东华能源",
                kb_id="test-database",
                stream=True,
            ),
            answer_service=_DiagnosticAnswerService(),
            observability_sink=sink,
            emit_retrieval_progress=False,
        ):
            pass

    asyncio.run(_run())
    record = sink.read_queries()[0]
    retrieval_span = next(span for span in sink.read_spans() if span.name == "chat.retrieval")

    assert record.candidate_k == 30
    assert record.retrieved_count == 30
    assert record.rerank_input_count == 20
    assert record.context_selected_count == 10
    assert record.context_tokens == 321
    assert record.context_selection_mode == "adaptive_source_coverage"
    assert retrieval_span.attributes["candidate_source_count"] == 6
    assert retrieval_span.attributes["selected_source_count"] == 3
    assert retrieval_span.attributes["embedding_fingerprint"] == "zhipu:embedding-3"
