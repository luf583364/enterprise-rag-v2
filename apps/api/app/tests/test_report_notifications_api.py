from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.report_notifications import (
    get_report_notification_service,
    require_report_notification_read,
    router,
)
from app.tests.test_report_in_app_delivery import NOW, _actor, _fixture


def test_notification_api_lists_minimal_body_and_securely_opens(tmp_path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    assert fixture.snapshot.creator_provenance.actor_ref != "recipient-1"
    fixture.authorization.allowed.add("recipient-1")
    fixture.scope.allowed.add("recipient-1")
    fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_report_notification_service] = lambda: fixture.service
    app.dependency_overrides[require_report_notification_read] = lambda: _actor("recipient-1")

    with TestClient(app) as client:
        listed = client.get("/api/report-notifications")
        delivery_id = listed.json()["items"][0]["delivery_record_id"]
        opened = client.post(f"/api/report-notifications/{delivery_id}/open")
        content = client.get(opened.json()["secure_report_path"])

    assert listed.status_code == 200
    assert listed.json()["unread_count"] == 1
    assert set(listed.json()["items"][0]["body"]) == {
        "report_name",
        "period",
        "data_as_of",
        "status",
        "material_limitations",
        "secure_link",
    }
    assert opened.status_code == 200
    assert opened.json()["notification"]["opened_at"] is not None
    assert content.status_code == 200
    assert content.text == "<html>canonical</html>"
    assert content.headers["content-security-policy"].startswith("default-src 'none'")


def test_notification_open_denies_after_scope_revocation(tmp_path) -> None:
    fixture = _fixture(tmp_path, recipients=("recipient-1",))
    fixture.authorization.allowed.add("recipient-1")
    fixture.scope.allowed.add("recipient-1")
    result = fixture.service.deliver_generated(run_id=fixture.run.run_id, delivered_at=NOW)
    fixture.scope.allowed.clear()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_report_notification_service] = lambda: fixture.service
    app.dependency_overrides[require_report_notification_read] = lambda: _actor("recipient-1")

    with TestClient(app) as client:
        response = client.post(
            f"/api/report-notifications/{result.deliveries[0].delivery_record_id}/open"
        )
        content = client.get(
            f"/api/report-notifications/{result.deliveries[0].delivery_record_id}/content"
        )

    assert response.status_code == 403
    assert content.status_code == 403
