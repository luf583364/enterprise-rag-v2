import asyncio

import pytest

from app.application.delivery.sse import _with_initial_start
from app.schemas.events import DoneEvent, StartEvent


def _start(request_id: str = "request-1") -> StartEvent:
    return StartEvent(
        request_id=request_id,
        session_id="session-1",
        timestamp="2026-09-21T00:00:00+00:00",
    )


def test_initial_start_is_immediate_and_later_source_start_is_suppressed() -> None:
    source_entered = False

    async def source():
        nonlocal source_entered
        source_entered = True
        yield _start()
        yield DoneEvent(request_id="request-1", latency_ms=1)

    async def collect():
        stream = _with_initial_start(source(), _start())
        first = await anext(stream)
        assert source_entered is False
        remaining = [event async for event in stream]
        return first, remaining

    first, remaining = asyncio.run(collect())

    assert isinstance(first, StartEvent)
    assert [type(event) for event in remaining] == [DoneEvent]


def test_initial_start_rejects_source_identity_drift() -> None:
    async def source():
        yield _start("different-request")

    async def collect():
        return [event async for event in _with_initial_start(source(), _start())]

    with pytest.raises(RuntimeError, match="start identity changed"):
        asyncio.run(collect())
