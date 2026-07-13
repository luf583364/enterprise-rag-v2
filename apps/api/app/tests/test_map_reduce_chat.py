from __future__ import annotations

import asyncio
import threading

from app.application import chat_service
from app.application.answer_service import AnswerStream
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, RouteEvent, TableEvent

_ONE_SHOT_ANSWER = "原有 one-shot 答案"
_FINAL_REDUCE_ANSWER = "最终 map-reduce 回答"
_PARTIAL_TEXT = "局部摘要机密文本"
_EVIDENCE_MARKER = "证据原文机密标记"


class _SummaryAnswerService:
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
        del company
        assert query_type == "summary"
        return AnswerStream(
            evidence=EvidencePack(
                query=query,
                items=self._items,
                vector_hits=len(self._items),
            ),
            chunks=iter([_ONE_SHOT_ANSWER]),
        )


class _MapReduceGenerator:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.prompts: list[str] = []
        self.thread_ids: list[int] = []

    def generate(
        self,
        prompt: str,
        evidence: EvidencePack,
        *,
        max_tokens: int | None = None,
        usage_sink: dict | None = None,
    ) -> str:
        del max_tokens, usage_sink
        assert evidence.items == []
        self.prompts.append(prompt)
        self.thread_ids.append(threading.get_ident())
        if self.fail:
            raise RuntimeError("injected map failure")
        return _PARTIAL_TEXT if prompt.startswith("[MAP]") else _FINAL_REDUCE_ANSWER


class _FailIfCalledGenerator:
    def generate(self, *args, **kwargs) -> str:
        del args, kwargs
        raise AssertionError("map-reduce must stay disabled")


class _FixedDbService:
    def query(self, *args, **kwargs) -> DbResultDTO:
        del args, kwargs
        return DbResultDTO(
            columns=["ORDERNUM"],
            rows=[["RD1731801090025"]],
            query_meta={"query_type": "sales_order"},
        )


def _evidence(count: int = 3) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            text=f"{_EVIDENCE_MARKER}-{index}-" + ("总结内容" * 30),
            source_type="chunk",
            kb_id="kb1",
            file_id=f"file-{index}",
            file_name=f"资料-{index}.txt",
            source_span=f"chunk:{index}",
        )
        for index in range(count)
    ]


def _strategy_config(*, enabled: bool) -> dict:
    return {
        "summary_export_row_threshold": 100,
        "map_reduce_enabled": enabled,
        "map_reduce_context_token_threshold": 10,
        "map_token_budget": 80,
        "reduce_token_budget": 100,
    }


def _collect_events(
    request: ChatRequest,
    *,
    answer_service: _SummaryAnswerService,
    sink: JsonlSink,
    generator,
    db_service=None,
) -> list:
    async def collect() -> list:
        return [
            event
            async for event in chat_service.run_chat_stream(
                request,
                answer_service=answer_service,  # type: ignore[arg-type]
                db_service=db_service,
                observability_sink=sink,
                generator=generator,
            )
        ]

    return asyncio.run(collect())


def _answer(events: list) -> str:
    return "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )


def test_default_disabled_preserves_batch5_answer_and_sse_sequence(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        chat_service,
        "_answer_strategy_config",
        lambda: _strategy_config(enabled=False),
    )
    sink = JsonlSink(tmp_path)
    events = _collect_events(
        ChatRequest(message="总结这批资料", kb_id="kb1", stream=True),
        answer_service=_SummaryAnswerService(_evidence()),
        sink=sink,
        generator=_FailIfCalledGenerator(),
    )

    assert _answer(events) == chat_service._RETRIEVAL_PROGRESS_TEXT + _ONE_SHOT_ANSWER
    assert sink.read_queries()[0].answer_strategy == "one_shot"
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")
    assert "map_groups" not in answer_span.attributes
    assert "map_partials" not in answer_span.attributes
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


def test_enabled_map_reduce_runs_off_loop_and_preserves_citations(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        chat_service,
        "_answer_strategy_config",
        lambda: _strategy_config(enabled=True),
    )
    monkeypatch.setattr(
        chat_service,
        "_generation_config",
        lambda: {"long_answer_max_tokens": 2048},
    )
    sink = JsonlSink(tmp_path)
    generator = _MapReduceGenerator()
    main_thread = threading.get_ident()
    items = _evidence()
    events = _collect_events(
        ChatRequest(message="总结这批资料", kb_id="kb1", stream=True),
        answer_service=_SummaryAnswerService(items),
        sink=sink,
        generator=generator,
    )
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    record = sink.read_queries()[0]
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")

    assert _FINAL_REDUCE_ANSWER in _answer(events)
    assert _ONE_SHOT_ANSWER not in _answer(events)
    assert record.answer_strategy == "map_reduce"
    assert len(citations.items) == len(items)
    assert generator.thread_ids
    assert all(thread_id != main_thread for thread_id in generator.thread_ids)
    assert answer_span.attributes["map_groups"] == 3
    assert answer_span.attributes["map_partials"] == 3
    serialized_observability = record.model_dump_json() + answer_span.model_dump_json()
    assert _PARTIAL_TEXT not in serialized_observability
    assert _EVIDENCE_MARKER not in serialized_observability


def test_map_reduce_failure_falls_back_to_one_shot_and_is_observable(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        chat_service,
        "_answer_strategy_config",
        lambda: _strategy_config(enabled=True),
    )
    sink = JsonlSink(tmp_path)
    items = _evidence()
    events = _collect_events(
        ChatRequest(message="总结这批资料", kb_id="kb1", stream=True),
        answer_service=_SummaryAnswerService(items),
        sink=sink,
        generator=_MapReduceGenerator(fail=True),
    )
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    record = sink.read_queries()[0]
    answer_span = next(span for span in sink.read_spans() if span.name == "chat.answer")

    assert _ONE_SHOT_ANSWER in _answer(events)
    assert record.answer_strategy == "map_reduce_degraded"
    assert len(citations.items) == len(items)
    assert answer_span.attributes["map_groups"] == 3
    assert answer_span.attributes["map_partials"] == 0


def test_hybrid_map_reduce_changes_only_document_answer_text(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        chat_service,
        "_answer_strategy_config",
        lambda: _strategy_config(enabled=True),
    )
    sink = JsonlSink(tmp_path)
    items = _evidence()
    events = _collect_events(
        ChatRequest(
            message="总结订单RD1731801090025和相关资料",
            kb_id="kb1",
            stream=True,
        ),
        answer_service=_SummaryAnswerService(items),
        db_service=_FixedDbService(),  # type: ignore[arg-type]
        sink=sink,
        generator=_MapReduceGenerator(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))

    assert route.route == "hybrid"
    assert _FINAL_REDUCE_ANSWER in _answer(events)
    assert "查到 1 条记录" in _answer(events)
    assert any(isinstance(event, TableEvent) for event in events)
    assert len(citations.items) == len(items) + 1
    assert sink.read_queries()[0].answer_strategy == "map_reduce"
