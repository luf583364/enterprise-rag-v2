import asyncio

import pytest

from app.api.sessions import _to_message_dto
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.domain.context.session_store import IdempotencyConflict, SessionTurnStateConflict
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    ErrorEvent,
    StartEvent,
    TaskProgressEvent,
)
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


def snapshot(status="completed", sequence=2):
    return dict(
        schema_version="execution-task-progress.v2",
        request_id="request-1",
        agent_run_id="run-1",
        sequence=sequence,
        plan_revision=0,
        phase="execution",
        status=status,
        nodes=[],
        started_at="2026-11-02T00:00:00Z",
        elapsed_ms=1234,
        operations=[
            dict(
                operation_id="op-0123456789abcdef",
                ordinal=1,
                kind="read",
                label="Read source",
                status="completed" if status == "completed" else status,
                detail="Paragraphs 1–4",
                elapsed_ms=1234,
            )
        ],
    )


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
@pytest.mark.parametrize("omitted", [None, 17])
def test_process_snapshot_survives_success_failure_and_cancel_without_failed_assistant_facts(
    tmp_path, monkeypatch, status, omitted
):
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="process", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="Read and verify",
            session_id="session-1",
            client_correlation_id="process",
            expected_session_revision=0,
        )
    )
    progress = snapshot(status)
    if omitted is not None:
        progress["omitted_operation_count"] = omitted
    event = TaskProgressEvent(progress=progress)

    async def source():
        yield StartEvent(request_id="request-1", session_id="session-1", timestamp="now")
        yield event
        if status == "completed":
            yield AnswerDeltaEvent(content="Verified answer")
            yield DoneEvent(request_id="request-1", latency_ms=1234)
        else:
            yield ErrorEvent(code="interrupted", message="Stopped")

    async def collect():
        return [
            item
            async for item in memory.wrap_stream(
                source(), prepared, retrieval_progress_text="progress"
            )
        ]

    asyncio.run(collect())
    reopened = _service(tmp_path)
    messages = reopened.list_messages("session-1")
    assert len(messages) == (2 if status == "completed" else 1)
    dto = _to_message_dto(messages[-1])
    assert dto.structured_result.execution_progress == event.progress
    assert dto.request_id == "request-1"
    if status != "completed":
        assert [(m.role, m.content) for m in reopened.context_history("session-1")] == [
            ("user", "Read and verify")
        ]


@pytest.mark.parametrize("wrapped", [True, False])
def test_late_cancel_progress_updates_only_same_failed_turn_and_preserves_request_metadata(
    tmp_path, wrapped
):
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="process", session_id="session-1")
    metadata = {"_request_binding_digest": "a" * 64}
    if wrapped:
        metadata.update(version="message-structured-result.v1", blocks=[])
    service.begin_turn(
        "session-1",
        correlation_id="process",
        role="user",
        content="Requirements",
        expected_revision=0,
        lease_seconds=300,
        structured_result=metadata,
    )
    service.fail_turn(
        "session-1",
        correlation_id="process",
        error_code="disconnect",
        execution_progress=snapshot("running", 1),
    )
    service.fail_turn(
        "session-1",
        correlation_id="process",
        error_code="cancelled",
        execution_progress=snapshot("cancelled", 2),
    )
    service.fail_turn(
        "session-1",
        correlation_id="process",
        error_code="late",
        execution_progress=snapshot("running", 3),
    )
    stored = _service(tmp_path).list_messages("session-1")[0]
    assert stored.structured_result["execution_progress"]["status"] == "cancelled"
    assert stored.structured_result["_request_binding_digest"] == "a" * 64
    foreign = snapshot("cancelled", 4) | {"agent_run_id": "foreign"}
    with pytest.raises(SessionTurnStateConflict, match="identity changed"):
        service.fail_turn(
            "session-1", correlation_id="process", error_code="foreign", execution_progress=foreign
        )
    with pytest.raises(IdempotencyConflict):
        service.begin_turn(
            "session-1",
            correlation_id="process",
            role="user",
            content="Requirements",
            expected_revision=1,
            lease_seconds=300,
            structured_result={**metadata, "_request_binding_digest": "b" * 64},
        )
    retry = service.begin_turn(
        "session-1",
        correlation_id="process",
        role="user",
        content="Requirements",
        expected_revision=1,
        lease_seconds=300,
        structured_result=metadata,
    )
    assert retry.idempotent_retry
    assert retry.user_message.request_id is None
    assert "execution_progress" not in retry.user_message.structured_result
