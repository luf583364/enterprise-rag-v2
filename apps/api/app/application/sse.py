"""SSE transport for chat events. Wraps an async event stream into a
StreamingResponse using the already-frozen `app.schemas.events.sse()`
serializer, and enforces the wire invariants at the transport layer as a
final defensive check (iron law #2: guards stack, the event sequence itself
stays the single source of truth — see app.application.chat_service for where
the sequence is actually produced)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    DoneEvent,
    ErrorEvent,
    StartEvent,
    sse,
)


async def _with_initial_start(
    events: AsyncIterator[BaseModel], initial_start: StartEvent
) -> AsyncIterator[BaseModel]:
    """Flush request acceptance before lazy routing and suppress its later duplicate."""

    yield initial_start
    source_start_seen = False
    async for event in events:
        if isinstance(event, StartEvent):
            if source_start_seen:
                raise RuntimeError("SSE invariant violated: duplicate start event")
            source_start_seen = True
            if (
                event.request_id != initial_start.request_id
                or event.session_id != initial_start.session_id
            ):
                raise RuntimeError("SSE invariant violated: start identity changed")
            continue
        yield event


async def _enforce_and_serialize(events: AsyncIterator[BaseModel]) -> AsyncIterator[str]:
    seen_error = False
    seen_done = False
    async for event in events:
        if seen_done:
            raise RuntimeError("SSE invariant violated: event emitted after done")
        if seen_error and isinstance(event, (AnswerDeltaEvent, AnswerViewEvent)):
            raise RuntimeError(f"SSE invariant violated: {event.type.value} emitted after error")
        if isinstance(event, ErrorEvent):
            seen_error = True
        if isinstance(event, DoneEvent):
            seen_done = True
        yield sse(event)


def chat_event_stream(
    events: AsyncIterator[BaseModel], *, initial_start: StartEvent | None = None
) -> StreamingResponse:
    if initial_start is not None:
        events = _with_initial_start(events, initial_start)
    return StreamingResponse(
        _enforce_and_serialize(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
