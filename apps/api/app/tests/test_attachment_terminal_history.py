"""Live terminal decisions must survive storage and history reload."""

import asyncio
import time

import pytest
from sqlalchemy import select

from app.api.sessions import _to_message_dto
from app.application.conversation.chat_service import _route_plan_terminal_events
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import Settings
from app.domain.context.conversation_outcome import (
    CONVERSATION_OUTCOME_KEY,
    stored_conversation_outcome,
)
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.persistence.tables import MessageRow
from app.schemas.chat import ChatRequest
from app.schemas.events import DoneEvent, RouteEvent
from app.tests.test_server_memory_primary import _enable_memory_flags, _service


@pytest.mark.parametrize(
    "stage,reason,disposition,expected_status",
    [
        ("analysis", "ATTACHMENT_ANALYSIS_FAILED", "reject", "failed"),
        ("execution", "ATTACHMENT_EXECUTION_FAILED", "reject", "failed"),
        ("evidence", "ATTACHMENT_EVIDENCE_FAILED", "reject", "failed"),
        ("delivery", "ATTACHMENT_DELIVERY_FAILED", "reject", "failed"),
        ("authorization", "SOURCE_ACCESS_DENIED", "reject", "failed"),
        ("routing", "CANCELLED_BY_USER", "reject", "complete"),
        ("routing", "NEEDS_CLARIFICATION", "clarify", "complete"),
    ],
)
def test_terminal_decision_retains_status_after_real_stream_and_reload(
    tmp_path,
    monkeypatch,
    stage,
    reason,
    disposition,
    expected_status,
):
    _enable_memory_flags(monkeypatch)
    sessions = _service(tmp_path)
    sessions.create_session(session_type="dialogue", title="synthetic", session_id="session-1")
    memory = ServerMemoryService(
        sessions, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    request = ChatRequest(
        session_id="session-1",
        message="分析合成工作计划附件",
        attachment_refs=["synthetic-xlsx"],
        client_correlation_id="attachment-terminal",
        expected_session_revision=0,
    )
    prepared = memory.prepare(request)
    explanation = (
        "本次未生成可交付的分析结果。"
        if expected_status == "failed"
        else "请补充或开始下一次任务。"
    )
    sink = JsonlSink(tmp_path / "diagnostics")

    async def collect():
        events = _route_plan_terminal_events(
            request=request,
            request_id="attachment-request",
            started=time.monotonic(),
            disposition=disposition,
            message=explanation,
            reason=reason,
            sink=sink,
            badcase_store=None,
            release_id="synthetic-release",
            workspace_trace_id=None,
            terminal_stage=stage,
            authorization_outcome="denied" if stage == "authorization" else "full",
            execution_invoked=stage in {"execution", "evidence", "analysis", "delivery"},
            retrieval_invoked=stage in {"evidence", "analysis", "delivery"},
        )
        return [
            event
            async for event in memory.wrap_stream(
                events, prepared, retrieval_progress_text="检索中"
            )
        ]

    events = asyncio.run(collect())
    assert isinstance(events[-1], DoneEvent)  # A closed stream is not proof of a successful answer.
    assert next(event for event in events if isinstance(event, RouteEvent)).reason == reason
    reopened = _service(tmp_path)
    user, assistant = reopened.list_messages("session-1")
    assert user.delivery_status == "complete"
    dto = _to_message_dto(assistant)
    assert dto.content == explanation
    assert dto.request_id == "attachment-request"
    assert dto.delivery_status == expected_status
    assert dto.error_code == (reason if expected_status == "failed" else None)
    assert CONVERSATION_OUTCOME_KEY not in (dto.structured_result or {})
    with reopened._store._sessions() as db:
        row = db.scalar(select(MessageRow).where(MessageRow.message_id == assistant.message_id))
        assert (row.delivery_status, row.error_code) == (dto.delivery_status, dto.error_code)
    assert not reopened.turn_state("session-1").active
    if expected_status == "failed":
        assert [(turn.role, turn.content) for turn in reopened.context_history("session-1")] == [
            ("user", request.message)
        ]
    else:
        assert len(reopened.context_history("session-1")) == 2


@pytest.mark.parametrize("outcome", ["failed", "refused", "ready", "partial", "clarification"])
def test_legacy_terminal_history_projection_is_read_only(tmp_path, outcome):
    sessions = _service(tmp_path)
    sessions.create_session(session_type="dialogue", title="synthetic", session_id="session-1")
    stored = sessions.append_message(
        "session-1",
        role="assistant",
        content="Saved synthetic explanation",
        request_id="legacy-request",
        structured_result={
            CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(
                outcome, reason_codes=("ATTACHMENT_ANALYSIS_FAILED",)
            ),
        },
    ).message
    # Recreate an already persisted pre-fix row; reading it must not migrate/write it.
    with sessions._store._sessions() as db:
        row = db.get(MessageRow, stored.message_id)
        row.delivery_status = "complete"
        row.error_code = None
        db.commit()
    dto = _to_message_dto(_service(tmp_path).list_messages("session-1")[0])
    failed = outcome in {"failed", "refused"}
    assert dto.delivery_status == ("failed" if failed else "complete")
    assert dto.error_code == ("ATTACHMENT_ANALYSIS_FAILED" if failed else None)
    with sessions._store._sessions() as db:
        row = db.get(MessageRow, stored.message_id)
        assert (row.delivery_status, row.error_code) == ("complete", None)
