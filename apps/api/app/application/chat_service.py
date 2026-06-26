"""Chat orchestrator for the P1 event-contract scaffold.

The real doc/db/hybrid routing and grounded generation land in later phases.
This module proves that both streaming and non-streaming chat use one event
sequence, so frontend and regression work can bind to the frozen SSE contract
without inventing business semantics.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone

from pydantic import BaseModel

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


def _to_context_event(resolution: ContextResolution) -> ContextEvent:
    return ContextEvent(
        dialogue_act=resolution.dialogue_act,
        standalone_query=resolution.standalone_query,
        inherits_previous_turn=resolution.inherited_context is not None,
    )


async def _generate_reply(resolution: ContextResolution) -> AsyncIterator[str]:
    """P1 placeholder: only proves chunked delivery over the frozen contract."""

    stub = (
        f"[P1 placeholder] dialogue_act={resolution.dialogue_act}; "
        f"standalone_query={resolution.standalone_query}"
    )
    for start in range(0, len(stub), 18):
        yield stub[start : start + 18]


async def run_chat_stream(request: ChatRequest) -> AsyncIterator[BaseModel]:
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

        route = "clarify" if resolution.dialogue_act == "clarify" else "chat"
        yield RouteEvent(route=route, reason=f"P1 stub: dialogue_act={resolution.dialogue_act}")

        if route == "clarify":
            yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
        else:
            yield RetrievalEvent(planner="p1_stub", table_fact_hits=0, vector_hits=0, rerank_hits=0)
            async for chunk in _generate_reply(resolution):
                yield AnswerDeltaEvent(content=chunk)
            yield CitationsEvent(items=[])
    except Exception as exc:  # pragma: no cover - exact failure source varies by later phases
        yield ErrorEvent(code="chat_pipeline_error", message=str(exc))

    yield DoneEvent(request_id=request_id, latency_ms=int((time.monotonic() - started) * 1000))


async def run_chat(request: ChatRequest) -> ChatResponse:
    answer_parts: list[str] = []
    citations = []
    route = ""
    request_id = ""
    async for event in run_chat_stream(request):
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
