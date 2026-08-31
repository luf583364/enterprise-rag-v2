from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.container import get_container
from app.application.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.domain.reporting.snapshot import ReportRequest
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.main import create_app
from app.tests._report_export_fixtures import report_authorization, report_principal
from app.domain.identity.models import UserRole
from scripts.seed_sales_smoke_db import seed_sales_smoke_db

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")


class FailingAnalytics:
    def execute(self, plan, *, role, data_as_of):
        raise RuntimeError("controlled analytics failure")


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
