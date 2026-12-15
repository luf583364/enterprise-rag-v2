"""SSE transport for chat events. Wraps an async event stream into a
StreamingResponse using the already-frozen `app.schemas.events.sse()`
serializer, and enforces the wire invariants at the transport layer as a
final defensive check (iron law #2: guards stack, the event sequence itself
stays the single source of truth — see app.application.conversation.chat_service for where
the sequence is actually produced)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import anyio
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    DeliveryChunkEvent,
    DoneEvent,
    ErrorEvent,
    OfficeSkillRunEventV1,
    StartEvent,
    sse,
)


async def _with_initial_start(
    events: AsyncIterator[BaseModel], initial_start: StartEvent
) -> AsyncIterator[BaseModel]:
    """Flush request acceptance before lazy routing and suppress its later duplicate."""

    try:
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
    finally:
        close = getattr(events, "aclose", None)
        if close is not None:
            with anyio.CancelScope(shield=True):
                await close()


async def _enforce_and_serialize(events: AsyncIterator[BaseModel]) -> AsyncIterator[str]:
    seen_error = False
    seen_done = False
    try:
        async for event in events:
            if seen_done:
                raise RuntimeError("SSE invariant violated: event emitted after done")
            if seen_error and isinstance(
                event,
                (AnswerDeltaEvent, AnswerViewEvent, DeliveryChunkEvent, OfficeSkillRunEventV1),
            ):
                raise RuntimeError(
                    f"SSE invariant violated: {event.type.value} emitted after error"
                )
            if isinstance(event, ErrorEvent):
                seen_error = True
            if isinstance(event, DoneEvent):
                seen_done = True
            if isinstance(event, AnswerDeltaEvent):
                # All profiles and persisted replays share this wire boundary.
                # Framing changes neither the permitted text nor its ordering.
                for chunk in answer_delta_chunks(event.content):
                    yield sse(event.model_copy(update={"content": chunk}))
                    await anyio.lowlevel.checkpoint()
            else:
                yield sse(event)
                if isinstance(event, DeliveryChunkEvent):
                    await anyio.lowlevel.checkpoint()
    finally:
        close = getattr(events, "aclose", None)
        if close is not None:
            with anyio.CancelScope(shield=True):
                await close()


def answer_delta_chunks(text: str, *, max_chars: int = 64) -> tuple[str, ...]:
    """Split permitted Delivery text losslessly into bounded paragraph frames."""
    if max_chars < 1:
        raise ValueError("answer delta size must be positive")
    if not text:
        return (text,)
    chunks: list[str] = []
    for paragraph in text.splitlines(keepends=True):
        while len(paragraph) > max_chars:
            chunks.append(paragraph[:max_chars])
            paragraph = paragraph[max_chars:]
        if paragraph:
            chunks.append(paragraph)
    return tuple(chunks) or (text,)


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
