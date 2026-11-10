from __future__ import annotations

from urllib.parse import quote

from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.tables import ReportSnapshotRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
)
from app.tests.test_report_snapshot_v4_projection import _v4


class ReportScopeDecision:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed
        self.actions: list[str] = []

    def is_currently_authorized(self, *, actor, snapshot, action: str) -> bool:
        self.actions.append(action)
        return self.allowed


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


def test_v4_scope_is_revalidated_for_list_detail_preview_export_and_archive(tmp_path):
    container, _, _, _ = export_context(tmp_path)
    report, *_ = _v4()
    stored = container.report_service.save_snapshot_v4(
        report,
        canonical_html=b"<html><body>governed preview</body></html>",
        template_id="sales_analysis_v1",
        template_version="1.0.0",
        renderer_version="report-renderer-2.0.0",
    ).snapshot
    scope = ReportScopeDecision(False)
    container.report_artifact_scope_revalidator = scope
    actor_id = stored.creator_provenance.actor_ref
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    def actor():
        return report_authorization(report_principal(actor_id))

    app.dependency_overrides[require_report_read] = actor
    app.dependency_overrides[require_report_export] = actor

    with TestClient(app) as client:
        center = client.get("/api/reports/center")
        detail = client.get(f"/api/reports/{stored.report_snapshot_id}")
        preview = client.get(f"/api/reports/{stored.report_snapshot_id}/preview.html")
        export = client.post(
            f"/api/reports/{stored.report_snapshot_id}/export",
            json={"format": "html"},
        )
        archive = client.post(
            f"/api/reports/{stored.report_snapshot_id}/archive",
            json={"archived": True},
        )

    assert center.status_code == 200
    assert all(
        item["latest"]["report_id"] != stored.report_snapshot_id for item in center.json()["items"]
    )
    assert [detail.status_code, preview.status_code, export.status_code, archive.status_code] == [
        403,
        403,
        403,
        403,
    ]
    assert {
        "report.list",
        "report.detail",
        "report.preview_html",
        "report.export",
        "report.archive",
    } <= set(scope.actions)


def test_v4_preview_uses_durable_html_and_legacy_center_rows_are_read_only(tmp_path):
    container, legacy, _, _ = export_context(tmp_path)
    report, *_ = _v4()
    stored = container.report_service.save_snapshot_v4(
        report,
        canonical_html=b"<!doctype html><title>durable V4</title>",
        template_id="sales_analysis_v1",
        template_version="1.0.0",
        renderer_version="report-renderer-2.0.0",
    ).snapshot
    container.report_artifact_scope_revalidator = ReportScopeDecision(True)
    actor_id = stored.creator_provenance.actor_ref
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    def actor():
        return report_authorization(report_principal(actor_id))

    app.dependency_overrides[require_report_read] = actor
    app.dependency_overrides[require_report_export] = actor

    with TestClient(app) as client:
        detail = client.get(f"/api/reports/{stored.report_snapshot_id}")
        listed = client.get("/api/reports")
        preview = client.get(
            f"/api/reports/{stored.report_snapshot_id}/preview.html",
            params={"revision": 1},
        )
        recovered = client.get(f"/api/reports/by-request/{stored.request_ref.request_id}")

        def owner():
            return report_authorization(report_principal("owner"))

        app.dependency_overrides[require_report_read] = owner
        app.dependency_overrides[require_report_export] = owner
        center = client.get("/api/reports/center")
        archive_legacy = client.post(
            f"/api/reports/{legacy.report_id}/archive", json={"archived": True}
        )

    assert detail.status_code == 200
    assert detail.json()["schema_version"] == "report-snapshot-summary.v4"
    assert "runtime_ref" not in detail.json()
    assert "creator_provenance" not in detail.json()
    public_v4 = next(
        item
        for item in listed.json()
        if item.get("report_snapshot_id") == stored.report_snapshot_id
    )
    assert public_v4["schema_version"] == "report-snapshot-summary.v4"
    assert "source_binding_versions" not in public_v4
    assert preview.status_code == 200
    assert preview.content == b"<!doctype html><title>durable V4</title>"
    assert recovered.status_code == 200
    assert recovered.json() == {
        "request_id": stored.request_ref.request_id,
        "report_id": stored.report_snapshot_id,
        "revision": 1,
        "status": "generated",
        "secure_report_path": (
            f"/api/reports/{quote(stored.report_snapshot_id, safe='')}/preview.html?revision=1"
        ),
    }
    legacy_rows = [
        item["latest"]
        for item in center.json()["items"]
        if item["latest"]["report_id"] == legacy.report_id
    ]
    assert legacy_rows and legacy_rows[0]["legacy_read_only"] is True
    assert archive_legacy.status_code == 409
