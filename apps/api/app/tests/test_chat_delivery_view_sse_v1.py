from __future__ import annotations

import asyncio

import pytest

from app.application.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
)
from app.application.chat_service import chat_response_from_stream
from app.application.delivery_view_stream_v1 import (
    DeliveryViewCollectorV1,
    DeliveryViewConflict,
)
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    DoneEvent,
    StartEvent,
)
from app.tests.test_delivery_planner_v1 import _delivery_case


def _view():
    _, snapshot, output, catalog, _, result = _delivery_case("db")
    return DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )


def test_answer_view_is_published_once_after_legacy_text_and_before_done() -> None:
    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id)

    async def legacy_events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-1",
            timestamp="2026-07-27T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible legacy answer")
        yield DoneEvent(request_id=view.request_id, latency_ms=9)
        collector.accept(view)
        collector.accept(view)

    async def collect():
        return [event async for event in collector.wrap_stream(legacy_events())]

    events = asyncio.run(collect())

    assert [event.type.value for event in events] == [
        "start",
        "answer_delta",
        "answer_view",
        "done",
    ]
    assert isinstance(events[-2], AnswerViewEvent)
    assert events[-2].view_model == view


def test_legacy_non_stream_response_ignores_answer_view_and_keeps_text() -> None:
    view = _view()

    async def events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-1",
            timestamp="2026-07-27T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible legacy answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=9)

    response = asyncio.run(chat_response_from_stream(events()))

    assert response.answer == "compatible legacy answer"
    assert response.request_id == view.request_id


def test_conflicting_view_models_fail_closed_inside_request_boundary() -> None:
    view = _view()
    collector = DeliveryViewCollectorV1(view.request_id)
    collector.accept(view)

    with pytest.raises(DeliveryViewConflict, match="conflicting"):
        collector.accept(view.model_copy(update={"content_hash": "f" * 64}))

    async def completed_stream():
        yield DoneEvent(request_id=view.request_id, latency_ms=9)

    async def consume():
        return [event async for event in collector.wrap_stream(completed_stream())]

    with pytest.raises(DeliveryViewConflict, match="conflicting"):
        asyncio.run(consume())
