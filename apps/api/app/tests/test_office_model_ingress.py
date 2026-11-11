"""Employee and trial HTTP ingress share real model/network/session preparation."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.api import chat as chat_api, managed_skills as skills_api, office_trial_runtime
from app.api.auth import require_authenticated
from app.application.conversation.session_message_service import SessionMessageService
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.managed import ManagedSkillRunV1
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.schemas.events import AnswerDeltaEvent, DoneEvent, StartEvent
from app.tests.test_chat_network_runtime import (
    chat_harness as shared_chat_harness,
    configured as shared_configured,
    harness as shared_harness,
    routed as shared_routed,
    _payload,
)
from app.tests.test_office_skill_runtime import request as office_request

chat_harness, configured, harness, routed = (
    shared_chat_harness,
    shared_configured,
    shared_harness,
    shared_routed,
)


def selection():
    return OfficeSkillSelectionV1(pin=office_request().invocation.pin)


def test_employee_http_gets_request_bound_runtime_without_history_llm(chat_harness, monkeypatch):
    h = chat_harness
    assert h.client.post("/api/chat", json=_payload(h)).status_code == 200
    monkeypatch.setenv("FF_V2_MANAGED_SKILLS_V1", "true")
    monkeypatch.setenv("FF_V2_OFFICE_SKILL_EXECUTION_V1", "true")
    h.container.query_rewriter = SimpleNamespace(
        requires_history=lambda *_: pytest.fail("Office cannot select history using an LLM")
    )
    seen = []

    async def pipeline(request, **kwargs):
        runtime, sources = kwargs["office_model_runtime"], kwargs["office_model_sources"]
        assert sources.office and request.history == []
        assert sources.for_model("answer", None).input_sources == (sources.user_source,)
        assert kwargs["query_plan_override"].history_scope == "none"
        assert runtime.context == kwargs["query_envelope"].network_context
        seen.append(runtime.context.request_id)
        answer = runtime.resolve("answer", None).generate(
            request.message, EvidencePack(query=request.message)
        )
        yield StartEvent(
            request_id=runtime.context.request_id,
            session_id=request.session_id,
            timestamp=datetime.now(UTC).isoformat(),
        )
        yield AnswerDeltaEvent(content=answer)
        yield DoneEvent(request_id=runtime.context.request_id, latency_ms=0)

    monkeypatch.setattr(chat_api, "run_chat_stream", pipeline)
    payload = _payload(h, message="Synthetic Office task", correlation="office", revision=2)
    response = h.client.post(
        "/api/chat", json=payload | {"skill_selection": selection().model_dump()}
    )
    assert response.status_code == 200 and "Synthetic answer" in response.text, response.text
    assert len(seen) == 1 and len(h.provider.calls) == 2
    prompt = h.provider.calls[-1][1]["payload"]["messages"][0]["content"]
    assert prompt == "Synthetic Office task"


@pytest.fixture
def trial_http(chat_harness, monkeypatch):
    h = chat_harness
    app = h.client.app
    app.include_router(skills_api.router)
    app.dependency_overrides[skills_api._write] = lambda: h.actor
    app.dependency_overrides[skills_api.get_authorization_context] = lambda: h.actor
    app.dependency_overrides[skills_api.optional_principal] = app.dependency_overrides[
        require_authenticated
    ]
    monkeypatch.setattr(
        office_trial_runtime, "network_control_service", lambda *args, **kwargs: h.network
    )
    h.trials = []
    h.fail_trial = False

    async def trial(actor, pin, values):
        request = ChatRequest(
            message=values["message"],
            session_id=values["session_id"],
            workspace_mode="auto",
            skill_selection=OfficeSkillSelectionV1(pin=pin),
        )
        async with values["_request_context"](request) as context:
            assert context.model_sources.office
            if h.fail_trial:
                raise RuntimeError("synthetic trial preparation failure")
            model = context.model_runtime.resolve("answer", None)
            assert model.generate(request.message, EvidencePack(query=request.message))
            now = datetime.now(UTC)
            context.run = ManagedSkillRunV1(
                run_id="synthetic-run",
                actor_id=actor.actor_id,
                workspace_id=context.envelope.network_context.workspace_id,
                session_id=request.session_id,
                skill_pin=pin,
                idempotency_key=values["idempotency_key"],
                payload_hash="a" * 64,
                mode="trial",
                trace_id=context.envelope.request_context.trace_id,
                input_ref="b" * 64,
                created_at=now,
                updated_at=now,
            )
            h.trials.append(context)
            return context.run

    app.dependency_overrides[skills_api.get_managed_skill_service] = lambda: SimpleNamespace(
        trial=trial
    )
    return h


def trial_payload(h, **changes):
    return {
        "skillPin": selection().pin.model_dump(),
        "sessionId": h.chat_session["session_id"],
        "message": "Synthetic trial input",
        "idempotencyKey": "trial-1",
        **changes,
    }


def test_trial_http_uses_current_session_binding_and_releases_single_memory_turn(trial_http):
    h = trial_http
    response = h.client.post("/api/admin/managed-skills/trial", json=trial_payload(h))
    assert response.status_code == 200, response.text
    sessions = SessionMessageService(
        h.container.session_message_store, owned_mode=True, actor_id=h.actor.actor_id
    )
    messages = sessions.list_messages(h.chat_session["session_id"])
    assert len(messages) == 2 and messages[0].delivery_status == "complete"
    assert messages[1].structured_result["office_skill_run"]["run_id"] == "synthetic-run"
    assert len(h.provider.calls) == 1
    assert h.trials[0].model_runtime.context.auth_session_id == h.auth.session_id
    h.auth = replace(h.auth, revoked_at=datetime.now(UTC))
    denied = h.client.post(
        "/api/admin/managed-skills/trial", json=trial_payload(h, idempotencyKey="revoked")
    )
    assert denied.status_code == 403 and len(h.provider.calls) == 1


def test_trial_without_real_network_binding_is_denied_before_model_or_memory(trial_http):
    h = trial_http
    sessions = SessionMessageService(
        h.container.session_message_store, owned_mode=True, actor_id=h.actor.actor_id
    )
    sessions.create_session(session_type="dialogue", title="No binding", session_id="unbound")
    response = h.client.post(
        "/api/admin/managed-skills/trial", json=trial_payload(h, sessionId="unbound")
    )
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "network_context_required"
    )
    assert not sessions.list_messages("unbound") and not h.provider.calls


def test_trial_failure_releases_the_owned_memory_lease(trial_http):
    h = trial_http
    h.fail_trial = True
    with pytest.raises(RuntimeError, match="synthetic trial preparation failure"):
        h.client.post("/api/admin/managed-skills/trial", json=trial_payload(h))
    h.fail_trial = False
    response = h.client.post(
        "/api/admin/managed-skills/trial", json=trial_payload(h, idempotencyKey="retry")
    )
    assert response.status_code == 200, response.text
    assert len(h.provider.calls) == 1


def test_trial_does_not_replace_an_active_owned_memory_turn(trial_http):
    h = trial_http
    sessions = SessionMessageService(
        h.container.session_message_store, owned_mode=True, actor_id=h.actor.actor_id
    )
    sessions.begin_turn(
        h.chat_session["session_id"],
        correlation_id="other-active",
        role="user",
        content="other task",
        expected_revision=0,
        lease_seconds=60,
    )
    response = h.client.post("/api/admin/managed-skills/trial", json=trial_payload(h))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session_turn_in_progress"
    assert len(sessions.list_messages(h.chat_session["session_id"])) == 1 and not h.provider.calls
