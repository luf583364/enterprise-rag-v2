"""Office task dispatch remains explicit and survives owned history/nonstream delivery."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.conversation.chat_service import chat_response_from_stream, run_chat_stream
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings, get_settings
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.schemas.events import DoneEvent, OfficeSkillRunEventV1, StartEvent
from app.tests.test_office_skill_events import event_payload
from app.tests.test_office_skill_routing import inputs
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


@pytest.mark.anyio
async def test_explicit_office_dispatch_skips_semantic_route_and_reads_context_once(monkeypatch):
    _enable_memory_flags(monkeypatch)
    get_settings.cache_clear()
    values, *_ = inputs()
    envelope = values["envelope"]
    selection = OfficeSkillSelectionV1(pin=values["invocation"].pin)
    request = ChatRequest(
        message=envelope.query_input.raw_query,
        session_id=envelope.conversation_context.conversation_session_id,
        skill_selection=selection,
    )
    calls = []

    async def office_stream(current, trusted, packet, **_):
        calls.append((current, trusted, packet))
        yield StartEvent(
            request_id=trusted.request_context.request_id,
            session_id=current.session_id,
            timestamp="2026-10-22T12:00:00Z",
        )
        yield DoneEvent(request_id=trusted.request_context.request_id, latency_ms=0)

    def forbidden(**_):
        raise AssertionError("explicit office selection must not invoke semantic planning")

    events = [
        event
        async for event in run_chat_stream(
            request,
            query_envelope=envelope,
            office_skill_chat=SimpleNamespace(stream=office_stream),
            route_plan_service=SimpleNamespace(plan=forbidden),
        )
    ]
    assert len(calls) == 1
    assert calls[0][2].query_plan.history_scope == "none"
    assert [event.type.value for event in events] == ["start", "done"]
    get_settings.cache_clear()


def test_owned_memory_and_buffered_response_keep_the_same_task_identity(tmp_path, monkeypatch):
    _enable_memory_flags(monkeypatch)
    sessions = _service(tmp_path)
    sessions.create_session(session_type="dialogue", title="Office", session_id="owner-session")
    memory = ServerMemoryService(
        sessions, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="合成任务",
            session_id="owner-session",
            client_correlation_id="office-correlation",
            expected_session_revision=0,
        )
    )
    event = OfficeSkillRunEventV1(**event_payload())

    async def source():
        yield StartEvent(
            request_id=event.request_id,
            session_id=event.session_id,
            timestamp="2026-10-22T12:00:00Z",
        )
        yield event
        yield DoneEvent(request_id=event.request_id, latency_ms=0)

    async def consume():
        return await chat_response_from_stream(
            memory.wrap_stream(source(), prepared, retrieval_progress_text="检索中")
        )

    response = asyncio.run(consume())
    assert response.office_skill_run == event
    restored = sessions.list_messages("owner-session")[-1]
    assert restored.structured_result["office_skill_run"] == event.model_dump(mode="json")
    assert restored.structured_result["version"] == "message-structured-result.v1"
    # The HTTP history projection must accept the same persisted event; merely
    # reading the store missed the real employee refresh 500 regression.
    from app.api.sessions import _to_message_dto

    public = _to_message_dto(restored).model_dump(mode="json")
    assert public["structured_result"]["office_skill_run"] == event.model_dump(mode="json")
