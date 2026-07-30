import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.application.answer_service import AnswerService, AnswerStream
from app.application.chat_service import run_chat_stream
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.db.models import DbResultDTO
from app.domain.observability.models import QueryLogRecord
from app.domain.query.classifier import classify_query
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.main import app
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, CitationItem, RouteEvent

_QUERY_LOG_BUDGET_FIELDS = {
    "semantic_query_type": "",
    "working_memory_total_turns": 0,
    "working_memory_selected_turns": 0,
    "working_memory_selection_mode": "",
    "working_memory_tokens": 0,
    "context_budget_schema": "",
    "context_budget_shadow": False,
    "context_model_limit_tokens": 0,
    "context_output_reserve_tokens": 0,
    "context_safety_margin_tokens": 0,
    "context_available_input_tokens": 0,
    "context_query_tokens": 0,
    "context_memory_budget_tokens": 0,
    "context_evidence_budget_tokens": 0,
    "context_estimated_input_tokens": 0,
    "context_budget_overflow": False,
    "context_budget_reason_codes": [],
    "candidate_k": 0,
    "retrieved_count": 0,
    "rerank_top_n": 0,
    "rerank_input_count": 0,
    "rerank_output_count": 0,
    "context_default_top_n": 0,
    "context_selected_count": 0,
    "context_dropped_count": 0,
    "context_tokens": 0,
    "context_selection_mode": "",
    "max_output_tokens": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "reasoning_tokens": 0,
    "finish_reason": "",
    "answer_strategy": "",
}

client = TestClient(app)


def test_query_log_record_serializes_all_defaulted_answer_budget_fields() -> None:
    record = QueryLogRecord(
        request_id="budget-r1",
        route="doc",
        query_type="unknown",
        latency_ms=1,
    )

    dumped = record.model_dump(mode="json")
    assert record.schema_version == 5
    for field_name, default in _QUERY_LOG_BUDGET_FIELDS.items():
        assert dumped[field_name] == default


class _FixedGenerator:
    def generate(self, _prompt, _evidence) -> str:
        return "固定模型回答"


def test_chat_api_persists_semantic_query_type_from_classifier(tmp_path: Path) -> None:
    query = "介绍一下东华能源"
    sink = JsonlSink(tmp_path)
    container = Container()
    container.generator = _FixedGenerator()
    container.observability_sink = sink
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container

    try:
        response = client.post("/api/chat", json={"message": query, "stream": False})
        assert response.status_code == 200
        records = sink.read_queries()
        assert len(records) == 1
        assert records[0].semantic_query_type == classify_query(query).query_type
        assert records[0].semantic_query_type == "introduction"
    finally:
        app.dependency_overrides.clear()


def test_technical_route_analysis_uses_broad_analysis_budget_class() -> None:
    query_class = classify_query("我国碳纤维主要生产厂商技术路线分析")

    assert query_class.query_type == "analysis"
    assert query_class.is_multi_entity is False


class _FixedDocAnswerService:
    def stream_answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerStream:
        del company
        evidence = EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="东华能源固定证据",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="doc-1",
                    file_name="intro.txt",
                    page=1,
                    source_span="page:1",
                )
            ],
            vector_hits=1,
        )
        return AnswerStream(evidence=evidence, chunks=iter(["固定", "文档回答"]), refused=False)


class _FixedDbService:
    def query(self, _query: str, **_kwargs) -> DbResultDTO:
        return DbResultDTO(
            columns=["ORDERNUM", "ORDERSTATE"],
            rows=[["RD1731801090025", "5"]],
            query_meta={"query_type": "sales_order", "query_id": "sales_order_detail"},
        )


class _OneEvidenceRetrieval:
    def retrieve(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        period_start=None,
        period_end=None,
    ) -> EvidencePack:
        del company, period_start, period_end
        return EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="预算测试证据",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="budget-doc",
                )
            ],
            vector_hits=1,
        )


class _BudgetAwareGenerator:
    def __init__(self) -> None:
        self.kwargs: dict = {}

    def stream_generate(self, _prompt, _evidence, **kwargs):
        self.kwargs = kwargs
        yield "预算回答"


class _LegacyStreamingGenerator:
    def stream_generate(self, _prompt, _evidence):
        yield "旧生成器回答"


class _LengthThenStopGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def stream_generate(
        self,
        prompt,
        _evidence,
        *,
        max_tokens: int,
        usage_sink: dict,
    ):
        self.calls.append((prompt, max_tokens))
        if len(self.calls) == 1:
            usage_sink.update(
                prompt_tokens=100,
                completion_tokens=max_tokens,
                finish_reason="length",
            )
            yield "第一段尚未完成。"
            return
        usage_sink.update(
            prompt_tokens=120,
            completion_tokens=256,
            finish_reason="stop",
        )
        yield "第二段完成结论。"


class _AlwaysLengthGenerator:
    def stream_generate(
        self,
        _prompt,
        _evidence,
        *,
        max_tokens: int,
        usage_sink: dict,
    ):
        usage_sink.update(completion_tokens=max_tokens, finish_reason="length")
        yield "仍未完成。"


class _NoConfigGenerator:
    def __init__(self) -> None:
        self.kwargs: dict | None = None

    def stream_generate(self, _prompt, _evidence, **kwargs):
        self.kwargs = kwargs
        yield "无配置回答"


def _budgeted_answer_service(generator) -> AnswerService:
    return AnswerService(
        _OneEvidenceRetrieval(),  # type: ignore[arg-type]
        generator=generator,
        generation_config={"default_max_tokens": 4096, "hard_max_tokens": 16384},
        context_config={"model_context_limit": 128000, "safety_margin_tokens": 2000},
        query_policy={"summary": {"max_output_tokens": 8192}},
    )


def _analysis_answer_service(generator) -> AnswerService:
    return AnswerService(
        _OneEvidenceRetrieval(),  # type: ignore[arg-type]
        generator=generator,
        generation_config={"default_max_tokens": 4096, "hard_max_tokens": 16384},
        context_config={"model_context_limit": 128000, "safety_margin_tokens": 2000},
        query_policy={"analysis": {"max_output_tokens": 8192}},
    )


def test_answer_service_passes_summary_budget_to_stream_generator() -> None:
    generator = _BudgetAwareGenerator()
    result = _budgeted_answer_service(generator).stream_answer(
        "总结资料",
        "kb1",
        query_type="summary",
    )

    assert list(result.chunks) == ["预算回答"]
    assert generator.kwargs["max_tokens"] == 8192
    assert generator.kwargs["usage_sink"] is result.usage
    assert result.max_output_tokens == 8192
    assert result.prompt_tokens_estimate > 0


def test_answer_service_continues_once_when_provider_reports_length() -> None:
    generator = _LengthThenStopGenerator()
    result = _analysis_answer_service(generator).stream_answer(
        "分析技术路线",
        "kb1",
        query_type="analysis",
    )

    answer = "".join(result.chunks)

    assert answer == "第一段尚未完成。\n第二段完成结论。"
    assert [max_tokens for _prompt, max_tokens in generator.calls] == [8192, 8192]
    assert "上一段回答因输出长度上限中止" in generator.calls[1][0]
    assert result.usage["prompt_tokens"] == 220
    assert result.usage["completion_tokens"] == 8448
    assert result.usage["finish_reason"] == "stop"
    assert result.usage["initial_finish_reason"] == "length"
    assert result.usage["continuation_count"] == 1


def test_answer_service_exposes_notice_when_bounded_continuation_is_still_truncated() -> None:
    result = _analysis_answer_service(_AlwaysLengthGenerator()).stream_answer(
        "分析技术路线",
        "kb1",
        query_type="analysis",
    )

    answer = "".join(result.chunks)

    assert answer.count("仍未完成。") == 2
    assert "回答已达到系统安全输出上限" in answer
    assert result.usage["continuation_count"] == 1
    assert result.usage["truncation_unresolved"] is True
    assert result.usage["finish_reason"] == "length"


def test_answer_service_typeerror_falls_back_for_legacy_stream_generator() -> None:
    result = _budgeted_answer_service(_LegacyStreamingGenerator()).stream_answer(
        "总结资料",
        "kb1",
        query_type="summary",
    )

    assert list(result.chunks) == ["旧生成器回答"]


def test_answer_service_without_budget_config_preserves_no_kwargs_call() -> None:
    generator = _NoConfigGenerator()
    service = AnswerService(_OneEvidenceRetrieval(), generator=generator)  # type: ignore[arg-type]

    result = service.stream_answer("总结资料", "kb1", query_type="summary")

    assert list(result.chunks) == ["无配置回答"]
    assert generator.kwargs == {}
    assert result.max_output_tokens == 0
    assert result.usage == {}


class _UsageDocAnswerService:
    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerStream:
        del company
        assert query_type == "introduction"
        usage: dict = {}
        evidence = EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="东华能源观测证据",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="usage-doc",
                    file_name="usage.txt",
                )
            ],
            vector_hits=1,
        )

        def chunks():
            yield "观测回答"
            usage.update(
                prompt_tokens=120,
                completion_tokens=64,
                reasoning_tokens=8,
                finish_reason="length",
            )

        return AnswerStream(
            evidence=evidence,
            chunks=chunks(),
            max_output_tokens=8192,
            prompt_tokens_estimate=100,
            usage=usage,
        )


def test_chat_observability_records_consumed_usage_and_preserves_sse_sequence(
    tmp_path: Path,
) -> None:
    sink = JsonlSink(tmp_path)
    events = _run_events(
        ChatRequest(message="介绍一下东华能源", kb_id="kb1", stream=True),
        answer_service=_UsageDocAnswerService(),
        observability_sink=sink,
    )

    record = sink.read_queries()[0]
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")
    assert record.max_output_tokens == 8192
    assert record.prompt_tokens == 120
    assert record.completion_tokens == 64
    assert record.reasoning_tokens == 8
    assert record.finish_reason == "length"
    assert answer_span.attributes["max_output_tokens"] == 8192
    assert answer_span.attributes["prompt_tokens"] == 120
    assert answer_span.attributes["completion_tokens"] == 64
    assert answer_span.attributes["reasoning_tokens"] == 8
    assert answer_span.attributes["finish_reason"] == "length"
    assert [event.type for event in events] == [
        "start",
        "context",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]


def test_db_route_does_not_fabricate_generation_usage(tmp_path: Path) -> None:
    sink = JsonlSink(tmp_path)
    _run_events(
        ChatRequest(message="查一下订单RD1731801090025的相关信息", stream=True),
        db_service=_FixedDbService(),
        observability_sink=sink,
    )

    record = sink.read_queries()[0]
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")
    assert record.max_output_tokens == 0
    assert record.prompt_tokens == 0
    assert record.completion_tokens == 0
    assert record.reasoning_tokens == 0
    assert record.finish_reason == ""
    assert answer_span.attributes["max_output_tokens"] == 0
    assert answer_span.attributes["prompt_tokens"] == 0
    assert answer_span.attributes["completion_tokens"] == 0
    assert answer_span.attributes["reasoning_tokens"] == 0
    assert answer_span.attributes["finish_reason"] == ""


def test_foundation_wiring_preserves_doc_answer_route_and_citations_contract() -> None:
    before_wiring = (
        "固定文档回答",
        "doc",
        [
            CitationItem(
                citation_id="c1",
                source_type="chunk",
                file_id="doc-1",
                file_name="intro.txt",
                page=1,
                score=0.9,
                source_span="page:1",
                preview_text="东华能源固定证据",
            )
        ],
    )
    events = _run_events(
        ChatRequest(message="介绍一下东华能源", kb_id="kb1", stream=True),
        answer_service=_FixedDocAnswerService(),
    )

    after_wiring = (_answer_text(events), _route(events), _citations(events))
    assert after_wiring == before_wiring


def test_foundation_wiring_preserves_db_answer_route_and_citations_contract() -> None:
    before_wiring = (
        "查到 1 条记录。",
        "db",
        [
            CitationItem(
                citation_id="db:sales_order:1",
                source_type="db_row",
                source_span="row:1",
                preview_text="ORDERNUM=RD1731801090025; ORDERSTATE=5",
            )
        ],
    )
    events = _run_events(
        ChatRequest(message="查一下订单RD1731801090025的相关信息", stream=True),
        db_service=_FixedDbService(),
    )

    after_wiring = (_answer_text(events), _route(events), _citations(events))
    assert after_wiring == before_wiring


def _run_events(request: ChatRequest, **services):
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                request,
                emit_retrieval_progress=False,
                **services,
            )
        ]

    return asyncio.run(_run())


def _answer_text(events) -> str:
    return "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))


def _route(events) -> str:
    return next(event.route for event in events if isinstance(event, RouteEvent))


def _citations(events) -> list[CitationItem]:
    return next(event.items for event in events if isinstance(event, CitationsEvent))
