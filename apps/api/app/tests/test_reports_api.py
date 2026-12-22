from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.application.reporting.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.domain.reporting.snapshot import ReportRequest
from app.domain.reporting.snapshot_v4 import ReportSnapshotV4
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.main import create_app
from app.tests._report_export_fixtures import report_authorization, report_principal
from app.domain.identity.models import UserRole
from app.tests.test_report_snapshot_v4_projection import _v4
from scripts.seed_sales_smoke_db import seed_sales_smoke_db

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")


class FailingAnalytics:
    def execute(self, plan, *, role, data_as_of):
        raise RuntimeError("controlled analytics failure")


class CurrentReportScope:
    def __init__(self, *, allowed_actor: str) -> None:
        self.allowed_actor = allowed_actor
        self.actions: list[str] = []

    def is_currently_authorized(self, *, actor, snapshot, action: str) -> bool:
        self.actions.append(action)
        return (
            actor.actor_id == self.allowed_actor
            and snapshot.creator_provenance.actor_ref == self.allowed_actor
            and bool(snapshot.source_binding_versions)
            and bool(snapshot.dimension_definition_versions)
        )


class CapturingPdfRenderer:
    def __init__(self) -> None:
        self.html = b""

    def render(self, html: bytes, *, expected_text: list[str]) -> bytes:
        self.html = html
        assert expected_text
        return b"%PDF-1.7\nreport-center"


def test_background_job_pending_to_succeeded_and_history(tmp_path):
    container = _container(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        created = client.post("/api/reports/generate", json=_payload()).json()
        assert created["status"] == "pending"

        job = client.get(f"/api/reports/jobs/{created['job_id']}")
        assert job.status_code == 200
        assert job.json()["status"] == "succeeded"
        report_id = job.json()["report_id"]

        report = client.get(f"/api/reports/{report_id}")
        history = client.get("/api/reports", params={"report_type": "sales_summary"})

    assert report.status_code == 200
    assert report.json()["report_id"] == report_id
    assert history.status_code == 200
    assert [item["report_id"] for item in history.json()] == [report_id]
    assert report.json()["created_by"] == "owner"


def test_background_failure_is_pollable(tmp_path):
    container = _container(tmp_path, analytics=FailingAnalytics())
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        created = client.post("/api/reports/generate", json=_payload()).json()
        job = client.get(f"/api/reports/jobs/{created['job_id']}").json()

    assert job["status"] == "failed"
    assert job["report_id"] is None
    assert job["error"] == "controlled analytics failure"


def test_report_job_uses_server_identity_and_enforces_owner_or_admin(tmp_path):
    container = _container(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        created = client.post("/api/reports/generate", json=_payload()).json()
        assert created["report_request"]["requested_by"] == "owner"
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "other-analyst"
        )
        denied = client.get(f"/api/reports/jobs/{created['job_id']}")
        app.dependency_overrides[require_authenticated_or_api_key] = lambda: report_principal(
            "administrator", UserRole.ADMIN
        )
        admin = client.get(f"/api/reports/jobs/{created['job_id']}")

    assert denied.status_code == 403
    assert admin.status_code == 200


def test_unknown_job_and_report_return_404(tmp_path):
    container = _container(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        assert client.get("/api/reports/jobs/missing").status_code == 404
        assert client.get("/api/reports/missing").status_code == 404


def test_report_center_groups_v4_history_filters_and_archives(tmp_path):
    report, *_ = _v4()
    container = _container(tmp_path)
    actor_id = report.creator_provenance.actor_ref
    scope = CurrentReportScope(allowed_actor=actor_id)
    container.report_artifact_scope_revalidator = scope
    first = container.report_service.save_snapshot_v4(
        report,
        canonical_html=b"<html><body>revision 1</body></html>",
        template_id="sales_analysis_v1",
        template_version="1.0.0",
        renderer_version="report-renderer-2.0.0",
    ).snapshot
    changed = report.model_dump(exclude={"schema_version", "content_hash"})
    changed_presentation = report.presentation_snapshot.model_copy(
        update={
            "kpis": (
                report.presentation_snapshot.kpis[0].model_copy(
                    update={"display_value": "4", "raw_decimal_string": "4"}
                ),
                *report.presentation_snapshot.kpis[1:],
            )
        }
    )
    changed["presentation_snapshot"] = changed_presentation
    changed["request_ref"] = report.request_ref.model_copy(
        update={
            "request_id": "request-report-center-revision-2",
            "trace_id": "request-report-center-revision-2",
            "agent_run_id": "agent-run-report-center-revision-2",
            "query_envelope_hash": "2" * 64,
            "context_packet_id": "context-report-center-revision-2",
        }
    )
    second = container.report_service.save_snapshot_v4(
        ReportSnapshotV4.freeze(**changed),
        canonical_html=b"<html><body>revision 2</body></html>",
        template_id="sales_analysis_v1",
        template_version="1.0.0",
        renderer_version="report-renderer-2.0.0",
    ).snapshot
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_report_read] = lambda: report_authorization(
        report_principal(actor_id)
    )
    app.dependency_overrides[require_report_export] = lambda: report_authorization(
        report_principal(actor_id)
    )

    with TestClient(app) as client:
        page = client.get(
            "/api/reports/center",
            params={
                "family": "sales_standard_v1",
                "granularity": "month",
                "period_mode": "completed",
                "page": 1,
                "page_size": 1,
            },
        )
        archived = client.post(
            f"/api/reports/{second.report_snapshot_id}/archive",
            json={"archived": True},
        )
        archived_page = client.get("/api/reports/center", params={"archived": True})
        restored = client.post(
            f"/api/reports/{second.report_snapshot_id}/archive",
            json={"archived": False},
        )

    assert page.status_code == 200
    payload = page.json()
    assert payload["total_groups"] == 1
    assert payload["total_versions"] == 2
    assert [item["revision"] for item in payload["items"][0]["versions"]] == [2, 1]
    assert "content_hash" not in payload["items"][0]["latest"]
    assert payload["items"][0]["latest"]["legacy_read_only"] is False
    assert payload["items"][0]["title"].endswith("月报")
    assert archived.status_code == 200
    assert archived_page.json()["total_groups"] == 1
    assert all(item["is_archived"] for item in archived_page.json()["items"][0]["versions"])
    assert restored.json()["archived"] is False
    assert "report.list" in scope.actions
    assert first.revision == 1 and second.revision == 2


def test_v4_exports_recover_from_persisted_jobs_after_refresh(tmp_path):
    report, *_ = _v4()
    container = _container(tmp_path)
    actor_id = report.creator_provenance.actor_ref
    scope = CurrentReportScope(allowed_actor=actor_id)
    container.report_artifact_scope_revalidator = scope
    pdf = CapturingPdfRenderer()
    container.report_pdf_enabled = True
    container.report_pdf_renderer = pdf
    container.report_export_dir = tmp_path / "exports"
    stored = container.report_service.save_snapshot_v4(
        report,
        canonical_html=b"<html><body>durable canonical</body></html>",
        template_id="sales_analysis_v1",
        template_version="1.0.0",
        renderer_version="report-renderer-2.0.0",
    ).snapshot
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container

    def actor():
        return report_authorization(report_principal(actor_id))

    app.dependency_overrides[require_report_read] = actor
    app.dependency_overrides[require_report_export] = actor

    with TestClient(app) as client:
        queued = [
            client.post(
                f"/api/reports/{stored.report_snapshot_id}/export",
                params={"revision": stored.revision},
                json={"format": report_format},
            )
            for report_format in ("html", "pdf", "xlsx", "csv")
        ]
        jobs = client.get("/api/reports/export-jobs")
        by_format = {item["format"]: item for item in jobs.json()["items"]}
        status_response = client.get(
            f"/api/reports/{stored.report_snapshot_id}/export/{by_format['xlsx']['artifact_id']}"
        )
        downloaded = {
            report_format: client.get(
                f"/api/reports/{stored.report_snapshot_id}/export/"
                f"{by_format[report_format]['artifact_id']}/download"
            )
            for report_format in ("html", "pdf", "xlsx", "csv")
        }

    assert all(item.status_code == 202 for item in queued)
    assert all(item.json()["status"] == "queued" for item in queued)
    assert jobs.status_code == 200
    assert set(by_format) == {"html", "pdf", "xlsx", "csv"}
    assert all(item["status"] == "ready" for item in by_format.values())
    assert all(item["report_revision"] == 1 for item in by_format.values())
    assert all(item["report_title"] == "2022年6月销售经营月报" for item in by_format.values())
    assert status_response.json()["status"] == "ready"
    assert all(item.status_code == 200 for item in downloaded.values())
    for fmt, response in downloaded.items():
        filename = f"2022年6月销售经营月报_r1.{fmt}"
        assert unquote(response.headers["content-disposition"]).endswith(filename)
        assert (
            container.report_export_dir / f"{by_format[fmt]['artifact_id']}-{filename}"
        ).is_file()
    assert downloaded["html"].content == b"<html><body>durable canonical</body></html>"
    assert downloaded["pdf"].content.startswith(b"%PDF-1.7")
    assert downloaded["xlsx"].content.startswith(b"PK")
    assert b"120.50" in downloaded["csv"].content
    assert pdf.html == b"<html><body>durable canonical</body></html>"
    assert {
        "report.export",
        "report.export_jobs",
        "report.export_status",
        "report.download",
    } <= set(scope.actions)


def _container(tmp_path, analytics=None):
    engine = make_engine(f"sqlite:///{(tmp_path / 'reports-api.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    store = SqliteReportStore(sessions)
    if analytics is None:
        analytics_database = tmp_path / "sales-smoke.db"
        seed_sales_smoke_db(analytics_database)
        analytics = SmokeAnalyticsPlanExecutor(analytics_database)
    service = ReportService(
        store,
        analytics=analytics,
        clock=lambda: datetime(2026, 7, 14, 9, 0, tzinfo=SHANGHAI),
    )
    return SimpleNamespace(
        report_service=service,
        state_sessions=sessions,
        outbox=SqliteOutboxStore(sessions),
        release_id="release-test",
    )


def _payload() -> dict:
    return ReportRequest(
        report_type="sales_summary",
        period_type="month",
        anchor_date="2025-12-31",
        requested_by="owner",
        requested_by_role="forged-role",
    ).model_dump(mode="json")
