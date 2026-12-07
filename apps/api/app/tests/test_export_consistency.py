from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.domain.reporting.export_renderer import (
    ExportFormat,
    ExportRenderer,
    SnapshotHashMismatch,
)
from app.infrastructure.persistence.tables import ExportArtifactRow, ReportSnapshotRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
    sample_snapshot,
)


def test_renderer_rejects_tampered_snapshot_hash():
    snapshot = sample_snapshot().model_copy(update={"content_hash": "0" * 64})
    try:
        ExportRenderer().render(snapshot, ExportFormat.csv)
    except SnapshotHashMismatch as exc:
        assert "一致性校验失败" in str(exc)
    else:
        raise AssertionError("tampered snapshot must be rejected")


def test_api_rejects_tampered_hash_and_pdf_with_audit_no_artifact(tmp_path):
    container, snapshot, sessions, outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        pdf = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "pdf", "role": "system"},
        )
        with sessions() as session:
            session.get(ReportSnapshotRow, snapshot.report_id).content_hash = "bad"
            session.commit()
        tampered = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "csv", "role": "system"},
        )

    assert pdf.status_code == 400
    assert "未启用" in pdf.json()["detail"]
    assert tampered.status_code == 409
    assert tampered.json()["detail"] == {
        "code": "REPORT_SNAPSHOT_INTEGRITY_FAILED",
        "message": "报告完整性校验失败，当前不可查看或导出",
    }
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ExportArtifactRow)) == 0
    audits = [item["payload"] for item in outbox.pending()]
    assert [item["reason"] for item in audits] == [
        "format:pdf",
        "pdf_feature_disabled",
        "IMMUTABLE_FIELD_MUTATED",
    ]
