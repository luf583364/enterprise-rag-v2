"""Chat orchestrator for the frozen event contract.

P3 wires the document RAG answer chain into the existing P1 SSE sequence. DB /
hybrid routing still lands later; when no kb_id is supplied we keep the P1 chat
stub so existing clients and tests have a stable fallback.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from pydantic import BaseModel

from app.api.citations import citation_items_from_evidence
from app.application.answer_service import AnswerResult, AnswerService
from app.domain.context.models import ContextResolution
from app.domain.context.resolver import resolve_context
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)

_REFUSAL_TEXT = "未在知识库中找到相关信息。"


def _to_context_event(resolution: ContextResolution) -> ContextEvent:
    return ContextEvent(
        dialogue_act=resolution.dialogue_act,
        standalone_query=resolution.standalone_query,
        inherits_previous_turn=resolution.inherited_context is not None,
    )


async def _generate_reply(resolution: ContextResolution) -> AsyncIterator[str]:
    """P1 placeholder for non-document chat."""

    stub = (
        f"[P1 placeholder] dialogue_act={resolution.dialogue_act}; "
        f"standalone_query={resolution.standalone_query}"
    )
    for start in range(0, len(stub), 18):
        yield stub[start : start + 18]


async def _stream_text(text: str, *, chunk_size: int = 64) -> AsyncIterator[str]:
    for start in range(0, len(text), chunk_size):
        yield text[start : start + chunk_size]


def _is_doc_route(request: ChatRequest, resolution: ContextResolution) -> bool:
    return bool(request.kb_id) and resolution.dialogue_act != "clarify"


async def run_chat_stream(
    request: ChatRequest, *, answer_service: AnswerService | None = None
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

        route = (
            "doc"
            if _is_doc_route(request, resolution)
            else ("clarify" if resolution.dialogue_act == "clarify" else "chat")
        )
        yield RouteEvent(
            route=route,
            reason=f"dialogue_act={resolution.dialogue_act}",
            flags={"kb_id": request.kb_id} if request.kb_id else {},
        )

        if route == "clarify":
            yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
        elif route == "doc":
            if answer_service is None:
                raise RuntimeError("answer service is not configured")
            result = answer_service.answer(
                resolution.standalone_query,
                request.kb_id or "",
                company=resolution.entities.get("company"),
            )
            yield RetrievalEvent(
                planner="table_fact_first_vector_fallback",
                table_fact_hits=result.evidence.table_fact_hits,
                vector_hits=result.evidence.vector_hits,
                rerank_hits=len(result.evidence.items) if result.evidence.reranked else 0,
            )
            async for chunk in _stream_text(_wire_answer(result)):
                yield AnswerDeltaEvent(content=chunk)
            citations = (
                [] if result.refused else citation_items_from_evidence(result.evidence.items)
            )
            yield CitationsEvent(items=citations)
        else:
            yield RetrievalEvent(planner="p1_stub", table_fact_hits=0, vector_hits=0, rerank_hits=0)
            async for chunk in _generate_reply(resolution):
                yield AnswerDeltaEvent(content=chunk)
            yield CitationsEvent(items=[])
    except Exception as exc:  # pragma: no cover - exact failure source varies by phase
        yield ErrorEvent(code="chat_pipeline_error", message=str(exc))

    yield DoneEvent(request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000))


def _wire_answer(result: AnswerResult) -> str:
    return _REFUSAL_TEXT if result.refused else result.answer


async def run_chat(
    request: ChatRequest, *, answer_service: AnswerService | None = None
) -> ChatResponse:
    answer_parts: list[str] = []
    citations = []
    route = ""
    request_id = ""
    async for event in run_chat_stream(request, answer_service=answer_service):
        if isinstance(event, AnswerDeltaEvent):
            answer_parts.append(event.content)
        elif isinstance(event, RouteEvent):
            route = event.route
        elif isinstance(event, CitationsEvent):
            citations = event.items
        elif isinstance(event, DoneEvent):
            request_id = event.request_id
    return ChatResponse(
        answer="".join(answer_parts),
        route=route,
        citations=citations,
        request_id=request_id,
    )
