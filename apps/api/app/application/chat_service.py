"""Chat orchestrator (P1 scaffold).

Consumes the request, resolves Context Resolution, and stubs the route
decision to "chat" / "clarify" — P3 owns real doc/db/hybrid routing (see
docs/migration/execution_plan.md). `_generate_reply` is a placeholder so the
event contract and Context Resolution layer are provable end-to-end before
retrieval/generation exist; swap it for the real grounded/LLM path in P2/P3
without touching the event contract itself (iron law #10).

`run_chat` (non-stream) is NOT a second hand-rolled code path — it just
buffers `run_chat_stream` (fix package 六: single contract, eliminates the V1
F5 dual stream/non-stream divergence).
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
    """P1 placeholder — no LLM wired yet (no provider/prompt decision has been
    made for V2). Only proves chunked delivery over the frozen event contract."""
    stub = f"[P1占位回复] 已识别为 {resolution.dialogue_act}，规范化问题：{resolution.standalone_query}"
    for chunk in stub.split("，"):
        yield chunk


async def run_chat_stream(request: ChatRequest) -> AsyncIterator[BaseModel]:
    request_id = str(uuid.uuid4())
    started = time.monotonic()
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    resolution = resolve_context(request.message, request.history)
    yield _to_context_event(resolution)

    route = "clarify" if resolution.dialogue_act == "clarify" else "chat"
    yield RouteEvent(route=route, reason=f"P1 stub: dialogue_act={resolution.dialogue_act}")

    if route == "clarify":
        yield AnswerDeltaEvent(content="需要更多信息才能回答，请补充你想追问的对象。")
    else:
        async for chunk in _generate_reply(resolution):
            yield AnswerDeltaEvent(content=chunk)
        yield CitationsEvent(items=[])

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
    return ChatResponse(answer="".join(answer_parts), route=route, citations=citations, request_id=request_id)
