"""List available tasks without granting access to invalid historical tasks."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import bounded_agent as api
from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration.bounded_agent_progress import publish_progress
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.session_store import SessionNotFound
from app.schemas.chat import ChatRequest


@pytest.fixture
def listing(tmp_path, monkeypatch):
    settings = SimpleNamespace(office_artifact_root=tmp_path / "office")
    store = online.store_for(settings)
    principal = SimpleNamespace(user_id="owner", session_id="auth")

    def create(actor, session, correlation):
        request = ChatRequest(
            message="private input",
            session_id=session,
            client_correlation_id=correlation,
            expected_session_revision=0,
        )
        state, _ = store.bind(actor, request, 300)
        return store.update(state["run_id"], status="completed")

    old = create("owner", "owned", "old")
    current = create("owner", "owned", "current")
    foreign_actor = create("other-owner", "owned", "foreign-actor")
    foreign_session = create("owner", "other-session", "foreign-session")

    def current_revision(session):
        if session != "owned":
            raise SessionNotFound(session)
        return 0

    identities = SimpleNamespace(
        store=SimpleNamespace(
            get_session=lambda _: SimpleNamespace(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
        authorization=SimpleNamespace(resolve=lambda _: SimpleNamespace()),
    )
    container = SimpleNamespace()
    service = SimpleNamespace(current_revision=current_revision)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "get_container", lambda: container)
    monkeypatch.setattr(api, "get_identity_service", lambda _: identities)
    monkeypatch.setattr(api, "sessions", lambda *args: service)
    monkeypatch.setattr(online, "sessions", lambda *args: service)
    monkeypatch.setattr(api, "guard", online.guard)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_authenticated] = lambda: principal
    app.dependency_overrides[api.router.dependencies[0].dependency] = lambda: None
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            store=store,
            old=old,
            current=current,
            container=container,
            identities=identities,
            foreign_actor=foreign_actor,
            foreign_session=foreign_session,
        )


@pytest.mark.parametrize(
    "failure,status",
    [
        ("revoked_rule", 403),
        ("disabled_rule_catalog", 403),
        ("removed_attachment", 404),
        ("changed_rule", 409),
    ],
)
def test_inaccessible_old_task_does_not_hide_current_task(listing, failure, status):
    h = listing
    if failure == "removed_attachment":
        h.store.update(h.old["run_id"], sources={"old-attachment": {}})

        def read_attachment(*args, **kwargs):
            raise ChatAttachmentNotFound("removed")

        h.container.chat_attachment_store = SimpleNamespace(read_owned_original=read_attachment)
    else:
        h.store.update(h.old["run_id"], rules={"old-rule": "original-hash"})

        def require_query(**kwargs):
            if failure == "revoked_rule":
                raise PermissionError("data_query_rule_forbidden")
            return SimpleNamespace(definition_hash="changed-hash")

        h.container.data_query_rule_service = (
            None
            if failure == "disabled_rule_catalog"
            else SimpleNamespace(require_query=require_query)
        )

    response = h.client.get(api.router.prefix, params={"session_id": "owned"})
    assert response.status_code == 200
    assert [item["run_id"] for item in response.json()] == [h.current["run_id"]]
    assert not {"payload", "sources", "rules", "transcript", "files"} & response.json()[0].keys()

    # Listing filters the inaccessible task; its protected operations still refuse access.
    for method, suffix in [
        ("GET", ""),
        ("GET", "/events"),
        ("POST", "/resume"),
        ("GET", "/files/missing"),
    ]:
        denied = h.client.request(method, f"{api.router.prefix}/{h.old['run_id']}{suffix}")
        assert denied.status_code == status


def test_task_list_preserves_user_and_session_isolation(listing):
    h = listing
    response = h.client.get(api.router.prefix, params={"session_id": "owned"})
    assert response.status_code == 200
    assert [item["run_id"] for item in response.json()] == [h.old["run_id"], h.current["run_id"]]
    assert (
        h.client.get(api.router.prefix, params={"session_id": "other-session"}).status_code == 404
    )
    for state in (h.foreign_actor, h.foreign_session):
        assert h.client.get(f"{api.router.prefix}/{state['run_id']}").status_code == 404


def test_operation_metadata_survives_owned_run_and_event_replay(listing, monkeypatch):
    run_id = listing.current["run_id"]
    granted = True

    def require_query(*, actor, rule_id):
        assert rule_id == "monthly-sales"
        if not granted:
            raise PermissionError("data_query_rule_forbidden")
        return SimpleNamespace(definition_hash="pinned")

    listing.container.data_query_rule_service = SimpleNamespace(require_query=require_query)
    listing.store.update(run_id, rules={"monthly-sales": "pinned"}, status="running")
    listing.store.append(
        run_id,
        {
            "type": "start",
            "request_id": "request-1",
            "session_id": "owned",
            "timestamp": "2026-11-30T00:00:00Z",
        },
    )
    operation = dict(
        operation_id="op-0123456789abcdef",
        kind="query",
        label="查询指标",
        status="completed",
        actor="sales",
        parent_operation_id="op-fedcba9876543210",
        tool_name="fixed_monthly_query",
    )
    publish_progress(
        listing.store, run_id, "request-1", "delivery", "completed", operation=operation
    )
    listing.store.update(run_id, status="completed")
    path = f"{api.router.prefix}/{run_id}"
    detail = listing.client.get(path)
    replay = listing.client.get(path + "/events", params={"after": 1})
    assert detail.status_code == replay.status_code == 200
    (frame,) = [
        json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith("data: ")
    ]
    assert frame["type"] == "task_progress"
    progress = detail.json()["execution_progress"]
    assert progress == frame["progress"]
    assert progress["agent_run_id"] == detail.json()["run_id"] == run_id
    assert progress["request_id"] == detail.json()["request_id"] == "request-1"
    (child,) = progress["operations"]
    assert {key: child[key] for key in operation} == operation

    with monkeypatch.context() as foreign:
        foreign.setitem(
            listing.client.app.dependency_overrides,
            api.require_authenticated,
            lambda: SimpleNamespace(user_id="sales", session_id="auth"),
        )
        for endpoint in (path, path + "/events"):
            assert listing.client.get(endpoint).status_code == 404
    granted = False
    for endpoint in (path, path + "/events"):
        denied = listing.client.get(endpoint)
        assert denied.status_code == 403
        assert operation["tool_name"] not in denied.text


@pytest.mark.parametrize("status", [401, 500])
def test_task_listing_does_not_suppress_authentication_or_internal_errors(
    listing, monkeypatch, status
):
    def unavailable(*args):
        raise HTTPException(status, "unexpected_failure")

    monkeypatch.setattr(api, "guard", unavailable)
    response = listing.client.get(api.router.prefix, params={"session_id": "owned"})
    assert response.status_code == status


def test_task_listing_does_not_suppress_unexpected_non_http_errors(listing, monkeypatch):
    def broken(*args):
        raise RuntimeError("unexpected storage failure")

    monkeypatch.setattr(api, "guard", broken)
    with pytest.raises(RuntimeError, match="unexpected storage failure"):
        listing.client.get(api.router.prefix, params={"session_id": "owned"})
