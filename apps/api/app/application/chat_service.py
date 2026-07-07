"""Chat orchestrator for the frozen event contract.

P3 wires two-stage routing into the chat stream. Domain routing, retrieval, and
DB query semantics stay in their own modules; this layer only coordinates the
event sequence and maps internal results to public DTOs.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import anyio
from pydantic import BaseModel

from app.api.citations import citation_items_from_evidence
from app.application.answer_service import AnswerResult, AnswerService
from app.application.db_service import DbService
from app.domain.context.models import ContextResolution
from app.domain.context.resolver import resolve_context
from app.domain.context.window import select_memory_window
from app.domain.db.models import DbResultDTO
from app.domain.db.slots import extract_slots
from app.domain.observability.models import QueryLogRecord, utc_now_iso
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.domain.observability.span import SpanRecord
from app.domain.retrieval.evidence import EvidencePack
from app.domain.routing.router import RouteDecision, decide_route
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationItem,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
    TableEvent,
)

_REFUSAL_TEXT = "未在知识库中找到相关信息。"
_DB_NO_SLOT_TEXT = "缺少查询条件，请提供订单号或商品牌号。"
_DB_NO_ROWS_TEXT = "未查到匹配记录。"


def _to_context_event(resolution: ContextResolution) -> ContextEvent:
    return ContextEvent(
        dialogue_act=resolution.dialogue_act,
        standalone_query=resolution.standalone_query,
        inherits_previous_turn=resolution.inherited_context is not None,
    )


async def _generate_reply(
    resolution: ContextResolution,
    *,
    generator: Any | None = None,
    history: list[Any] | None = None,
) -> AsyncIterator[str]:
    """Plain-LLM chat for the `chat` fallback route — this is what the
    /dialogue page rides on (P0-2, plan doc). Seam is wired; Codex implements
    the generator branch:

    - Build a plain conversational prompt from `history` (last N turns,
      role-tagged) + resolution.standalone_query. NO retrieval, NO citations,
      NO db — this route must never touch the knowledge or DB paths.
    - Call generator.generate(prompt, EMPTY_EVIDENCE) in a thread
      (anyio.to_thread.run_sync) — the Generator protocol is sync.
    - Yield the text in ~64-char chunks (reuse _stream_text).
    - On generator exception: yield a graceful degraded reply, do not raise
      (the SSE error event is reserved for pipeline failures, not LLM
      hiccups — mirror how doc-route refusals read).
    """

    prompt = _plain_chat_prompt(resolution, history or [])
    evidence = EvidencePack(query=resolution.standalone_query, items=[])
    if generator is None:
        text = (
            f"当前普通智能对话模型未配置，已收到你的问题：{resolution.standalone_query}。"
            "本次未调用知识库或数据库；请配置模型后获取完整回答。"
        )
    else:
        try:
            text = await anyio.to_thread.run_sync(generator.generate, prompt, evidence)
        except Exception:
            text = "当前模型服务暂时不可用，请稍后再试。"
    async for chunk in _stream_text(str(text), chunk_size=64):
        yield chunk


async def _stream_text(text: str, *, chunk_size: int = 64) -> AsyncIterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


def _plain_chat_prompt(resolution: ContextResolution, history: list[Any]) -> str:
    turns: list[str] = []
    for turn in history:
        role = _turn_value(turn, "role") or "user"
        content = _turn_value(turn, "content")
        if content:
            turns.append(f"{role}: {content}")
    turns.append(f"user: {resolution.standalone_query}")
    return (
        "你是企业智能知识助手的普通智能对话模式。"
        "不要调用知识库、数据库或引用来源；仅根据用户输入进行通用对话。\n" + "\n".join(turns)
    )


def _turn_value(turn: Any, key: str) -> str:
    if isinstance(turn, dict):
        return str(turn.get(key) or "")
    return str(getattr(turn, key, "") or "")


async def run_chat_stream(
    request: ChatRequest,
    *,
    answer_service: AnswerService | None = None,
    db_service: DbService | None = None,
    observability_sink: ObservabilitySink | None = None,
    role: str | None = None,
    generator: Any | None = None,
    release_id: str | None = None,
    evidence_store: Any | None = None,
) -> AsyncIterator[BaseModel]:
    request_id = str(uuid.uuid4())
    started = time.monotonic()
    sink = observability_sink or NullSink()
    query_log = _QueryLogState(kb_id=request.kb_id, release_id=release_id)
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    try:
        span_started, span_start_ts = _start_span()
        history = select_memory_window(request.history)
        resolution = resolve_context(request.message, history)
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.context",
            start_ts=span_start_ts,
            started=span_started,
            attributes={
                "history_turns": len(history),
                "history_turns_raw": len(request.history),
                "has_kb": bool(request.kb_id),
                "dialogue_act": resolution.dialogue_act,
            },
            release_id=release_id,
        )
        yield _to_context_event(resolution)

        span_started, span_start_ts = _start_span()
        slots = extract_slots(resolution.standalone_query)
        query_log.query_type = slots.query_type
        decision = decide_route(
            resolution.standalone_query,
            kb_id=request.kb_id,
            slots=slots,
            dialogue_act=resolution.dialogue_act,
            must_retrieve=resolution.must_retrieve,
        )
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.route",
            start_ts=span_start_ts,
            started=span_started,
            attributes={
                "route": decision.route,
                "reason_count": len(decision.reason_codes),
                "has_valid_db_slot": slots.has_valid_slot,
            },
            release_id=release_id,
        )
        yield RouteEvent(
            route=decision.route,
            reason=";".join(decision.reason_codes),
            flags=_route_flags(decision, request),
        )
        query_log.route = decision.route
        query_log.reason_codes = list(decision.reason_codes)
        answer_started, answer_start_ts = _start_span()

        if decision.route == "clarify":
            query_log.refused = True
            yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
        elif decision.route == "doc":
            async for event in _run_doc_answer(
                resolution,
                request,
                answer_service=answer_service,
                query_log=query_log,
                span_sink=sink,
                request_id=request_id,
                release_id=release_id,
            ):
                query_log.observe(event)
                yield event
        elif decision.route == "db":
            async for event in _run_db_answer(
                resolution.standalone_query,
                db_service=db_service,
                request_id=request_id,
                query_log=query_log,
                role=role,
                span_sink=sink,
                release_id=release_id,
            ):
                query_log.observe(event)
                yield event
        elif decision.route == "hybrid":
            async for event in _run_hybrid_answer(
                resolution,
                request,
                answer_service=answer_service,
                db_service=db_service,
                request_id=request_id,
                query_log=query_log,
                role=role,
                span_sink=sink,
                release_id=release_id,
            ):
                query_log.observe(event)
                yield event
        else:
            event = RetrievalEvent(
                planner="p1_stub", table_fact_hits=0, vector_hits=0, rerank_hits=0
            )
            query_log.observe(event)
            yield event
            async for chunk in _generate_reply(
                resolution, generator=generator, history=history
            ):
                event = AnswerDeltaEvent(content=chunk)
                query_log.observe(event)
                yield event
            yield CitationsEvent(items=[])
        _finish_span(
            sink,
            request_id=request_id,
            name="chat.answer",
            start_ts=answer_start_ts,
            started=answer_started,
            attributes={
                "chunks": len(query_log.answer_parts),
                "refused": query_log.refused,
            },
            release_id=release_id,
        )
    except Exception as exc:  # pragma: no cover - exact failure source varies by phase
        query_log.refused = True
        yield ErrorEvent(code="chat_pipeline_error", message=str(exc))

    done_event = DoneEvent(
        request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000)
    )
    yield done_event
    _save_evidence_after_done(
        evidence_store,
        request_id=request_id,
        release_id=release_id,
        kb_id=request.kb_id,
        standalone_query=resolution.standalone_query if "resolution" in locals() else "",
        query_log=query_log,
    )
    _record_query_after_done(sink, query_log.to_record(request_id, done_event.latency_ms))


@dataclass
class _QueryLogState:
    kb_id: str | None = None
    release_id: str | None = None
    route: str = ""
    query_type: str = "unknown"
    db_query_id: str | None = None
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0
    refused: bool = False
    reason_codes: list[str] = field(default_factory=list)
    answer_parts: list[str] = field(default_factory=list)
    citation_items: list[CitationItem] = field(default_factory=list)

    def observe(self, event: BaseModel) -> None:
        if isinstance(event, RetrievalEvent):
            self.table_fact_hits = event.table_fact_hits
            self.vector_hits = event.vector_hits
            self.rerank_hits = event.rerank_hits
        elif isinstance(event, AnswerDeltaEvent):
            self.answer_parts.append(event.content)
        elif isinstance(event, CitationsEvent):
            self.citation_items = list(event.items)

    def to_record(self, request_id: str, latency_ms: int) -> QueryLogRecord:
        return QueryLogRecord(
            request_id=request_id,
            route=self.route,
            query_type=self.query_type,
            kb_id=self.kb_id,
            release_id=self.release_id,
            db_query_id=self.db_query_id,
            latency_ms=latency_ms,
            table_fact_hits=self.table_fact_hits,
            vector_hits=self.vector_hits,
            rerank_hits=self.rerank_hits,
            refused=self.refused,
            reason_codes=self.reason_codes,
            answer_preview="".join(self.answer_parts),
        )


def _record_query_after_done(sink: ObservabilitySink, record: QueryLogRecord) -> None:
    try:
        sink.record_query(record)
    except Exception:
        return None


def _start_span() -> tuple[float, str]:
    return time.monotonic(), utc_now_iso()


def _finish_span(
    sink: ObservabilitySink,
    *,
    request_id: str,
    name: str,
    start_ts: str,
    started: float,
    attributes: dict[str, str | int | bool] | None = None,
    release_id: str | None = None,
    status: str = "ok",
) -> None:
    writer = getattr(sink, "record_span", None)
    if writer is None:
        return None
    try:
        writer(
            SpanRecord(
                trace_id=request_id,
                name=name,
                start_ts=start_ts,
                end_ts=utc_now_iso(),
                duration_ms=max(int((time.monotonic() - started) * 1000), 0),
                status=status,
                attributes=attributes or {},
                release_id=release_id,
            )
        )
    except Exception:
        return None


def _save_evidence_after_done(
    evidence_store: Any | None,
    *,
    request_id: str,
    release_id: str | None,
    kb_id: str | None,
    standalone_query: str,
    query_log: _QueryLogState,
) -> None:
    if evidence_store is None or not query_log.citation_items:
        return None
    source_types = {item.source_type for item in query_log.citation_items}
    if source_types.isdisjoint({"chunk", "table_fact"}):
        return None
    try:
        evidence_store.save(
            request_id=request_id,
            release_id=release_id,
            kb_id=kb_id,
            standalone_query=standalone_query,
            items=[item.model_dump(mode="json") for item in query_log.citation_items],
            answer_text="".join(query_log.answer_parts),
        )
    except Exception:
        return None


def _route_flags(decision: RouteDecision, request: ChatRequest) -> dict[str, Any]:
    flags: dict[str, Any] = {"reason_codes": list(decision.reason_codes)}
    if request.kb_id:
        flags["kb_id"] = request.kb_id
    return flags


async def _run_doc_answer(
    resolution: ContextResolution,
    request: ChatRequest,
    *,
    answer_service: AnswerService | None,
    query_log: _QueryLogState | None = None,
    span_sink: Any | None = None,
    request_id: str = "",
    release_id: str | None = None,
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    span_started, span_start_ts = _start_span()
    try:
        result = answer_service.answer(
            resolution.standalone_query,
            request.kb_id or "",
            company=resolution.entities.get("company"),
        )
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="chat.retrieval",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="chat.retrieval",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "table_fact_hits": result.evidence.table_fact_hits,
            "vector_hits": result.evidence.vector_hits,
            "rerank_hits": len(result.evidence.items) if result.evidence.reranked else 0,
            "refused": result.refused,
        },
        release_id=release_id,
    )
    if query_log is not None:
        query_log.refused = result.refused
    yield _retrieval_event_from_answer(result)
    async for chunk in _stream_text(_wire_answer(result)):
        yield AnswerDeltaEvent(content=chunk)
    citations = [] if result.refused else citation_items_from_evidence(result.evidence.items)
    yield CitationsEvent(items=citations)


async def _run_db_answer(
    query: str,
    *,
    db_service: DbService | None,
    request_id: str = "",
    query_log: _QueryLogState | None = None,
    role: str | None = None,
    span_sink: Any | None = None,
    release_id: str | None = None,
) -> AsyncIterator[BaseModel]:
    if db_service is None:
        raise RuntimeError("db service is not configured")
    span_started, span_start_ts = _start_span()
    try:
        result = db_service.query(query, role=role, request_id=request_id or None)
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="db.query",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="db.query",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "row_count": len(result.rows),
            "warning_count": len(result.warnings),
        },
        release_id=release_id,
    )
    if query_log is not None:
        query_log.db_query_id = str(result.query_meta.get("query_id") or "") or None
        query_log.refused = bool(result.warnings or not result.rows)
    if result.rows:
        yield _table_event_from_db(result)
    async for chunk in _stream_text(_db_answer_text(result)):
        yield AnswerDeltaEvent(content=chunk)
    yield CitationsEvent(items=_db_citations_from_result(result))


async def _run_hybrid_answer(
    resolution: ContextResolution,
    request: ChatRequest,
    *,
    answer_service: AnswerService | None,
    db_service: DbService | None,
    request_id: str = "",
    query_log: _QueryLogState | None = None,
    role: str | None = None,
    span_sink: Any | None = None,
    release_id: str | None = None,
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    if db_service is None:
        raise RuntimeError("db service is not configured")

    span_started, span_start_ts = _start_span()
    try:
        doc_result = answer_service.answer(
            resolution.standalone_query,
            request.kb_id or "",
            company=resolution.entities.get("company"),
        )
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="chat.retrieval",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="chat.retrieval",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "table_fact_hits": doc_result.evidence.table_fact_hits,
            "vector_hits": doc_result.evidence.vector_hits,
            "rerank_hits": len(doc_result.evidence.items) if doc_result.evidence.reranked else 0,
            "refused": doc_result.refused,
        },
        release_id=release_id,
    )

    span_started, span_start_ts = _start_span()
    try:
        db_result = db_service.query(
            resolution.standalone_query,
            role=role,
            request_id=request_id or None,
        )
    except Exception:
        _finish_span(
            span_sink,
            request_id=request_id,
            name="db.query",
            start_ts=span_start_ts,
            started=span_started,
            attributes={"status": "error"},
            release_id=release_id,
            status="error",
        )
        raise
    _finish_span(
        span_sink,
        request_id=request_id,
        name="db.query",
        start_ts=span_start_ts,
        started=span_started,
        attributes={
            "row_count": len(db_result.rows),
            "warning_count": len(db_result.warnings),
        },
        release_id=release_id,
    )
    if query_log is not None:
        query_log.refused = doc_result.refused and bool(db_result.warnings or not db_result.rows)
        query_log.db_query_id = str(db_result.query_meta.get("query_id") or "") or None

    yield _retrieval_event_from_answer(doc_result)
    if db_result.rows:
        yield _table_event_from_db(db_result)

    parts = [_wire_answer(doc_result), _db_answer_text(db_result)]
    async for chunk in _stream_text("\n".join(part for part in parts if part)):
        yield AnswerDeltaEvent(content=chunk)

    citations = (
        [] if doc_result.refused else citation_items_from_evidence(doc_result.evidence.items)
    )
    citations.extend(_db_citations_from_result(db_result))
    yield CitationsEvent(items=citations)


def _retrieval_event_from_answer(result: AnswerResult) -> RetrievalEvent:
    return RetrievalEvent(
        planner="table_fact_first_vector_fallback",
        table_fact_hits=result.evidence.table_fact_hits,
        vector_hits=result.evidence.vector_hits,
        rerank_hits=len(result.evidence.items) if result.evidence.reranked else 0,
    )


def _wire_answer(result: AnswerResult) -> str:
    return _REFUSAL_TEXT if result.refused else result.answer


def _db_answer_text(result: DbResultDTO) -> str:
    if result.missing_fields:
        return f"未包含字段：{'、'.join(result.missing_fields)}。"
    if "db_slot_not_configured" in result.warnings:
        return "数据库连接未配置，暂时无法查询。"
    if "access_denied" in result.warnings:
        return "当前权限不允许执行该查询。"
    if "no_db_slots" in result.warnings:
        return _DB_NO_SLOT_TEXT
    if not result.rows:
        return _DB_NO_ROWS_TEXT
    return f"查到 {len(result.rows)} 条记录。"


def _table_event_from_db(result: DbResultDTO) -> TableEvent:
    return TableEvent(
        columns=result.columns,
        rows=result.rows,
        table_name=str(result.query_meta.get("query_type") or "db_result"),
    )


def _db_citations_from_result(result: DbResultDTO) -> list[CitationItem]:
    if not result.rows:
        return []
    query_type = str(result.query_meta.get("query_type") or "db_result")
    return [
        CitationItem(
            citation_id=f"db:{query_type}:{index}",
            source_type="db_row",
            source_span=f"row:{index}",
            preview_text=_row_preview(result.columns, row),
        )
        for index, row in enumerate(result.rows, start=1)
    ]


def _row_preview(columns: list[str], row: list[Any]) -> str:
    parts = [f"{column}={value}" for column, value in zip(columns, row, strict=False)]
    preview = "; ".join(parts)
    return preview[:240]


async def run_chat(
    request: ChatRequest,
    *,
    answer_service: AnswerService | None = None,
    db_service: DbService | None = None,
    observability_sink: ObservabilitySink | None = None,
    role: str | None = None,
    generator: Any | None = None,
    release_id: str | None = None,
    evidence_store: Any | None = None,
) -> ChatResponse:
    answer_parts: list[str] = []
    citations = []
    table = None
    route = ""
    request_id = ""
    async for event in run_chat_stream(
        request,
        answer_service=answer_service,
        db_service=db_service,
        observability_sink=observability_sink,
        role=role,
        generator=generator,
        release_id=release_id,
        evidence_store=evidence_store,
    ):
        if isinstance(event, AnswerDeltaEvent):
            answer_parts.append(event.content)
        elif isinstance(event, RouteEvent):
            route = event.route
        elif isinstance(event, TableEvent):
            table = event.model_dump(mode="json")
        elif isinstance(event, CitationsEvent):
            citations = event.items
        elif isinstance(event, DoneEvent):
            request_id = event.request_id
    return ChatResponse(
        answer="".join(answer_parts),
        table=table,
        route=route,
        citations=citations,
        request_id=request_id,
    )
