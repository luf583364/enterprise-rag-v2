"""Local HTTP/privacy checks; no enterprise connections or model calls."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import data_platform as api
from app.core.config import get_settings
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID


@pytest.fixture
def contact_api():
    calls, audit = [], []
    state = NS(
        rows=[("EP_SYNTHETIC", "Synthetic driver", "000-0000")],
        deny=False,
        revision=1,
        change=False,
        audit_fails=False,
        enabled=True,
        revoked=False,
    )
    actor = NS(actor_id="test-actor", authorization_revision=1)

    def authorize(**kwargs):
        if state.deny:
            raise PermissionError()
        return NS(source_id=LF_LOGISTICS_SOURCE_ID, definition_hash="hash", revision=state.revision)

    def execute(query):
        calls.append(query)
        if state.change:
            state.revision += 1
        return state.rows

    def record(**kwargs):
        audit.append(kwargs)
        if state.audit_fails:
            raise RuntimeError("audit failed")

    container = NS(
        driver_contact_executor=NS(execute=execute),
        driver_contact_closure=NS(detail_source_versions=lambda *_: {"logistics": "v1"}),
        data_query_audit=record,
        data_query_rule_service=NS(require_query=authorize),
    )
    identities = NS(
        store=NS(
            get_session=lambda _: NS(
                user_id=actor.actor_id,
                revoked_at=datetime.now(UTC) if state.revoked else None,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        ),
        authorization=NS(resolve=lambda _: actor),
    )
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides.update(
        {
            api.get_container: lambda: container,
            api.get_identity_service: lambda: identities,
            api.query_actor: lambda: actor,
            api.require_authenticated: lambda: NS(session_id="synthetic-session"),
            get_settings: lambda: NS(
                flags=NS(controlled_data_api_v1=True, product_linkage_v1=state.enabled)
            ),
        }
    )
    with TestClient(app) as client:
        yield client, state, calls, audit


def submit(client, **kwargs):
    return client.post(
        "/api/data/logistics/driver-contact", json={"shipment_number": "EP_SYNTHETIC", **kwargs}
    )


def test_contact_is_separate_no_store_and_audit_contains_no_contact(contact_api):
    client, state, calls, audit = contact_api
    response = submit(client)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store, private"
    assert response.json()["driver_phone"] == "000-0000"
    assert len(calls) == 1 and calls[0].params == ("EP_SYNTHETIC",)
    assert [x["outcome"] for x in audit] == ["started", "delivered"]
    assert all(len(x["subject_ref"]) == 64 for x in audit)
    assert not any(
        value in str(audit) for value in ("Synthetic driver", "000-0000", "EP_SYNTHETIC")
    )


@pytest.mark.parametrize(
    "setting,status", [("deny", 403), ("revoked", 403), ("audit_fails", 503), ("enabled", 503)]
)
def test_contact_closed_before_query(contact_api, setting, status):
    client, state, calls, audit = contact_api
    setattr(state, setting, setting != "enabled")
    response = submit(client)
    assert response.status_code == status, response.text
    assert not calls and "000-0000" not in response.text


def test_contact_revalidates_after_sql(contact_api):
    client, state, calls, audit = contact_api
    state.change = True
    response = submit(client)
    assert response.status_code == 403 and len(calls) == 1
    assert "000-0000" not in response.text and audit[-1]["outcome"] == "denied"


@pytest.mark.parametrize(
    "rows,status,outcome",
    [
        ([], 200, "not_found"),
        ([("EP_SYNTHETIC", None, None)], 200, "not_registered"),
        ([("EP_OTHER", "other", "123")], 409, None),
        ([("EP_SYNTHETIC", "a", "1"), ("EP_SYNTHETIC", "b", "2")], 409, None),
    ],
)
def test_contact_empty_and_conflict_are_distinct(contact_api, rows, status, outcome):
    client, state, calls, audit = contact_api
    state.rows = rows
    response = submit(client)
    assert response.status_code == status, response.text
    if outcome:
        assert response.json()["outcome"] == outcome


def test_contact_rejects_sql_input_and_extra_fields(contact_api):
    client, _, calls, _ = contact_api
    assert submit(client, shipment_number="' OR 1=1").status_code == 422
    assert submit(client, source="sales").status_code == 422
    assert not calls
