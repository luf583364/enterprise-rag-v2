from pathlib import Path
from types import SimpleNamespace
from datetime import UTC, datetime, timedelta
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.chat import resolve_chat_memory_principal
from app.api.sessions import resolve_session_principal
from app.api.auth import resolve_role
from app.application.bootstrap.container import get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.application.conversation.server_memory_service import ServerMemoryService
from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.session_store import SessionTurnInProgress
from app.domain.context.conversation_outcome import CONVERSATION_OUTCOME_KEY
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.main import app
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationItem,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    RouteEvent,
    StartEvent,
    TableEvent,
)
from app.tests.test_delivery_planner_v1 import _delivery_case

client = TestClient(app)


@pytest.mark.parametrize("mode", ["disabled", "shadow", "primary"])
def test_closing_chat_memory_awaits_upstream_cleanup_before_releasing_the_turn(
    tmp_path, monkeypatch, mode
):
    from app.application.conversation.server_memory_service import PreparedServerMemory

    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="停止回答", session_id="session-1")
    memory = ServerMemoryService(service, Settings(server_session_memory_mode=mode, _env_file=None))
    request = ChatRequest(
        session_id="session-1",
        message="查询资料",
        client_correlation_id="stopped-turn",
        expected_session_revision=0,
    )
    prepared = memory.prepare(request) if mode == "primary" else PreparedServerMemory(mode, request)
    cleaned = []

    async def source():
        try:
            yield AnswerDeltaEvent(content="已核验的段落")
            raise AssertionError("closing must not advance the next step")
        finally:
            await asyncio.sleep(0)
            cleaned.append("upstream-closed")

    async def close():
        stream = memory.wrap_stream(source(), prepared, retrieval_progress_text="检索中")
        await anext(stream)
        await stream.aclose()
        assert cleaned == ["upstream-closed"]

    asyncio.run(close())
    if mode == "primary":
        assert service.list_messages("session-1")[0].delivery_status == "failed"


def _service(tmp_path: Path, *, actor_id="actor-a") -> SessionMessageService:
    engine = make_engine(f"sqlite:///{(tmp_path / 'primary-memory.db').as_posix()}")
    init_db(engine)
    return SessionMessageService(
        SqliteSessionMessageStore(make_session_factory(engine)),
        owned_mode=True,
        actor_id=actor_id,
    )


def test_monthly_conditions_are_private_adjacent_and_session_scoped(tmp_path, monkeypatch):
    from dataclasses import replace

    from app.api.sessions import _to_message_dto
    from app.application.conversation.server_memory_service import AnalysisTurn
    from app.domain.query_routing.analysis_binding import AnalysisAnchorV1
    from app.tests.test_multi_goal_route_plan_v6 import route

    _enable_memory_flags(monkeypatch)
    initial = "2025年十一月销售额"
    _, last = route(initial, clarification=True)
    env = last.envelope
    service = _service(tmp_path, actor_id=env.actor_context.actor_id)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message=initial,
            session_id="session-1",
            client_correlation_id="analysis-first",
            expected_session_revision=0,
        )
    )
    anchor = AnalysisAnchorV1.capture(env, last, "ready")
    assert anchor

    async def source():
        yield StartEvent(request_id=anchor.request_id, session_id="session-1", timestamp="now")
        yield AnswerDeltaEvent(content="销售额为45元。")
        yield DoneEvent(request_id=anchor.request_id, latency_ms=1)

    async def collect():
        return [
            e
            async for e in memory.wrap_stream(
                source(),
                prepared,
                retrieval_progress_text="",
                analysis_turn=AnalysisTurn(completed=anchor),
            )
        ]

    events = asyncio.run(collect())
    assert all("_analysis_anchor" not in event.model_dump_json() for event in events)
    saved = service.list_messages("session-1")[-1]
    assert "_analysis_anchor" in saved.structured_result
    assert "_analysis_anchor" not in _to_message_dto(saved).model_dump_json()
    again = memory.prepare(
        ChatRequest(
            message="下一个月呢",
            session_id="session-1",
            client_correlation_id="analysis-second",
            expected_session_revision=2,
        )
    )
    ctx = env.request_context.model_copy(update={"request_id": "next", "trace_id": "next"})
    env = env.model_copy(update={"request_context": ctx})
    assert AnalysisTurn.prepare(again, env, 600).previous == anchor
    for key, value in [
        (
            "request_context",
            ctx.model_copy(update={"received_at": ctx.received_at + timedelta(seconds=600)}),
        ),
        ("actor_context", env.actor_context.model_copy(update={"authorization_revision": 25})),
        ("actor_context", env.actor_context.model_copy(update={"auth_session_id": "elsewhere"})),
        ("runtime_snapshot", env.runtime_snapshot.model_copy(update={"release_id": "changed"})),
        ("workspace_preference", "knowledge"),
        (
            "conversation_context",
            env.conversation_context.model_copy(update={"conversation_session_id": "other"}),
        ),
    ]:
        assert (
            AnalysisTurn.prepare(again, env.model_copy(update={key: value}), 600).previous is None
        )
    for bad in [
        replace(saved, ordinal=0),
        replace(saved, delivery_status="failed"),
        replace(saved, request_id="other"),
        replace(saved, structured_result={"_analysis_anchor": {}}),
    ]:
        assert (
            AnalysisTurn.prepare(replace(again, history_messages=(bad,)), env, 600).previous is None
        )


def test_mixed_attachment_history_retains_the_outstanding_shipment_notice(tmp_path, monkeypatch):
    _enable_memory_flags(monkeypatch)
    from app.schemas.events import AnswerViewEvent, WarningEvent
    from app.tests.test_bounded_query_delivery import governed_view

    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="总结附件并查运单",
            session_id="session-1",
            client_correlation_id="mixed-history",
            expected_session_revision=0,
        )
    )
    view = governed_view()
    note = "请补充要查运单的销售订单号（RD 开头）。"

    async def source():
        yield StartEvent(request_id=view.request_id, session_id="session-1", timestamp="now")
        yield AnswerViewEvent(view_model=view)
        yield AnswerDeltaEvent(content="已核验摘要")
        yield WarningEvent(code="MIXED_TASK_ORDER_REQUIRED", message=note)
        yield AnswerDeltaEvent(content="\n\n" + note)
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def collect():
        return [
            e
            async for e in memory.wrap_stream(
                source(),
                prepared,
                retrieval_progress_text="progress",
                attachment_reuse_key="same-attachment",
            )
        ]

    asyncio.run(collect())
    saved = service.list_messages("session-1")[-1]
    assert saved.structured_result["shipment_followup"] == note
    assert "attachment_analysis_reuse_key" not in saved.structured_result
    assert note in saved.content and "已核验摘要" in saved.content


@pytest.mark.parametrize(
    "change",
    [
        {"kb_id": "another-kb"},
        {"resource_ids": ["another-resource"]},
        {"workspace_mode": "auto"},
        {"answer_method": "cloud"},
        {"expected_network_binding_revision": 7},
        {"delivery_preference": "report"},
    ],
)
def test_failed_retry_rejects_changed_request_binding_after_store_reopen(
    tmp_path, monkeypatch, change
):
    from app.domain.context.session_store import IdempotencyConflict

    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="QA", session_id="session-1")
    settings = Settings(server_session_memory_mode="primary", _env_file=None)
    memory = ServerMemoryService(service, settings)
    request = ChatRequest(
        session_id="session-1",
        message="question",
        client_correlation_id="retry",
        expected_session_revision=0,
    )
    prepared = memory.prepare(request)
    memory._fail(prepared, error_code="generation_failed")
    reopened = ServerMemoryService(_service(tmp_path), settings)
    with pytest.raises(IdempotencyConflict):
        reopened.prepare(request.model_copy(update={"expected_session_revision": 1, **change}))
    retried = reopened.prepare(request.model_copy(update={"expected_session_revision": 1}))
    assert retried.user_message.message_id == prepared.user_message.message_id


def test_primary_persists_attachment_refs_on_user_turn_and_checks_retry_identity(
    tmp_path, monkeypatch
):
    from app.domain.context.session_store import IdempotencyConflict
    from app.api.sessions import _to_message_dto

    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="screenshots", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    request = ChatRequest(
        session_id="session-1",
        message="看看截图",
        attachment_refs=["att-first"],
        client_correlation_id="screenshot-turn",
        expected_session_revision=0,
    )
    prepared = memory.prepare(request)
    stored = service.list_messages("session-1")[0]
    expected = {
        "version": "message-structured-result.v1",
        "blocks": [
            {"kind": "attachments", "payload": {"attachment_refs": ["att-first"]}},
        ],
    }
    assert len(stored.structured_result["_request_binding_digest"]) == 64
    assert _to_message_dto(stored).model_dump()["structured_result"] == {
        **expected,
        "office_skill_run": None,
        "agent_files": None,
        "execution_progress": None,
        "supervisor_plan": None,
        "supervisor_state": None,
    }
    memory._fail(prepared, error_code="test-retry")
    with pytest.raises(IdempotencyConflict):
        memory.prepare(
            request.model_copy(
                update={"expected_session_revision": 1, "attachment_refs": ["att-other"]}
            )
        )
    retried = memory.prepare(request.model_copy(update={"expected_session_revision": 1}))
    assert retried.user_message.message_id == stored.message_id
    assert retried.user_message.structured_result == stored.structured_result


@pytest.mark.parametrize(
    "payload",
    [
        {"attachment_refs": []},
        {"attachment_refs": ["a"] * 33},
        {"attachment_refs": ["a" * 129]},
        {"attachment_refs": ["a"], "url": "file:///secret"},
    ],
)
def test_message_attachment_block_rejects_unbounded_or_local_metadata(payload):
    from pydantic import ValidationError
    from app.schemas.sessions import StructuredResultBlockDTO

    with pytest.raises(ValidationError):
        StructuredResultBlockDTO(kind="attachments", payload=payload)


def test_primary_preserves_owned_history_provenance_from_the_single_read(tmp_path, monkeypatch):
    from app.infrastructure.persistence import sqlite_session_message_store as persistence

    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    first = service.begin_turn(
        "session-1",
        correlation_id="first",
        role="user",
        content="first question",
        expected_revision=0,
        lease_seconds=300,
    )
    answer = service.complete_turn(
        "session-1",
        correlation_id="first",
        content="first answer",
        citations=[{"document_id": "source-document"}],
        request_id="first-request",
        expected_revision=1,
    )
    original = persistence._context_messages
    reads = []

    def read_once(*args, **kwargs):
        reads.append(kwargs["session_id"])
        return original(*args, **kwargs)

    monkeypatch.setattr(persistence, "_context_messages", read_once)
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            session_id="session-1",
            message="next question",
            client_correlation_id="second",
            expected_session_revision=2,
            history=[{"role": "user", "content": "untrusted"}],
        )
    )
    assert reads == ["session-1"]
    assert [item.message_id for item in prepared.history_messages] == [
        first.user_message.message_id,
        answer.message.message_id,
    ]
    assert prepared.history_messages[1].request_id == "first-request"
    assert prepared.history_messages[1].citations == [{"document_id": "source-document"}]
    assert prepared.user_message.content == "next question"
    assert [item.content for item in prepared.request.history] == ["first question", "first answer"]
    assert all(item.actor_id == "actor-a" for item in prepared.history_messages)


def test_primary_turn_is_single_writer_and_context_excludes_pending_user(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")

    started = service.begin_turn(
        "session-1",
        correlation_id="correlation-1",
        role="user",
        content="介绍 T300",
        expected_revision=0,
        lease_seconds=300,
    )

    assert started.session_revision == 1
    assert started.context_history == []
    assert started.user_message.delivery_status == "pending"
    with pytest.raises(SessionTurnInProgress):
        service.begin_turn(
            "session-1",
            correlation_id="correlation-2",
            role="user",
            content="并发问题",
            expected_revision=1,
            lease_seconds=300,
        )

    completed = service.complete_turn(
        "session-1",
        correlation_id="correlation-1",
        content="T300 是碳纤维产品",
        citations=None,
        request_id="request-1",
        expected_revision=1,
    )

    assert completed.session_revision == 2
    assert completed.message.delivery_status == "complete"
    assert [turn.content for turn in service.context_history("session-1")] == [
        "介绍 T300",
        "T300 是碳纤维产品",
    ]


def test_primary_single_writer_is_per_session_and_completion_does_not_release_others(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    for session_id in ("session-a", "session-b"):
        service.create_session(session_type="dialogue", title=session_id, session_id=session_id)
        service.begin_turn(
            session_id,
            correlation_id=f"turn-{session_id}",
            role="user",
            content=f"question-{session_id}",
            expected_revision=0,
            lease_seconds=300,
        )
    service.complete_turn(
        "session-a",
        correlation_id="turn-session-a",
        content="answer-a",
        citations=None,
        request_id="request-a",
        expected_revision=1,
    )
    with pytest.raises(SessionTurnInProgress):
        service.begin_turn(
            "session-b",
            correlation_id="second-b",
            role="user",
            content="second question",
            expected_revision=1,
            lease_seconds=300,
        )
    service.complete_turn(
        "session-b",
        correlation_id="turn-session-b",
        content="answer-b",
        citations=None,
        request_id="request-b",
        expected_revision=1,
    )
    assert [turn.content for turn in service.context_history("session-a")] == [
        "question-session-a",
        "answer-a",
    ]
    assert [turn.content for turn in service.context_history("session-b")] == [
        "question-session-b",
        "answer-b",
    ]


@pytest.mark.parametrize(
    "reason, outcome", [("SOURCE_ACCESS_DENIED", "refused"), ("CANCELLED_BY_USER", "ready")]
)
def test_route_terminal_status_is_preserved_for_history(
    tmp_path: Path,
    monkeypatch,
    reason: str,
    outcome: str,
) -> None:
    _enable_memory_flags(monkeypatch)
    monkeypatch.setenv("FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1", "true")
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    prepared = memory.prepare(
        ChatRequest(
            message="blocked question",
            session_id="session-1",
            client_correlation_id="rejected-turn",
            expected_session_revision=0,
        )
    )

    async def events():
        yield StartEvent(
            request_id="request-rejected",
            session_id="session-1",
            timestamp="2026-09-21T00:00:00Z",
        )
        yield RouteEvent(
            route="clarify",
            reason=reason,
            terminal_stage="authorization",
            flags={
                "route_plan_disposition": "reject",
                "reason_codes": [reason],
            },
        )
        yield AnswerDeltaEvent(content="This request cannot be completed.")
        yield DoneEvent(request_id="request-rejected", latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                events(),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    asyncio.run(collect())

    messages = service.list_messages("session-1")
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[-1].content == "This request cannot be completed."
    assert messages[-1].structured_result[CONVERSATION_OUTCOME_KEY] == {
        "schema_version": "stored-conversation-outcome.v1",
        "status": outcome,
        "reason_codes": [reason],
    }
    if outcome == "refused":
        assert [(turn.role, turn.content) for turn in service.context_history("session-1")] == [
            ("user", "blocked question")
        ]
    else:
        assert messages[-1].delivery_status == "complete"
        assert len(service.context_history("session-1")) == 2
        # Closing the task is a boundary for implicit continuations only.
        following = memory.prepare(
            ChatRequest(
                message="用上年度的数据",
                session_id="session-1",
                client_correlation_id="after-cancel",
                expected_session_revision=2,
            )
        )
        assert following.history_messages == ()
        assert following.request.history == []
        assert len(service.list_messages("session-1")) == 3


def test_cancellation_boundary_is_typed_and_preserves_subsequent_questions():
    from types import SimpleNamespace

    from app.application.conversation.server_memory_service import active_history_start
    from app.domain.context.conversation_outcome import stored_conversation_outcome

    user = SimpleNamespace(role="user", content="取消", structured_result=None)
    quoted = SimpleNamespace(role="assistant", content="本次任务已取消。", structured_result=None)
    cancelled = SimpleNamespace(
        role="assistant",
        content="closed",
        structured_result={
            CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(
                "ready", reason_codes=("CANCELLED_BY_USER",)
            )
        },
    )
    assert active_history_start((user, quoted)) == 0
    history = (user, cancelled, user, cancelled, user, quoted)
    assert history[active_history_start(history) :] == (user, quoted)


def test_failed_turn_is_explicit_and_same_correlation_can_retry_without_duplicate_user(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="correlation-1",
        role="user",
        content="介绍 T300",
        expected_revision=0,
        lease_seconds=300,
    )

    assert service.fail_turn(
        "session-1",
        correlation_id="correlation-1",
        error_code="generation_failed",
    )
    failed = service.list_messages("session-1")[0]
    assert failed.delivery_status == "failed"
    assert failed.error_code == "generation_failed"
    assert [(turn.role, turn.content) for turn in service.context_history("session-1")] == [
        ("user", "介绍 T300")
    ]

    retried = service.begin_turn(
        "session-1",
        correlation_id="correlation-1",
        role="user",
        content="介绍 T300",
        expected_revision=1,
        lease_seconds=300,
    )

    assert retried.idempotent_retry is True
    assert retried.context_history == []
    assert retried.session_revision == 1
    assert len(service.list_messages("session-1")) == 1
    service.complete_turn(
        "session-1",
        correlation_id="correlation-1",
        content="重试成功",
        citations=None,
        request_id="request-2",
        expected_revision=1,
    )
    assert service.current_revision("session-1") == 2


def test_agent_lease_renews_only_the_matching_owned_turn_and_allows_late_completion(
    tmp_path, monkeypatch
):
    from app.domain.context.session_store import SessionNotFound

    started = datetime(2026, 1, 1, tzinfo=UTC)
    now = started
    monkeypatch.setattr(
        "app.infrastructure.persistence.sqlite_session_message_store._now_iso",
        lambda: now.isoformat(),
    )
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="Agent", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="agent",
        role="user",
        content="question",
        expected_revision=0,
        lease_seconds=300,
    )
    now = started + timedelta(seconds=240)
    other_actor = SessionMessageService(service._store, owned_mode=True, actor_id="actor-b")
    with pytest.raises(SessionNotFound):
        other_actor._renew_agent_turn_lease("session-1", correlation_id="agent")
    assert not service._renew_agent_turn_lease("session-1", correlation_id="other")
    assert service.turn_state("session-1").active_started_at == started.isoformat()
    assert service._renew_agent_turn_lease("session-1", correlation_id="agent")
    assert service.current_revision("session-1") == 1

    now = started + timedelta(seconds=301)
    assert service.turn_state("session-1").active
    with pytest.raises(SessionTurnInProgress):
        service.begin_turn(
            "session-1",
            correlation_id="other",
            role="user",
            content="another question",
            expected_revision=1,
            lease_seconds=300,
        )
    completed = service.complete_turn(
        "session-1",
        correlation_id="agent",
        content="answer",
        citations=None,
        request_id="request",
        expected_revision=1,
    )
    assert completed.session_revision == 2
    assert not service._renew_agent_turn_lease("session-1", correlation_id="agent")
    assert not service.turn_state("session-1").active


def test_expired_turn_reads_fail_without_writes_and_late_completion_is_rejected(
    tmp_path, monkeypatch
):
    from app.domain.context.session_store import SessionTurnStateConflict
    from app.infrastructure.persistence.tables import SessionRow

    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="old",
        role="user",
        content="question",
        expected_revision=0,
        lease_seconds=300,
    )
    monkeypatch.setattr(
        "app.infrastructure.persistence.sqlite_session_message_store._now_iso",
        lambda: "2100-01-01T00:00:00+00:00",
    )
    assert not service.turn_state("session-1").active
    assert not service._renew_agent_turn_lease("session-1", correlation_id="old")
    message = service.list_messages("session-1")[0]
    assert (message.delivery_status, message.error_code) == ("failed", "turn_lease_expired")
    with service._store._sessions() as db:
        assert db.get(SessionRow, "session-1").active_correlation_id == "old"
    with pytest.raises(SessionTurnStateConflict):
        service.complete_turn(
            "session-1",
            correlation_id="old",
            content="late answer",
            citations=None,
            request_id="late",
            expected_revision=1,
        )
    assert len(service.list_messages("session-1")) == 1
    assert service.current_revision("session-1") == 1
    with pytest.raises(SessionTurnStateConflict):
        service.begin_turn(
            "session-1",
            correlation_id="old",
            role="user",
            content="question",
            expected_revision=1,
            lease_seconds=300,
        )
    service.begin_turn(
        "session-1",
        correlation_id="new",
        role="user",
        content="question",
        expected_revision=1,
        lease_seconds=300,
    )
    assert not service.fail_turn("session-1", correlation_id="old", error_code="late")
    assert service.turn_state("session-1").active


def test_expired_turn_lease_is_failed_before_a_new_writer_is_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="expired-correlation",
        role="user",
        content="expired question",
        expected_revision=0,
        lease_seconds=300,
    )
    monkeypatch.setattr(
        "app.infrastructure.persistence.sqlite_session_message_store._now_iso",
        lambda: "2100-01-01T00:00:00+00:00",
    )

    started = service.begin_turn(
        "session-1",
        correlation_id="replacement-correlation",
        role="user",
        content="replacement question",
        expected_revision=1,
        lease_seconds=1,
    )

    messages = service.list_messages("session-1")
    assert started.session_revision == 2
    assert [(item.delivery_status, item.error_code) for item in messages] == [
        ("failed", "turn_lease_expired"),
        ("pending", None),
    ]
    assert service.turn_state("session-1").active is True


def test_primary_chat_api_ignores_client_history_and_persists_one_complete_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_memory_flags(monkeypatch)
    engine = make_engine(f"sqlite:///{(tmp_path / 'primary-api.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    sessions = SessionMessageService(store, owned_mode=True, actor_id="actor-a")
    sessions.create_session(session_type="qa", title="QA", session_id="session-1")
    generator = _CapturingGenerator()
    settings = Settings(server_session_memory_mode="primary", _env_file=None)

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: _container(store, generator)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[resolve_chat_memory_principal] = lambda: _principal("actor-a")
    app.dependency_overrides[resolve_session_principal] = lambda: _principal("actor-a")
    app.dependency_overrides[resolve_role] = lambda: "analyst"
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "first question",
                "session_id": "session-1",
                "history": [{"role": "user", "content": "UNTRUSTED CLIENT HISTORY"}],
                "stream": False,
                "client_correlation_id": "correlation-1",
                "expected_session_revision": 0,
            },
        )
        capability = client.get("/api/sessions/session-1/memory-capability")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert capability.status_code == 200
    assert capability.json() == {
        "session_id": "session-1",
        "enabled": True,
        "mode": "primary",
        "session_revision": 2,
        "turn_state": "ready",
        "client_history_required": False,
        "client_message_writes_allowed": False,
        "expected_revision_required": True,
    }
    assert "UNTRUSTED CLIENT HISTORY" not in (generator.prompt or "")
    messages = sessions.list_messages("session-1")
    assert [(item.role, item.delivery_status) for item in messages] == [
        ("user", "complete"),
        ("assistant", "complete"),
    ]
    assert [item.content for item in messages] == ["first question", "server answer"]
    assert sessions.current_revision("session-1") == 2


def test_primary_chat_api_rejects_second_writer_before_sse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_memory_flags(monkeypatch)
    engine = make_engine(f"sqlite:///{(tmp_path / 'primary-conflict.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    sessions = SessionMessageService(store, owned_mode=True, actor_id="actor-a")
    sessions.create_session(session_type="qa", title="QA", session_id="session-1")
    sessions.begin_turn(
        "session-1",
        correlation_id="active-correlation",
        role="user",
        content="active question",
        expected_revision=0,
        lease_seconds=300,
    )
    settings = Settings(server_session_memory_mode="primary", _env_file=None)

    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[get_container] = lambda: _container(store, _CapturingGenerator())
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[resolve_chat_memory_principal] = lambda: _principal("actor-a")
    app.dependency_overrides[resolve_role] = lambda: "analyst"
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "concurrent question",
                "session_id": "session-1",
                "stream": True,
                "client_correlation_id": "correlation-2",
                "expected_session_revision": 1,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["detail"]["code"] == "session_turn_in_progress"
    assert len(sessions.list_messages("session-1")) == 1


def test_primary_stream_error_marks_user_failed_and_does_not_create_assistant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    prepared = memory.prepare(
        ChatRequest(
            message="failing question",
            session_id="session-1",
            client_correlation_id="correlation-failed",
            expected_session_revision=0,
        )
    )

    async def failed_events():
        yield StartEvent(request_id="request-failed", session_id="session-1", timestamp="now")
        yield ErrorEvent(code="chat_pipeline_error", message="failed")
        yield DoneEvent(request_id="request-failed", latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                failed_events(),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    events = asyncio.run(collect())

    assert [event.type for event in events] == ["start", "error", "done"]
    messages = service.list_messages("session-1")
    assert len(messages) == 1
    assert messages[0].delivery_status == "failed"
    assert messages[0].error_code == "chat_pipeline_error"
    assert service.turn_state("session-1").active is False


def test_primary_stream_persists_citations_and_table_for_history_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    prepared = memory.prepare(
        ChatRequest(
            message="GM3035 的性能指标",
            session_id="session-1",
            client_correlation_id="correlation-citations",
            expected_session_revision=0,
        )
    )
    citation = CitationItem(
        citation_id="c1",
        source_type="chunk",
        file_id="file-1",
        file_name="GB_T_26752-2020.pdf",
        page=7,
        preview_text="GM3035 性能指标",
    )

    async def cited_events():
        yield StartEvent(request_id="request-citations", session_id="session-1", timestamp="now")
        yield AnswerDeltaEvent(content="GM3035 的性能指标如下")
        yield TableEvent(
            table_name="性能指标",
            columns=["型号", "拉伸强度"],
            rows=[["GM3035", "3000~<3500 MPa"]],
        )
        yield CitationsEvent(items=[citation])
        yield DoneEvent(request_id="request-citations", latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                cited_events(),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    events = asyncio.run(collect())

    assistant = service.list_messages("session-1")[-1]
    assert events[-1].message_id == assistant.message_id
    assert assistant.role == "assistant"
    assert assistant.request_id == "request-citations"
    assert assistant.citations == [citation.model_dump(mode="json")]
    assert assistant.structured_result == {
        "version": "message-structured-result.v1",
        "blocks": [
            {
                "kind": "table",
                "payload": {
                    "type": "table",
                    "columns": ["型号", "拉伸强度"],
                    "rows": [["GM3035", "3000~<3500 MPa"]],
                    "table_name": "性能指标",
                    "presentation": None,
                    "source": None,
                },
            }
        ],
    }


def test_primary_stream_persists_the_same_answer_view_for_history_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="qa", title="QA", session_id="session-1")
    memory = ServerMemoryService(
        service,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    prepared = memory.prepare(
        ChatRequest(
            message="order details",
            session_id="session-1",
            client_correlation_id="correlation-answer-view",
            expected_session_revision=0,
        )
    )
    _, snapshot, output, catalog, _, result = _delivery_case("db")
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )

    async def events():
        yield StartEvent(
            request_id=view.request_id,
            session_id="session-1",
            timestamp="2026-07-27T00:00:00Z",
        )
        yield AnswerDeltaEvent(content="compatible legacy answer")
        yield AnswerViewEvent(view_model=view)
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                events(),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    asyncio.run(collect())

    assistant = service.list_messages("session-1")[-1]
    assert assistant.content == "compatible legacy answer"
    assert assistant.structured_result == {
        "version": "message-structured-result.v2",
        "answer_view_model": view.model_dump(mode="json"),
    }


class _CapturingGenerator:
    def __init__(self) -> None:
        self.prompt: str | None = None

    def generate(self, prompt, _evidence):
        self.prompt = prompt
        return "server answer"


def _container(store, generator):
    return SimpleNamespace(
        session_message_store=store,
        answer_service=None,
        db_service=None,
        observability_sink=None,
        generator=generator,
        release_id=None,
        evidence_store=None,
        badcase_store=None,
    )


def _principal(user_id: str) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id=user_id,
        username=user_id,
        display_name=user_id,
        email=None,
        department=None,
        role=UserRole.ANALYST,
        must_change_password=False,
        session_id=f"auth-{user_id}",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _enable_memory_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_V2_SERVER_SESSION_MEMORY", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "true")
    monkeypatch.setenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", "true")
