"""Failed delivery must not erase the user's requirements for a later turn."""

import pytest

from app.domain.context.conversation_outcome import (
    CONVERSATION_OUTCOME_KEY,
    stored_conversation_outcome,
)
from app.tests.test_server_memory_primary import _service


@pytest.mark.parametrize("outcome", [None, "failed", "refused"])
def test_next_turn_retains_failed_user_intent_without_assistant_facts(tmp_path, outcome):
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="test", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="export",
        role="user",
        content="Export four columns and distinguish source suggestions.",
        expected_revision=0,
        lease_seconds=300,
    )
    if outcome is None:
        service.fail_turn("session-1", correlation_id="export", error_code="tool_failed")
    else:
        service.complete_turn(
            "session-1",
            correlation_id="export",
            content="Unverified result",
            citations=None,
            request_id="export",
            expected_revision=1,
            structured_result={CONVERSATION_OUTCOME_KEY: stored_conversation_outcome(outcome)},
        )
    reopened = _service(tmp_path)
    started = reopened.begin_turn(
        "session-1",
        correlation_id="revise",
        role="user",
        content="Keep only the training topic and add completion criteria.",
        expected_revision=reopened.current_revision("session-1"),
        lease_seconds=300,
    )
    assert [(turn.role, turn.content) for turn in started.context_history] == [
        ("user", "Export four columns and distinguish source suggestions.")
    ]
    assert all(item.role == "user" for item in started.history_messages)


def test_pending_assistant_never_enters_history(tmp_path):
    from sqlalchemy import select
    from app.infrastructure.persistence.tables import MessageRow

    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="test", session_id="session-1")
    service.begin_turn(
        "session-1",
        correlation_id="draft",
        role="user",
        content="Requirements",
        expected_revision=0,
        lease_seconds=300,
    )
    service.complete_turn(
        "session-1",
        correlation_id="draft",
        content="Unfinished draft",
        citations=None,
        request_id="draft",
        expected_revision=1,
    )
    with service._store._sessions() as db:
        draft = db.scalar(select(MessageRow).where(MessageRow.role == "assistant"))
        draft.delivery_status = "pending"
        db.commit()
    assert [(turn.role, turn.content) for turn in service.context_history("session-1")] == [
        ("user", "Requirements")
    ]


def test_retry_omits_its_own_failed_intent_and_keeps_bounded_history(tmp_path, monkeypatch):
    import app.infrastructure.persistence.sqlite_session_message_store as persistence

    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="test", session_id="session-1")
    for index in range(3):
        service.begin_turn(
            "session-1",
            correlation_id=str(index),
            role="user",
            content=f"requirement-{index}",
            expected_revision=index,
            lease_seconds=300,
        )
        service.fail_turn("session-1", correlation_id=str(index), error_code="tool_failed")
    reads = []
    original = persistence._context_messages

    def counted(*args, **kwargs):
        reads.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(persistence, "_context_messages", counted)
    retry = service.begin_turn(
        "session-1",
        correlation_id="2",
        role="user",
        content="requirement-2",
        expected_revision=3,
        lease_seconds=300,
        history_limit=1,
    )
    assert [turn.content for turn in retry.context_history] == ["requirement-1"]
    assert len(reads) == 1
    assert len(service.list_messages("session-1")) == 3
    assert [turn.content for turn in service.context_history("session-1", limit=1)] == [
        "requirement-1"
    ]
