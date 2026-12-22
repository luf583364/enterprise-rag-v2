"""Global audit reads retain exact ownership binding for persisted conversations."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service, require_authenticated
from app.api.observability import _query_conversation, router
from app.application.bootstrap.container import get_container
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.core.flags import require_flag
from app.domain.authorization.capabilities import AUDIT_READ_CAPABILITY
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.observability.models import QueryLogRecord
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore


def _actor(*, admin: bool = True) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="admin" if admin else "employee",
        actor_username="admin" if admin else "employee",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",) if admin else ("viewer",),
        capability_keys=frozenset({AUDIT_READ_CAPABILITY}) if admin else frozenset(),
        authorization_revision=1,
    )


def _client(container, *, admin: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    actor = _actor(admin=admin)
    principal = IdentityPrincipal(
        user_id=actor.actor_id,
        username=actor.actor_username,
        display_name=actor.actor_username,
        email=None,
        department=None,
        role=UserRole.ADMIN if admin else UserRole.VIEWER,
        must_change_password=False,
        session_id="authenticated-session",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    def require(context, capability):
        if not context.has_capability(capability):
            raise CapabilityDenied((capability,))
        return context

    app.dependency_overrides[require_flag("observability")] = lambda: None
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated] = lambda: principal
    app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        authorization=SimpleNamespace(resolve=lambda _: actor, require=require),
    )
    return TestClient(app)


@pytest.fixture
def conversation(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'sessions.db').as_posix()}")
    init_db(engine)
    store = SqliteSessionMessageStore(make_session_factory(engine))
    service = SessionMessageService(store, actor_id="employee", owned_mode=True)
    service.create_session(session_type="dialogue", title="HR", session_id="hr-session")
    service.append_message("hr-session", role="user", content="What is the leave policy?")
    service.append_message(
        "hr-session",
        role="assistant",
        content="The complete answer. " * 40,
        request_id="employee-request",
    )
    sink = JsonlSink(tmp_path / "logs")
    record = QueryLogRecord(
        request_id="employee-request",
        route="doc",
        query_type="document_rag_primary",
        latency_ms=12,
        actor_id="employee",
        actor_username="zhangsan",
        actor_department="HR",
        session_id="hr-session",
        answer_preview="short preview",
    )
    sink.record_query(record)
    yield SimpleNamespace(observability_sink=sink, session_message_store=store), record, service
    engine.dispose()


def test_admin_reads_other_accounts_full_persisted_question_and_answer(conversation):
    container, record, _service = conversation
    with _client(container) as client:
        listing = client.get("/api/observability/queries")
        detail = client.get(f"/api/observability/queries/{record.request_id}")
    assert listing.status_code == detail.status_code == 200
    assert listing.json()[0]["actor_id"] == "employee"
    assert detail.json()["conversation"] == {
        "question": "What is the leave policy?",
        "answer": "The complete answer. " * 40,
    }
    assert detail.json()["query"]["answer_preview"] == "short preview"


@pytest.mark.parametrize("path", ["/queries", "/queries/employee-request", "/query-actors"])
def test_ordinary_account_cannot_read_global_audit_even_for_own_request(conversation, path):
    container, _record, _service = conversation
    with _client(container, admin=False) as client:
        response = client.get(f"/api/observability{path}")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CAPABILITY_DENIED"


@pytest.mark.parametrize(
    "changes",
    [
        {"actor_id": None},
        {"session_id": None},
        {"actor_id": "other-owner"},
        {"session_id": "missing-session"},
        {"request_id": "not-the-assistant-request"},
    ],
)
def test_missing_or_inexact_binding_never_guesses_a_conversation(conversation, changes):
    container, record, _service = conversation
    assert (
        _query_conversation(
            record.model_copy(update=changes),
            actor=_actor(),
            container=container,
        )
        is None
    )


def test_deleted_session_and_restricted_reader_return_no_conversation(conversation):
    container, record, service = conversation
    assert _query_conversation(record, actor=_actor(admin=False), container=container) is None
    service.delete_session("hr-session")
    assert _query_conversation(record, actor=_actor(), container=container) is None


def test_structured_answer_reads_display_text_without_internal_metadata(conversation):
    container, record, service = conversation
    service.append_message("hr-session", role="user", content="Explain the entitlement.")
    service.append_message(
        "hr-session",
        role="assistant",
        content="",
        request_id="structured-request",
        structured_result={
            "answer_view_model": {
                "blocks": [{"kind": "summary", "headline": "Entitlement", "body": "Twenty days."}],
                "private_binding": "DO_NOT_EXPOSE",
            },
            "internal_trace": "DO_NOT_EXPOSE",
        },
    )
    payload = _query_conversation(
        record.model_copy(update={"request_id": "structured-request"}),
        actor=_actor(),
        container=container,
    )
    assert payload == {
        "question": "Explain the entitlement.",
        "answer": "Entitlement\nTwenty days.",
    }


def test_detail_remains_available_outside_global_list_window(conversation):
    container, record, _service = conversation
    for index in range(1001):
        container.observability_sink.record_query(
            record.model_copy(
                update={
                    "request_id": f"later-{index}",
                    "actor_id": "busy-account",
                    "ts": "9999-01-01T00:00:00+00:00",
                }
            )
        )
    assert all(
        item.request_id != record.request_id
        for item in container.observability_sink.read_queries(limit=1000)
    )
    with _client(container) as client:
        response = client.get(f"/api/observability/queries/{record.request_id}")
    assert response.status_code == 200
    assert response.json()["conversation"]["question"] == "What is the leave policy?"


def test_legacy_record_without_actor_keeps_preview_and_returns_null(conversation):
    container, record, _service = conversation
    container.observability_sink.record_query(
        record.model_copy(
            update={
                "request_id": "legacy-request",
                "actor_id": None,
                "session_id": None,
            }
        )
    )
    with _client(container) as client:
        response = client.get("/api/observability/queries/legacy-request")
    assert response.status_code == 200
    assert response.json()["conversation"] is None
    assert response.json()["query"]["answer_preview"] == "short preview"
