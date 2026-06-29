import asyncio

from app.application.chat_service import run_chat, run_chat_stream
from app.schemas.chat import ChatRequest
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


def _collect(request: ChatRequest) -> list:
    async def _run():
        return [event async for event in run_chat_stream(request)]

    return asyncio.run(_run())


def test_stream_event_order_start_first_done_last():
    events = _collect(ChatRequest(message="complete question", stream=True))

    assert isinstance(events[0], StartEvent)
    assert isinstance(events[-1], DoneEvent)
    assert isinstance(events[1], ContextEvent)
    assert isinstance(events[2], RouteEvent)
    assert events[2].route == "chat"
    assert any(isinstance(e, RetrievalEvent) for e in events)
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)
    assert any(isinstance(e, CitationsEvent) for e in events)


def test_stream_answer_is_chunked_before_citations():
    events = _collect(ChatRequest(message="complete question", stream=True))

    delta_indexes = [i for i, event in enumerate(events) if isinstance(event, AnswerDeltaEvent)]
    citation_index = next(i for i, event in enumerate(events) if isinstance(event, CitationsEvent))

    assert len(delta_indexes) > 1
    assert max(delta_indexes) < citation_index


def test_clarify_route_skips_citations():
    events = _collect(ChatRequest(message="x", stream=True))

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "clarify"
    assert not any(isinstance(e, CitationsEvent) for e in events)
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)


def test_greeting_routes_to_chat():
    events = _collect(ChatRequest(message="你好", stream=True))

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "chat"
    assert any(isinstance(e, CitationsEvent) for e in events)


def test_non_stream_buffers_same_orchestration():
    request = ChatRequest(message="complete question", stream=False)
    response = asyncio.run(run_chat(request))

    assert response.route == "chat"
    assert response.answer
    assert response.request_id


def test_stream_error_event_is_followed_by_done(monkeypatch):
    async def fail_generation(_resolution):
        raise RuntimeError("forced failure")
        yield ""  # pragma: no cover

    monkeypatch.setattr("app.application.chat_service._generate_reply", fail_generation)
    events = _collect(ChatRequest(message="complete question", stream=True))

    error_index = next(i for i, event in enumerate(events) if isinstance(event, ErrorEvent))
    assert isinstance(events[-1], DoneEvent)
    assert not any(isinstance(event, AnswerDeltaEvent) for event in events[error_index + 1 :])
