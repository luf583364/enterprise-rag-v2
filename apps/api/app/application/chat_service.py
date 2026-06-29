"""Chat orchestrator for the frozen event contract.

P3 wires two-stage routing into the chat stream. Domain routing, retrieval, and
DB query semantics stay in their own modules; this layer only coordinates the
event sequence and maps internal results to public DTOs.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from app.api.citations import citation_items_from_evidence
from app.application.answer_service import AnswerResult, AnswerService
from app.application.db_service import DbService
from app.domain.context.models import ContextResolution
from app.domain.context.resolver import resolve_context
from app.domain.db.models import DbResultDTO
from app.domain.db.slots import extract_slots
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


async def _generate_reply(resolution: ContextResolution) -> AsyncIterator[str]:
    """P1 placeholder for non-document and non-DB chat."""

    stub = (
        f"[P1 placeholder] dialogue_act={resolution.dialogue_act}; "
        f"standalone_query={resolution.standalone_query}"
    )
    for start in range(0, len(stub), 18):
        yield stub[start : start + 18]


async def _stream_text(text: str, *, chunk_size: int = 64) -> AsyncIterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


async def run_chat_stream(
    request: ChatRequest,
    *,
    answer_service: AnswerService | None = None,
    db_service: DbService | None = None,
) -> AsyncIterator[BaseModel]:
    request_id = str(uuid.uuid4())
    started = time.monotonic()
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    try:
        resolution = resolve_context(request.message, request.history)
        yield _to_context_event(resolution)

        slots = extract_slots(resolution.standalone_query)
        decision = decide_route(
            resolution.standalone_query,
            kb_id=request.kb_id,
            slots=slots,
            dialogue_act=resolution.dialogue_act,
        )
        yield RouteEvent(
            route=decision.route,
            reason=";".join(decision.reason_codes),
            flags=_route_flags(decision, request),
        )

        if decision.route == "clarify":
            yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
        elif decision.route == "doc":
            async for event in _run_doc_answer(resolution, request, answer_service=answer_service):
                yield event
        elif decision.route == "db":
            async for event in _run_db_answer(resolution.standalone_query, db_service=db_service):
                yield event
        elif decision.route == "hybrid":
            async for event in _run_hybrid_answer(
                resolution,
                request,
                answer_service=answer_service,
                db_service=db_service,
            ):
                yield event
        else:
            yield RetrievalEvent(planner="p1_stub", table_fact_hits=0, vector_hits=0, rerank_hits=0)
            async for chunk in _generate_reply(resolution):
                yield AnswerDeltaEvent(content=chunk)
            yield CitationsEvent(items=[])
    except Exception as exc:  # pragma: no cover - exact failure source varies by phase
        yield ErrorEvent(code="chat_pipeline_error", message=str(exc))

    yield DoneEvent(request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000))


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
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    result = answer_service.answer(
        resolution.standalone_query,
        request.kb_id or "",
        company=resolution.entities.get("company"),
    )
    yield _retrieval_event_from_answer(result)
    async for chunk in _stream_text(_wire_answer(result)):
        yield AnswerDeltaEvent(content=chunk)
    citations = [] if result.refused else citation_items_from_evidence(result.evidence.items)
    yield CitationsEvent(items=citations)


async def _run_db_answer(query: str, *, db_service: DbService | None) -> AsyncIterator[BaseModel]:
    if db_service is None:
        raise RuntimeError("db service is not configured")
    result = db_service.query(query)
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
) -> AsyncIterator[BaseModel]:
    if answer_service is None:
        raise RuntimeError("answer service is not configured")
    if db_service is None:
        raise RuntimeError("db service is not configured")

    doc_result = answer_service.answer(
        resolution.standalone_query,
        request.kb_id or "",
        company=resolution.entities.get("company"),
    )
    db_result = db_service.query(resolution.standalone_query)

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
) -> ChatResponse:
    answer_parts: list[str] = []
    citations = []
    table = None
    route = ""
    request_id = ""
    async for event in run_chat_stream(
        request, answer_service=answer_service, db_service=db_service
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
