from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.infrastructure.persistence.tables import ExportArtifactRow
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
)


def test_same_role_non_owner_is_denied_persisted_and_audited(tmp_path):
    container, snapshot, sessions, outbox = export_context(tmp_path, role="finance")
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal("reader")
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        response = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "csv", "role": "viewer", "created_by": "reader"},
        )

    assert response.status_code == 403
    assert not (tmp_path / "exports").exists()
    with sessions() as session:
        assert session.scalar(select(ExportArtifactRow)) is None
    audit = outbox.pending()[-1]["payload"]
    assert audit["outcome"] == "denied"
    assert audit["reason"] == "report.export:ownership_mismatch"


def test_authorized_export_downloads_with_chinese_filename(tmp_path):
    container, snapshot, _, outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        created = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "markdown", "role": "system", "created_by": "owner"},
        )
        artifact = created.json()
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "other-analyst"
        )
        denied_download = client.get(
            f"/api/reports/{snapshot.report_id}/export/{artifact['artifact_id']}/download"
        )
        app.dependency_overrides[require_authenticated_or_api_key] = report_principal
        downloaded = client.get(
            f"/api/reports/{snapshot.report_id}/export/{artifact['artifact_id']}/download"
        )

    assert created.status_code == 200
    assert "file_path" not in artifact
    assert artifact["artifact_requested_by"] == "owner"
    assert artifact["artifact_sha256"]
    assert artifact["render_input_hash"]
    assert denied_download.status_code == 403
    assert downloaded.status_code == 200
    assert "filename*=utf-8''" in downloaded.headers["content-disposition"].lower()
    assert "%E9%94%80%E5%94%AE" in downloaded.headers["content-disposition"]
    assert "33775.89" in downloaded.content.decode("utf-8")
    assert [item["payload"]["query_type"] for item in outbox.pending()] == [
        "report.export_requested",
        "report.export_ready",
        "report.access_denied",
        "report.download",
    ]


def test_historical_artifact_without_new_provenance_remains_downloadable(tmp_path):
    container, snapshot, sessions, _ = export_context(tmp_path)
    rendered = ExportRenderer().render(snapshot, ExportFormat.markdown)
    export_dir = tmp_path / "exports"
    export_dir.mkdir()
    artifact_id = "legacy-artifact"
    path = export_dir / f"{artifact_id}-{rendered.filename}"
    path.write_bytes(rendered.content)
    with sessions() as session:
        session.add(
            ExportArtifactRow(
                artifact_id=artifact_id,
                report_id=snapshot.report_id,
                format="markdown",
                file_path=str(path),
                file_size_bytes=len(rendered.content),
                content_hash=snapshot.content_hash,
                created_at=datetime.now().astimezone().isoformat(),
                created_by="legacy-owner-name",
                row_count=rendered.row_count,
                status="ready",
            )
        )
        session.commit()

    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization
    with TestClient(app) as client:
        response = client.get(f"/api/reports/{snapshot.report_id}/export/{artifact_id}/download")

    assert response.status_code == 200
    assert response.content == rendered.content
