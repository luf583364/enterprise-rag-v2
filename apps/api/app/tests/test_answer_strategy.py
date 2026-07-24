from __future__ import annotations

import asyncio

import pytest

from app.application.answer_service import AnswerStream
from app.application.chat_service import _summary_export_answer, run_chat_stream
from app.domain.db.models import DbResultDTO
from app.domain.generation.strategy import decide_answer_strategy
from app.domain.query.classifier import QueryClass
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, RouteEvent, TableEvent


def _query_class(query_type: str, *, aggregate: bool = False) -> QueryClass:
    return QueryClass(
        query_type=query_type,
        signals=[],
        is_compound=False,
        is_table_aggregation=aggregate,
        is_multi_entity=False,
        entity_count=1,
    )


def _items(count: int, *, source_type: str = "table_fact") -> list[EvidenceItem]:
    return [
        EvidenceItem(
            text=f"测试公司;型号=M{index:03d};规格={index}K",
            source_type=source_type,
            kb_id="kb1",
            file_id="file1",
            row_id=str(index),
        )
        for index in range(count)
    ]


@pytest.mark.parametrize("query_type", ["list", "table_aggregation"])
def test_structured_rows_strictly_over_threshold_use_summary_export(
    query_type: str,
) -> None:
    decision = decide_answer_strategy(_query_class(query_type), _items(101))

    assert decision.strategy == "summary_export"
    assert decision.reason == "structured_rows_over_threshold"
    assert decision.structured_row_count == 101


def test_threshold_boundary_remains_one_shot() -> None:
    decision = decide_answer_strategy(
        _query_class("table_aggregation", aggregate=True),
        _items(100),
    )

    assert decision.strategy == "one_shot"
    assert decision.structured_row_count == 100


def test_non_structured_query_never_uses_summary_export() -> None:
    decision = decide_answer_strategy(_query_class("single_fact"), _items(200))

    assert decision.strategy == "one_shot"
    assert decision.structured_row_count == 200


def test_chunk_only_evidence_remains_one_shot() -> None:
    decision = decide_answer_strategy(
        _query_class("table_aggregation", aggregate=True),
        _items(200, source_type="chunk"),
    )

    assert decision.strategy == "one_shot"
    assert decision.structured_row_count == 0


@pytest.mark.parametrize(
    "config",
    [None, {}, {"summary_export_row_threshold": -1}],
)
def test_missing_or_invalid_threshold_falls_back_to_100(config: dict | None) -> None:
    decision = decide_answer_strategy(
        _query_class("list"),
        _items(101),
        config=config,
    )

    assert decision.strategy == "summary_export"


def test_router_is_fail_safe_when_evidence_iteration_raises() -> None:
    class ExplodingItems(list):
        def __iter__(self):
            raise RuntimeError("injected strategy failure")

    decision = decide_answer_strategy(
        _query_class("table_aggregation", aggregate=True),
        ExplodingItems(),
    )

    assert decision.strategy == "one_shot"
    assert decision.reason == "default_one_shot"
    assert decision.structured_row_count == 0


def test_batch5_router_never_returns_map_reduce() -> None:
    decisions = [
        decide_answer_strategy(_query_class("list"), _items(count)) for count in range(0, 250, 7)
    ]

    assert {decision.strategy for decision in decisions} <= {
        "one_shot",
        "summary_export",
    }


class _StructuredAnswerService:
    def __init__(self, items: list[EvidenceItem]) -> None:
        self._items = items

    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerStream:
        del company, query_type
        pack = EvidencePack(
            query=query,
            items=self._items,
            table_fact_hits=len(self._items),
        )
        return AnswerStream(
            evidence=pack,
            chunks=iter(["不应替代确定性结构化答案"]),
        )


def _run_structured_events(
    query: str,
    items: list[EvidenceItem],
    *,
    sink: JsonlSink,
) -> list:
    async def collect() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message=query, kb_id="kb1", stream=True),
                answer_service=_StructuredAnswerService(items),  # type: ignore[arg-type]
                observability_sink=sink,
            )
        ]

    return asyncio.run(collect())


def _structured_items(count: int, *, company: str = "上海石化") -> list[EvidenceItem]:
    return [
        EvidenceItem(
            text=(f"{company};型号=SCF{index:03d};牌号=GRADE-{index:03d};规格={index + 1}K"),
            score=1.0 - (index / 1000),
            source_type="table_fact",
            kb_id="kb1",
            file_id="shanghai-table",
            file_name="上海石化产品表.xlsx",
            row_id=str(index + 1),
            source_span=f"row:{index + 1}",
        )
        for index in range(count)
    ]


def test_summary_export_renders_deterministic_20_row_preview() -> None:
    answer = _summary_export_answer(
        "上海石化有哪些型号、牌号和规格",
        _structured_items(150),
    )
    table_lines = [line for line in answer.splitlines() if line.startswith("| ")]

    assert "共 150 条" in answer
    assert "覆盖 150 个型号" in answer
    assert "SCF000" in answer
    assert "GRADE-019" in answer
    assert "SCF020" not in answer
    assert len(table_lines) == 22  # header + separator + at most 20 preview rows
    assert "完整结果请使用管理台导出功能获取" in answer


def test_summary_export_records_strategy_span_and_preserves_contract(tmp_path) -> None:
    sink = JsonlSink(tmp_path)
    items = _structured_items(150)
    events = _run_structured_events(
        "上海石化生产多少种型号，分别有哪些型号和规格",
        items,
        sink=sink,
    )
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    record = sink.read_queries()[0]
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")

    assert "共 150 条" in answer
    assert "不应替代确定性结构化答案" not in answer
    assert record.answer_strategy == "summary_export"
    assert answer_span.attributes["answer_strategy"] == "summary_export"
    assert len(citations.items) == len(items)
    assert [event.type for event in events] == [
        "start",
        "context",
        "route",
        "answer_delta",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]


def _shanghai_47_row_items() -> tuple[list[EvidenceItem], list[str]]:
    models = [
        "SCF35",
        "SCF35S",
        "SCF40S",
        "SCF45S",
        "SCF45M",
        "SCF50S",
        "SCF50M",
        "SCF55M",
        "SCF55ML",
        "SCF40H35",
        "SCF40HL35",
        "SCF40JL",
        "SCF35J",
        "SCF40J",
        "SCF40X",
        "SCF46J",
    ]
    items: list[EvidenceItem] = []
    for index in range(47):
        model = models[index % len(models)]
        items.append(
            EvidenceItem(
                text=f"上海石化;型号={model};规格={index + 3}K;牌号={model}-{index + 1}",
                source_type="table_fact",
                kb_id="kb1",
                file_id="shanghai-real-shape",
                row_id=str(index + 1),
                source_span=f"row:{index + 1}",
            )
        )
    return items, models


def test_owner_47_row_table_remains_complete_one_shot(tmp_path) -> None:
    sink = JsonlSink(tmp_path)
    items, models = _shanghai_47_row_items()
    events = _run_structured_events(
        "上海石化生产多少种型号，分别有哪些型号和规格",
        items,
        sink=sink,
    )
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))

    assert "| 型号 | 规格 |" in answer
    assert "共 16 种型号" in answer
    assert all(f"| {model} |" in answer for model in models)
    assert "以上仅为预览" not in answer
    assert sink.read_queries()[0].answer_strategy == "one_shot"


class _FixedDbService:
    def query(self, *args, **kwargs) -> DbResultDTO:
        del args, kwargs
        return DbResultDTO(
            columns=["ORDERNUM"],
            rows=[["RD1731801090025"]],
            query_meta={"query_type": "sales_order"},
        )


def test_db_route_leaves_answer_strategy_empty(tmp_path) -> None:
    sink = JsonlSink(tmp_path)

    async def collect() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="查一下订单RD1731801090025的相关信息",
                    stream=True,
                ),
                db_service=_FixedDbService(),  # type: ignore[arg-type]
                observability_sink=sink,
            )
        ]

    asyncio.run(collect())

    assert sink.read_queries()[0].answer_strategy == ""


def test_hybrid_route_applies_summary_export_without_losing_db_contract(tmp_path) -> None:
    sink = JsonlSink(tmp_path)
    items = _structured_items(150)

    async def collect() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message=("查一下订单RD1731801090025，并列出上海石化所有型号和规格"),
                    kb_id="kb1",
                    stream=True,
                ),
                answer_service=_StructuredAnswerService(items),  # type: ignore[arg-type]
                db_service=_FixedDbService(),  # type: ignore[arg-type]
                observability_sink=sink,
            )
        ]

    events = asyncio.run(collect())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    route = next(event for event in events if isinstance(event, RouteEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))

    assert route.route == "hybrid"
    assert "共 150 条" in answer
    assert any(isinstance(event, TableEvent) for event in events)
    assert len(citations.items) == 151
    assert sink.read_queries()[0].answer_strategy == "summary_export"


def test_map_reduce_gate_disabled_preserves_batch5_summary_decision() -> None:
    long_context = _items(1, source_type="chunk")
    long_context[0].text = "超" * 66667  # estimator: 50,001 tokens

    decisions = [
        decide_answer_strategy(
            _query_class("summary"),
            long_context,
            config=config,
        )
        for config in (None, {}, {"map_reduce_enabled": False})
    ]

    assert {decision.strategy for decision in decisions} == {"one_shot"}


def test_map_reduce_gate_enabled_for_summary_strictly_over_threshold() -> None:
    items = _items(1, source_type="chunk")
    items[0].text = "超长总结证据" * 100

    decision = decide_answer_strategy(
        _query_class("summary"),
        items,
        config={
            "map_reduce_enabled": True,
            "map_reduce_context_token_threshold": 100,
        },
    )

    assert decision.strategy == "map_reduce"
    assert decision.reason == "context_over_map_reduce_threshold"
    assert decision.context_tokens > 100


def test_map_reduce_gate_can_cover_broad_analysis_when_enabled() -> None:
    items = _items(1, source_type="chunk")
    items[0].text = "超长技术路线证据" * 100

    decision = decide_answer_strategy(
        _query_class("analysis"),
        items,
        config={
            "map_reduce_enabled": True,
            "map_reduce_context_token_threshold": 100,
        },
    )

    assert decision.strategy == "map_reduce"


def test_map_reduce_equal_threshold_and_non_summary_do_not_trigger() -> None:
    items = _items(1, source_type="chunk")
    items[0].text = "A" * 400  # estimator: exactly 100 tokens
    config = {
        "map_reduce_enabled": True,
        "map_reduce_context_token_threshold": 100,
    }

    at_threshold = decide_answer_strategy(_query_class("summary"), items, config=config)
    wrong_type = decide_answer_strategy(
        _query_class("introduction"),
        items,
        config={**config, "map_reduce_context_token_threshold": 10},
    )

    assert at_threshold.context_tokens == 100
    assert at_threshold.strategy == "one_shot"
    assert wrong_type.strategy == "one_shot"
