import asyncio

import pytest
from pydantic import ValidationError

from app.api.sessions import _to_message_dto
from app.application.orchestration.bounded_agent_online import CURRENT_RUN
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AgentFilesEvent,
    AnswerDeltaEvent,
    AnswerViewEvent,
    DoneEvent,
    StartEvent,
)
from app.tests.test_attachment_document_template import document_result
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


def manifest():
    return dict(
        run_id="run-1",
        session_id="session-1",
        files=[
            dict(
                artifact_id="file-1",
                filename="actions.xlsx",
                sha256="a" * 64,
                url="/api/chat/agent-runs/run-1/files/file-1",
            )
        ],
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/file",
        "/api/chat/agent-runs/other/files/file-1",
        "/api/chat/agent-runs/run-1/files/file-1?token=secret",
        "/api/chat/agent-runs/run-1/files/../file-1",
    ],
)
def test_agent_file_rejects_unbound_download_path(url):
    data = manifest()
    data["files"][0]["url"] = url
    with pytest.raises(ValidationError):
        AgentFilesEvent(**data)


@pytest.mark.parametrize("view", [False, True])
def test_agent_files_survive_real_memory_persistence_and_dto_reload(tmp_path, monkeypatch, view):
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="files", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="export",
            session_id="session-1",
            client_correlation_id="files",
            expected_session_revision=0,
        )
    )
    file_event = AgentFilesEvent(**manifest())
    _, answer_view, _ = document_result()
    request_id = answer_view.request_id

    async def source():
        yield StartEvent(request_id=request_id, session_id="session-1", timestamp="now")
        yield AnswerDeltaEvent(content="Created the requested file.")
        if view:
            yield AnswerViewEvent(view_model=answer_view)
        yield file_event
        yield DoneEvent(request_id=request_id, latency_ms=1)

    async def collect():
        token = CURRENT_RUN.set((None, "run-1"))
        try:
            return [
                event
                async for event in memory.wrap_stream(
                    source(), prepared, retrieval_progress_text="progress"
                )
            ]
        finally:
            CURRENT_RUN.reset(token)

    assert not any(event.type == "error" for event in asyncio.run(collect()))
    dto = _to_message_dto(_service(tmp_path).list_messages("session-1")[-1])
    assert dto.structured_result.agent_files == file_event
    assert dto.structured_result.version == f"message-structured-result.v{2 if view else 1}"


@pytest.mark.parametrize("run_id,session_id", [("other", "session-1"), ("run-1", "other")])
def test_memory_rejects_foreign_agent_manifest(tmp_path, monkeypatch, run_id, session_id):
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="files", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="export",
            session_id="session-1",
            client_correlation_id="files",
            expected_session_revision=0,
        )
    )
    data = manifest()
    data.update(run_id=run_id, session_id=session_id)
    data["files"][0]["url"] = f"/api/chat/agent-runs/{run_id}/files/file-1"

    async def source():
        yield AgentFilesEvent(**data)

    async def collect():
        token = CURRENT_RUN.set((None, "run-1"))
        try:
            return [
                event
                async for event in memory.wrap_stream(
                    source(), prepared, retrieval_progress_text="progress"
                )
            ]
        finally:
            CURRENT_RUN.reset(token)

    with pytest.raises(ValueError, match="binding mismatch"):
        asyncio.run(collect())
    assert service.list_messages("session-1")[0].delivery_status == "failed"
