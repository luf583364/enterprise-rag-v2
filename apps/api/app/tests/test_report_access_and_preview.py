from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.container import get_container
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.tables import ReportSnapshotRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
)


def test_report_endpoints_require_authentication(tmp_path):
    container, snapshot, _, _ = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    with TestClient(app) as client:
        assert client.get("/api/reports").status_code == 401
        assert client.get(f"/api/reports/{snapshot.report_id}").status_code == 401
        assert client.get(f"/api/reports/{snapshot.report_id}/preview").status_code == 401


def test_same_role_users_cannot_read_or_preview_each_others_reports(tmp_path):
    container, snapshot, _, outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
        "other-analyst"
    )
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        detail = client.get(f"/api/reports/{snapshot.report_id}")
        preview = client.get(f"/api/reports/{snapshot.report_id}/preview")
        visible = client.get("/api/reports")

    assert detail.status_code == 403
    assert preview.status_code == 403
    assert visible.status_code == 200
    assert visible.json() == []
    denied = [item["payload"] for item in outbox.pending()]
    assert [item["query_type"] for item in denied] == [
        "report.access_denied",
        "report.access_denied",
    ]
    assert all(item["outcome"] == "denied" for item in denied)


def test_owner_and_admin_can_preview_and_preview_is_audited(tmp_path):
    container, snapshot, _, outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        owner = client.get(f"/api/reports/{snapshot.report_id}/preview")
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "administrator", UserRole.ADMIN
        )
        admin = client.get(f"/api/reports/{snapshot.report_id}/preview")

    assert owner.status_code == 200
    assert admin.status_code == 200
    assert owner.json()["detail"]["preview_rows"] == []
    assert owner.json()["detail"]["available"] is False
    assert "lineage" not in owner.json()
    assert "knowledge_enrichment" not in owner.json()["executive_summary"]
    assert set(owner.json()["source"]) <= {
        "source_profile",
        "source_name",
        "source_version",
        "data_as_of",
        "production_binding_enabled",
    }
    assert [item["payload"]["query_type"] for item in outbox.pending()] == [
        "report.preview",
        "report.preview",
    ]


def test_unreliable_historical_creator_is_admin_only(tmp_path):
    container, snapshot, sessions, _ = export_context(tmp_path)
    # The persisted historical string is not a current stable user id.
    with sessions() as session:
        row = session.get(ReportSnapshotRow, snapshot.report_id)
        assert row is not None
        row.created_by = "legacy-display-name"
        session.commit()

    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization
    with TestClient(app) as client:
        non_admin = client.get(f"/api/reports/{snapshot.report_id}")
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "administrator", UserRole.ADMIN
        )
        admin = client.get(f"/api/reports/{snapshot.report_id}")

    assert non_admin.status_code == 403
    assert admin.status_code == 200
