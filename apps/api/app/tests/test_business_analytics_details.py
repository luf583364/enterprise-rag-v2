from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.chat import require_business_analytics
from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.reporting.report_service import ReportService
from app.application.bootstrap.container import get_container
from app.core.flags import require_flag
from app.domain.analytics.query_builder import AnalyticsAccessDenied
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.identity.models import UserStatus
from app.domain.observability.models import AuditRecord
from app.main import create_app
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


class _AuditSink:
    def __init__(self) -> None:
        self.audits: list[AuditRecord] = []

    def record_audit(self, record: AuditRecord) -> None:
        self.audits.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_span(self, _record) -> None:
        return None


def _service(tmp_path: Path, sink: _AuditSink | None = None) -> BusinessService:
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    return BusinessService(database_path=database_path, observability_sink=sink)


def _actor() -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="admin-1",
        actor_username="admin-1",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
        authorization_revision=7,
    )


def test_details_are_range_scoped_paged_and_immutable(tmp_path: Path) -> None:
    service = _service(tmp_path)
    response = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售明细"),
            role="admin",
        )
    )

    assert response.result is not None
    assert response.detail is not None
    first = service.get_details(response.detail.detail_id, role="admin", offset=0, limit=2)
    second = service.get_details(response.detail.detail_id, role="admin", offset=2, limit=2)

    assert first.plan_id == response.decision.plan.plan_id
    assert first.total_rows == response.result.row_count
    assert first.columns == [
        "sale_date",
        "order_id",
        "sales_amount",
        "order_status",
        "currency",
    ]
    assert len(first.rows) == 2
    assert first.rows != second.rows
    assert all(str(row[0]).startswith("2025-12") for row in first.rows + second.rows)


def test_viewer_projection_hides_amount_and_cross_role_access_is_denied(tmp_path: Path) -> None:
    sink = _AuditSink()
    service = _service(tmp_path, sink)
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="本月订单数明细"), role="viewer")
    )
    assert response.detail is not None

    page = service.get_details(response.detail.detail_id, role="viewer")
    assert page.columns == ["sale_date", "order_id", "order_status"]

    with pytest.raises(AnalyticsAccessDenied):
        service.get_details(response.detail.detail_id, role="admin", request_id="cross-role")
    denied = next(item for item in sink.audits if item.request_id == "cross-role")
    assert denied.outcome == "denied"
    assert denied.reason == "detail_role_mismatch"


def test_details_route_requires_auth_and_accepts_only_paging_parameters(tmp_path: Path) -> None:
    service = _service(tmp_path)
    actor = _actor()
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="本月销售额"), role="admin")
    )
    assert response.detail is not None
    app = create_app()
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(business_service=service)
    app.dependency_overrides[require_flag("chat_api")] = lambda: None

    with TestClient(app) as client:
        unauthorized = client.get(f"/api/business/analytics/{response.detail.detail_id}/details")
        app.dependency_overrides[require_business_analytics] = lambda: actor
        page = client.get(
            f"/api/business/analytics/{response.detail.detail_id}/details",
            params={"offset": 0, "limit": 1},
        )
        invalid = client.get(
            f"/api/business/analytics/{response.detail.detail_id}/details",
            params={"limit": 101},
        )

    assert unauthorized.status_code == 401
    assert page.status_code == 200
    assert len(page.json()["rows"]) == 1
    assert invalid.status_code == 422


def test_analysis_report_freezes_page_and_all_approved_details_without_requery(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="2025年12月销售额"), role="admin")
    )
    assert response.detail is not None
    payload = service.get_frozen_analysis(response.detail.detail_id, role="admin")
    engine = make_engine(f"sqlite:///{(tmp_path / 'reports.db').as_posix()}")
    init_db(engine)
    reports = ReportService(SqliteReportStore(make_session_factory(engine)))

    snapshot = reports.freeze_analysis(payload, created_by="owner")

    assert snapshot.plans_snapshot == [response.decision.plan.model_dump(mode="json")]
    assert snapshot.metrics_snapshot[0]["items"] == response.result.model_dump(mode="json")["kpis"]
    assert snapshot.detail_projection[0]["total_rows"] == response.detail.total_rows
    assert len(snapshot.detail_projection[0]["rows"]) == response.detail.total_rows
    assert snapshot.source_snapshot["source_version"] == response.detail.source_version
    assert snapshot.trace_id == response.trace_id
