import pytest

from app.domain.agent_run.clarification import PendingClarificationState
from app.domain.agent_run.models import AgentRunEnvelope


def _envelope(session_id: str = "session-1") -> AgentRunEnvelope:
    return AgentRunEnvelope(
        agent_run_id="run-1",
        request_id="request-1",
        session_id=session_id,
        workspace_mode="business",
        raw_query="东丽卖得怎么样",
        release_id="release-1",
        model_version=None,
    )


def test_pending_clarification_keeps_only_run_reference_and_missing_slots() -> None:
    state = PendingClarificationState.create(
        envelope=_envelope(),
        context_packet_id="context-1",
        missing_slots=["time_range", "evaluation_benchmark"],
    )

    assert state.envelope.agent_run_id == "run-1"
    assert state.context_packet_id == "context-1"
    assert state.missing_slots == ["time_range", "evaluation_benchmark"]
    assert "payload" not in PendingClarificationState.model_fields
    assert "tool" not in PendingClarificationState.model_fields


def test_pending_clarification_can_only_resume_the_same_session() -> None:
    state = PendingClarificationState.create(
        envelope=_envelope(), context_packet_id="context-1", missing_slots=["time_range"]
    )

    assert state.resume(envelope=_envelope(), user_message="2020年") == "2020年"
    with pytest.raises(ValueError, match="session"):
        state.resume(envelope=_envelope("another-session"), user_message="2020年")
