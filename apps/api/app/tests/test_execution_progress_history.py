import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import sessions as sessions_api
from app.api.sessions import _to_message_dto
from app.application.access.conversation_knowledge_access import ConversationKnowledgeAccess
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.domain.agent_run.task_progress_v2 import ExecutionOperationProgressV2
from app.domain.context.session_store import IdempotencyConflict, SessionTurnStateConflict
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    ErrorEvent,
    StartEvent,
    TaskProgressEvent,
)
from app.tests.test_bounded_query_delivery import governed_view
from app.tests.test_server_memory_primary import _enable_memory_flags, _principal, _service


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
        progress["operations"][0].update(
            actor="rag",
            parent_operation_id="op-fedcba9876543210",
            tool_name="search_enterprise_knowledge",
        )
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


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor", "supervisor"),
        ("actor", "sales"),
        ("actor", "logistics"),
        ("actor", "rag"),
        ("parent_operation_id", "op-fedcba9876543210"),
        ("tool_name", "a"),
        ("tool_name", "z" + "_" * 63),
    ],
)
def test_operation_fields_are_independently_optional(field, value):
    operation = ExecutionOperationProgressV2.model_validate(
        snapshot()["operations"][0] | {field: value}
    )
    assert getattr(operation, field) == value


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor", "assistant"),
        ("actor", "Sales"),
        ("parent_operation_id", "op-0123456789abcde"),
        ("parent_operation_id", "op-0123456789abcdeF"),
        ("parent_operation_id", "step-0123456789abcdef"),
        ("tool_name", ""),
        ("tool_name", "9query"),
        ("tool_name", "Query"),
        ("tool_name", "sales.query"),
        ("tool_name", "query sales"),
        ("tool_name", "a" * 65),
    ],
)
def test_operation_rejects_invalid_runtime_metadata(field, value):
    with pytest.raises(ValidationError) as error:
        ExecutionOperationProgressV2.model_validate(snapshot()["operations"][0] | {field: value})
    assert error.value.errors()[0]["loc"] == (field,)
    assert error.value.errors()[0]["type"] in {"literal_error", "string_pattern_mismatch"}


@pytest.mark.parametrize(
    "version", ["message-structured-result.v1", "message-structured-result.v2"]
)
@pytest.mark.parametrize(
    "metadata",
    [
        {},
        dict(
            actor="rag",
            parent_operation_id="op-fedcba9876543210",
            tool_name="search_enterprise_knowledge",
        ),
    ],
    ids=["legacy", "child"],
)
def test_history_reads_old_and_new_operations_under_current_access(
    tmp_path, monkeypatch, version, metadata
):
    _enable_memory_flags(monkeypatch)
    monkeypatch.setenv("FF_V2_CHAT_API", "true")
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_V2", "true")
    monkeypatch.setenv("FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE", "enforce")
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="History", session_id="session-1")
    progress = snapshot()
    progress["operations"][0].update(metadata)
    envelope = {"version": version, "execution_progress": progress}
    if version == "message-structured-result.v2":
        view = governed_view()
        envelope["answer_view_model"] = view.model_dump(mode="json")
        progress["request_id"] = view.request_id
    service.append_message(
        "session-1",
        role="assistant",
        content="Verified answer",
        request_id=progress["request_id"],
        citations=[{"file_id": "file-a"}],
        structured_result=envelope,
    )

    app = FastAPI()
    app.include_router(sessions_api.router)
    app.dependency_overrides[sessions_api.get_container] = lambda: SimpleNamespace(
        session_message_store=service._store
    )
    principal = _principal("actor-a")
    app.dependency_overrides[sessions_api.resolve_session_principal] = lambda: principal
    readable = {"file-a"}
    monkeypatch.setattr(sessions_api, "get_identity_service", lambda _: None)
    monkeypatch.setattr(
        sessions_api,
        "current_conversation_knowledge_access",
        lambda *args, **kwargs: ConversationKnowledgeAccess(readable.intersection),
    )
    path = "/api/sessions/session-1/messages"
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200
        (message,) = response.json()
        persisted = message["structured_result"]["execution_progress"]
        assert persisted["request_id"] == message["request_id"] == progress["request_id"]
        (child,) = persisted["operations"]
        assert child["label"] == "Read source"
        for field in ("actor", "parent_operation_id", "tool_name"):
            assert child.get(field) == metadata.get(field)
        principal = _principal("rag")
        assert client.get(path).status_code == 404
        principal = _principal("actor-a")
        readable.clear()
        denied = client.get(path)
        assert denied.status_code == 200
        assert [m["structured_result"] for m in denied.json()] == [None]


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
