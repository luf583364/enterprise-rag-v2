import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.application.answer_service import AnswerStream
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
    assert record.schema_version == 2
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
