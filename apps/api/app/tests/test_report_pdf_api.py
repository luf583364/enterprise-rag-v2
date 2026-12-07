from __future__ import annotations

from types import SimpleNamespace

import fitz
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.application.reporting.report_service import ReportService
from app.domain.identity.models import UserRole
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.persistence.tables import ExportArtifactRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
)


class ControlledPdfRenderer:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def render(self, html: str, *, expected_text: list[str] | None = None) -> bytes:
        self.calls += 1
        if self.fail:
            raise RuntimeError("controlled renderer failure with secret details")
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Sales report 33775.89")
        content = document.tobytes()
        document.close()
        return content


def _pdf_enabled(container, renderer: ControlledPdfRenderer) -> None:
    container.report_pdf_enabled = True
    container.report_pdf_renderer = renderer
    container.report_pdf_max_detail_rows = 2_000
    container.report_pdf_max_file_size_bytes = 5 * 1024 * 1024


def test_pdf_feature_flag_is_off_by_default_and_audited(tmp_path):
    container, snapshot, sessions, outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        response = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf"},
        )

    assert response.status_code == 400
    assert "未启用" in response.json()["detail"]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ExportArtifactRow)) == 0
    assert "pdf_feature_disabled" in [item["payload"]["reason"] for item in outbox.pending()]


def test_pdf_export_runs_in_background_persists_and_reuses_ready_artifact(tmp_path):
    container, snapshot, sessions, outbox = export_context(tmp_path)
    renderer = ControlledPdfRenderer()
    _pdf_enabled(container, renderer)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        first = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf"},
        )
        assert first.status_code == 202
        queued = first.json()
        status = client.get(f"/api/reports/{snapshot.report_id}/export/{queued['artifact_id']}")
        download = client.get(
            f"/api/reports/{snapshot.report_id}/export/{queued['artifact_id']}/download"
        )
        reused = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf"},
        )

    assert queued["status"] == "queued"
    assert "file_path" not in queued
    assert status.status_code == 200
    assert status.json()["status"] == "ready"
    assert status.json()["artifact_sha256"]
    assert download.status_code == 200
    assert download.content.startswith(b"%PDF-")
    assert reused.status_code == 200
    assert reused.json()["artifact_id"] == queued["artifact_id"]
    assert renderer.calls == 1
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ExportArtifactRow)) == 1
    reasons = [item["payload"]["reason"] for item in outbox.pending()]
    assert "export_queued" in reasons
    assert "export_ready" in reasons
    assert "idempotent_ready_reuse" in reasons


def test_failed_pdf_is_sanitized_retryable_and_does_not_break_xlsx(tmp_path):
    container, snapshot, _sessions, _outbox = export_context(tmp_path)
    renderer = ControlledPdfRenderer(fail=True)
    _pdf_enabled(container, renderer)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        failed_request = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf"},
        )
        artifact_id = failed_request.json()["artifact_id"]
        failed = client.get(f"/api/reports/{snapshot.report_id}/export/{artifact_id}")
        xlsx = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "xlsx"},
        )
        renderer.fail = False
        retry = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf"},
        )
        ready = client.get(f"/api/reports/{snapshot.report_id}/export/{artifact_id}")

    assert failed_request.status_code == 202
    assert failed.json()["status"] == "failed"
    assert failed.json()["error_message"] == "PDF 生成失败，请稍后重试"
    assert "secret" not in failed.text
    assert xlsx.status_code == 200
    assert xlsx.json()["status"] == "ready"
    assert retry.status_code == 202
    assert retry.json()["artifact_id"] == artifact_id
    assert ready.json()["status"] == "ready"


def test_ready_pdf_survives_container_restart_and_access_is_owner_scoped(tmp_path):
    container, snapshot, sessions, _outbox = export_context(tmp_path)
    _pdf_enabled(container, ControlledPdfRenderer())
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        created = client.post(
            f"/api/reports/{snapshot.report_id}/export", json={"format": "pdf"}
        ).json()

    restarted = SimpleNamespace(
        report_service=ReportService(SqliteReportStore(sessions)),
        state_sessions=sessions,
        outbox=SqliteOutboxStore(sessions),
        release_id="release-test",
        report_export_dir=container.report_export_dir,
    )
    restarted_app = create_app()
    restarted_app.dependency_overrides[get_container] = lambda: restarted
    restarted_app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    restarted_app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    restarted_app.dependency_overrides[require_report_read] = report_authorization
    restarted_app.dependency_overrides[require_report_export] = report_authorization
    with TestClient(restarted_app) as client:
        status = client.get(f"/api/reports/{snapshot.report_id}/export/{created['artifact_id']}")
        download = client.get(
            f"/api/reports/{snapshot.report_id}/export/{created['artifact_id']}/download"
        )

    assert status.status_code == 200
    assert status.json()["status"] == "ready"
    assert download.status_code == 200

    restarted_app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
        "other-user", UserRole.ANALYST
    )
    with TestClient(restarted_app) as client:
        denied = client.get(f"/api/reports/{snapshot.report_id}/export/{created['artifact_id']}")
    assert denied.status_code == 403
