"""Published title calls use the first completed owned turn and its admission."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import conversation_title_runtime as api
from app.api import sessions as sessions_api
from app.api.auth import require_authenticated_or_api_key
from app.application.bootstrap.container import get_container
from app.application.model_access.chat_model_sources import NETWORK_MESSAGE_SOURCES_KEY
from app.application.conversation.conversation_title_service import ConversationTitleService
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import get_settings
from app.core.flags import require_flag
from app.domain.network_policy.contracts import TurnAdmissionV1
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_chat_model_sources import collector, prepare
from app.tests.test_model_access_api import PREFIX, _ok, _publish, _write_back, _saved_test
from app.tests.test_model_access_generator import FakeClient
from app.tests.test_network_mode_context import _create
from app.tests.test_network_source_service import (
    sources as shared_sources,
    configured as shared_configured,
    harness as shared_harness,
)

sources = shared_sources
configured = shared_configured
harness = shared_harness


@pytest.fixture
def title(sources, monkeypatch, request):
    h = sources
    draft = _write_back(h.draft)
    draft["connections"][0]["models"][0]["capabilities"]["structured_output"] = True
    draft["purpose_bindings"].append(
        draft["purpose_bindings"][0] | {"purpose_id": "conversation_title"}
    )
    h.draft = _ok(h.client.put(PREFIX + "/draft", json=draft))
    for purpose in ("answer", "conversation_title"):
        _ok(
            h.client.post(
                PREFIX + "/connection-tests", json=_saved_test(h.draft) | {"purpose_id": purpose}
            )
        )
    _ok(_publish(h, h.draft, activation=1))
    h.context = _create(h)
    h.messages = SessionMessageService(
        SqliteSessionMessageStore(h.sessions), owned_mode=True, actor_id=h.actor.actor_id
    )
    h.owned = lambda: h.messages.current_revision(h.context.conversation_session_id)
    h.prepared = prepare(h, "Original first question", "title-correlation")
    h.first = collector(h)
    h.network_store.record_turn_admission(
        h.network_scope,
        TurnAdmissionV1(
            source=h.first.user_source,
            request_id=h.context.request_id,
            session_id=h.context.conversation_session_id,
            network_binding_revision=h.context.network_binding_revision,
            recipient_set_hash=h.context.recipient_set_hash,
            purposes=("answer",)
            if getattr(request, "param", None) == "answer_only"
            else ("answer", "conversation_title"),
        ),
        actor_id=h.actor.actor_id,
        request_id=h.context.request_id,
        trace_id=h.context.trace_id,
    )
    h.reply = "Assistant text must never enter the title prompt"
    h.metadata = h.first.completed_sources(h.reply)
    h.messages.complete_turn(
        h.context.conversation_session_id,
        correlation_id=h.prepared.correlation_id,
        content=h.reply,
        citations=None,
        request_id=h.context.request_id,
        expected_revision=h.prepared.user_revision,
        structured_result={NETWORK_MESSAGE_SOURCES_KEY: h.metadata},
    )
    h.title_client = FakeClient(
        {"choices": [{"message": {"content": '{"title":"Synthetic title"}'}}]}
    )
    h.title_service = ConversationTitleService(PurposeModelProxy("conversation_title"))
    h.settings = SimpleNamespace(
        canonical_organization_id=h.scope.workspace_id,
        flags=SimpleNamespace(
            network_modes_v1=True,
            model_access_v1=True,
            server_session_memory=True,
            shared_context_tool=True,
            conversation_memory_actions=True,
        ),
        server_session_memory_mode="primary",
    )
    h.principal = SimpleNamespace(
        user_id=h.actor.actor_id, session_id=h.auth.session_id, credential_kind="auth_session"
    )

    def network(*args, original_purpose_authorized):
        h.network.original_purpose_authorized = original_purpose_authorized
        return h.network

    monkeypatch.setattr(api, "network_control_service", network)
    monkeypatch.setattr(api, "network_runtime", lambda *args: h.runtime)
    monkeypatch.setattr(api, "build_network_source_service", lambda *args, **kwargs: h.sources)
    monkeypatch.setattr(
        api, "ModelRequestRuntime", lambda *args: ModelRequestRuntime(*args, client=h.title_client)
    )
    return h


def suggest(h, **changes):
    return api.suggest_owned_title(
        Request({"type": "http", "headers": []}),
        **dict(
            session_id=h.context.conversation_session_id,
            first_message=h.prepared.request.message,
            principal=h.principal,
            sessions=h.messages,
            title_service=h.title_service,
            container=SimpleNamespace(state_sessions=h.sessions),
            settings=h.settings,
        )
        | changes,
    )


def test_title_uses_published_model_and_only_original_admitted_text(title):
    h = title
    assert suggest(h).title == "Synthetic title"
    assert len(h.title_client.calls) == 1
    _, request = h.title_client.calls[0]
    assert request["payload"]["model"] == "synthetic-model"
    assert "Original first question" in str(request["payload"])
    assert h.reply not in str(request["payload"])
    assert h.messages.current_revision(h.context.conversation_session_id) == 2


@pytest.mark.parametrize(
    "change", ["text", "profile", "mode", "flag", "identity", "disabled", "binding"]
)
def test_title_rejects_changed_authority_without_provider_call(title, change):
    h = title
    kwargs = {}
    if change == "text":
        kwargs["first_message"] = "Unadmitted replacement"
    elif change == "profile":
        h.runtime = h.runtime.model_copy(update={"data_profile_version": "different-profile"})
    elif change == "mode":
        h.settings.server_session_memory_mode = "shadow"
    elif change == "flag":
        h.settings.flags.network_modes_v1 = False
    elif change == "identity":
        h.current = replace(h.current, authorization_revision=2)
    elif change == "binding":
        h.principal.session_id = "other-login"
    else:
        state = h.store.get_state(h.scope)
        h.store.set_connection_disabled(
            h.scope,
            h.draft["connections"][0]["connection_id"],
            True,
            state["activation_revision"],
            actor_id=h.actor.actor_id,
            request_id="disable",
            trace_id="disable",
            reason="Synthetic revocation",
        )
    with pytest.raises(NetworkPolicyError):
        suggest(h, **kwargs)
    assert not h.title_client.calls


def test_title_rechecks_revocation_immediately_before_transport(title):
    h = title
    request = h.title_client.request_json

    def revoke(*args, **kwargs):
        h.auth = replace(h.auth, revoked_at=h.auth.created_at)
        return request(*args, **kwargs)

    h.title_client.request_json = revoke
    with pytest.raises(NetworkPolicyError):
        suggest(h)
    assert not h.title_client.calls


def test_title_propagates_fresh_runtime_failure_instead_of_fallback(title, monkeypatch):
    h = title
    original = api.network_runtime

    def unavailable(*args):
        if len(h.title_client.calls) == 0 and h.runtime_missing:
            raise HTTPException(503, "unavailable")
        return original(*args)

    monkeypatch.setattr(api, "network_runtime", unavailable)
    h.runtime_missing = False
    request = h.title_client.request_json

    def change(*args, **kwargs):
        h.runtime_missing = True
        return request(*args, **kwargs)

    h.title_client.request_json = change
    with pytest.raises(NetworkPolicyError, match="network_policy_unavailable"):
        suggest(h)
    assert not h.title_client.calls


def test_title_records_denial_if_owner_deletes_session_before_send(title):
    h = title
    request = h.title_client.request_json

    def delete(*args, **kwargs):
        h.messages.delete_session(h.context.conversation_session_id)
        return request(*args, **kwargs)

    h.title_client.request_json = delete
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        suggest(h)
    with h.sessions() as db:
        assert "source_not_readable" in db.scalars(select(NetworkPolicyAuditRow.outcome)).all()
    assert not h.title_client.calls


@pytest.mark.parametrize("title", ["answer_only"], indirect=True)
def test_title_requires_original_title_purpose_admission(title):
    with pytest.raises(NetworkPolicyError):
        suggest(title)
    assert not title.title_client.calls


def test_real_title_route_returns_published_title_and_sanitized_denial(title):
    h = title
    app = FastAPI()
    app.include_router(sessions_api.router)
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[require_flag("conversation_title_generation_v1")] = lambda: None
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: h.principal
    app.dependency_overrides[sessions_api.get_session_message_service] = lambda: h.messages
    app.dependency_overrides[sessions_api.get_conversation_title_service] = lambda: h.title_service
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(state_sessions=h.sessions)
    app.dependency_overrides[get_settings] = lambda: h.settings
    path = f"/api/sessions/{h.context.conversation_session_id}/title-suggestion"
    with TestClient(app) as client:
        response = client.post(path, json={"first_message": h.prepared.request.message})
        assert response.status_code == 200
        assert response.json() == {"title": "Synthetic title", "source": "model"}
        response = client.post(path, json={"first_message": "Private unadmitted text"})
        assert response.status_code == 409
        assert response.json() == {"detail": {"code": "network_title_source_unavailable"}}
        assert len(h.title_client.calls) == 1
        session_id = h.context.conversation_session_id
        title_before = next(
            s.title for s in h.messages.list_sessions() if s.session_id == session_id
        )
        path = f"/api/sessions/{session_id}/generated-title"

        def generate():
            return client.post(
                path,
                params={"expected_title": title_before},
                json={"first_message": h.prepared.request.message},
            )

        assert generate().json()["title"] == "Synthetic title"
        assert (
            next(s.title for s in h.messages.list_sessions() if s.session_id == session_id)
            == "Synthetic title"
        )
        h.messages.rename_session(session_id, "人工标题")
        assert generate().json()["title"] == "人工标题"


@pytest.mark.parametrize(
    "change", ["pending", "missing_metadata", "assistant_hash", "other_owner", "derived_user"]
)
def test_title_requires_completed_owned_first_turn_metadata(title, change):
    h = title
    messages = h.messages.list_messages(h.context.conversation_session_id, limit=2)
    if change == "pending":
        messages = messages[:1]
    elif change == "missing_metadata":
        messages[1] = replace(messages[1], structured_result=None)
    elif change == "assistant_hash":
        messages[1] = replace(messages[1], content="changed")
    elif change == "other_owner":
        messages[0] = replace(messages[0], actor_id="other")
    else:
        metadata = h.metadata.copy()
        metadata["sources"]["conversation_sources"][0]["parents"] = [
            h.first.user_source.model_dump()
        ]
        messages[1] = replace(
            messages[1], structured_result={NETWORK_MESSAGE_SOURCES_KEY: metadata}
        )
    with pytest.raises(NetworkPolicyError):
        api._first_turn_sources(
            messages,
            h.context.conversation_session_id,
            h.actor.actor_id,
            h.prepared.request.message,
        )
    assert not h.title_client.calls
