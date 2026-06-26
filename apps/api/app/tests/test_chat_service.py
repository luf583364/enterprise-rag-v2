import asyncio

from app.application.chat_service import run_chat, run_chat_stream
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    RouteEvent,
    StartEvent,
)


def _collect(request: ChatRequest) -> list:
    async def _run():
        return [event async for event in run_chat_stream(request)]

    return asyncio.run(_run())


def test_stream_event_order_start_first_done_last():
    events = _collect(ChatRequest(message="新创碳谷生产什么型号的碳纤维？", stream=True))

    assert isinstance(events[0], StartEvent)
    assert isinstance(events[-1], DoneEvent)
    assert isinstance(events[1], ContextEvent)
    assert isinstance(events[2], RouteEvent)
    assert events[2].route == "chat"
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)
    assert any(isinstance(e, CitationsEvent) for e in events)


def test_clarify_route_skips_citations():
    events = _collect(ChatRequest(message="型号", stream=True))

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "clarify"
    assert not any(isinstance(e, CitationsEvent) for e in events)
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)


def test_non_stream_buffers_same_orchestration():
    request = ChatRequest(message="新创碳谷生产什么型号的碳纤维？", stream=False)
    response = asyncio.run(run_chat(request))

    assert response.route == "chat"
    assert response.answer  # joined from the same answer_delta chunks
    assert response.request_id
