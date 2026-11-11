"""Wire framing applies to every permitted answer without exposing model drafts."""

import asyncio
import json

import pytest

from app.application.delivery.sse import (
    _enforce_and_serialize,
    _with_initial_start,
    answer_delta_chunks,
)
from app.schemas.events import AnswerDeltaEvent, DoneEvent, ErrorEvent, StartEvent


@pytest.mark.parametrize("text", ["", "合成答案\r\n第二段\n", "已核验内容" * 300])
def test_delivery_frame_split_is_lossless_and_bounded(text):
    chunks = answer_delta_chunks(text)
    assert "".join(chunks) == text
    assert all(len(chunk) <= 64 for chunk in chunks)


def test_wire_delivers_bounded_frames_only_after_the_existing_verification_boundary():
    async def check():
        verified = asyncio.Event()

        async def source():
            yield StartEvent(request_id="request-1", session_id="session-1", timestamp="now")
            await verified.wait()
            yield AnswerDeltaEvent(content="已核验内容" * 300)
            yield DoneEvent(request_id="request-1", latency_ms=1)

        wire = _enforce_and_serialize(source())
        assert (await anext(wire)).startswith("event: start")
        pending = asyncio.create_task(anext(wire))
        await asyncio.sleep(0)
        assert not pending.done()
        verified.set()
        frames = [await pending, *[frame async for frame in wire]]
        payloads = [json.loads(frame.split("data: ", 1)[1]) for frame in frames]
        assert payloads[-1]["type"] == "done"
        text_frames = [item["content"] for item in payloads if item["type"] == "answer_delta"]
        assert len(text_frames) > 1
        assert "".join(text_frames) == "已核验内容" * 300

    asyncio.run(check())


def test_wire_keeps_error_guard_when_an_upstream_profile_emits_a_full_answer():
    async def source():
        yield ErrorEvent(code="synthetic", message="synthetic failure")
        yield AnswerDeltaEvent(content="must not reach the client" * 100)

    async def check():
        wire = _enforce_and_serialize(source())
        assert (await anext(wire)).startswith("event: error")
        with pytest.raises(RuntimeError, match="after error"):
            await anext(wire)

    asyncio.run(check())


@pytest.mark.parametrize("initial_start", [False, True])
def test_wire_close_does_not_emit_remaining_answer_or_done(initial_start):
    async def check():
        closed = []

        async def source():
            try:
                yield AnswerDeltaEvent(content="permitted" * 200)
                yield DoneEvent(request_id="request-1", latency_ms=1)
            finally:
                closed.append(True)

        events = source()
        if initial_start:
            events = _with_initial_start(
                events,
                StartEvent(request_id="request-1", session_id="session-1", timestamp="now"),
            )
        wire = _enforce_and_serialize(events)
        if initial_start:
            assert (await anext(wire)).startswith("event: start")
        assert (await anext(wire)).startswith("event: answer_delta")
        await wire.aclose()
        assert closed == [True]
        with pytest.raises(StopAsyncIteration):
            await anext(wire)

    asyncio.run(check())
