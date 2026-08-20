from __future__ import annotations

import asyncio
from pathlib import Path
from app.application.business_service import (
    BusinessAnalyticsRequest,
    BusinessService,
)
from app.domain.analytics.narrative import CAUSAL_BOUNDARY_MESSAGE
from app.domain.observability.models import AuditRecord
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


def _service(tmp_path: Path, *, sink: _AuditSink | None = None) -> BusinessService:
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    return BusinessService(database_path=database_path, observability_sink=sink)


def test_role_policy_changes_returned_fields_and_denied_access_is_audited(tmp_path: Path):
    sink = _AuditSink()
    service = _service(tmp_path, sink=sink)
    request = BusinessAnalyticsRequest(message="本月销售额和订单数")

    admin = asyncio.run(service.analyze(request, role="admin", request_id="admin-request"))
    viewer = asyncio.run(service.analyze(request, role="viewer", request_id="viewer-request"))
    guest = asyncio.run(service.analyze(request, role="guest", request_id="guest-request"))

    assert admin.result is not None
    assert [item["metric_id"] for item in admin.result.kpis] == [
        "sales_amount_total",
        "order_count",
    ]
    assert viewer.result is not None
    assert [item["metric_id"] for item in viewer.result.kpis] == ["order_count"]
    assert viewer.result.tables[0]["columns"] == ["order_count"]
    assert viewer.warnings == ["field_access_filtered"]
    assert guest.result is None
    assert guest.warnings == ["access_denied"]
    denied = next(record for record in sink.audits if record.request_id == "guest-request")
    assert denied.outcome == "denied"
    assert denied.reason.startswith("access_denied:")
    assert denied.slot_keys == []


def test_causal_question_returns_frozen_text_without_llm_or_structured_result(tmp_path: Path):
    response = asyncio.run(
        _service(tmp_path).analyze(BusinessAnalyticsRequest(message="为什么销量下降"), role="admin")
    )

    assert response.result is None
    assert response.narrative == CAUSAL_BOUNDARY_MESSAGE
    assert response.decision.reason == "causal_question_boundary"


def test_validation_snapshot_relative_time_uses_latest_completed_row_not_wall_clock(
    lf_ceshi_database_path: Path,
):
    service = BusinessService(
        database_path=lf_ceshi_database_path,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
    )

    response = asyncio.run(
        service.analyze(BusinessAnalyticsRequest(message="今年销售额"), role="admin")
    )

    assert response.decision.plan is not None
    assert response.decision.plan.time_range.start.isoformat() == "2020-01-01"
    assert response.decision.plan.time_range.end.isoformat() == "2020-04-02"
    assert response.result is not None
    assert str(response.result.kpis[0]["value"]) == "182188180.00"


def test_validation_snapshot_accepts_owner_compact_sales_date_range(
    lf_ceshi_database_path: Path,
):
    service = BusinessService(
        database_path=lf_ceshi_database_path,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
        compact_date_range_enabled=True,
    )

    response = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="查询2020年3月5号-3月10号的销售数据"),
            role="admin",
        )
    )

    assert response.decision.reason == "rule_match"
    assert response.decision.plan is not None
    assert response.decision.plan.time_range.start.isoformat() == "2020-03-05"
    assert response.decision.plan.time_range.end.isoformat() == "2020-03-10"
    assert response.result is not None
    assert response.result.kpis[0]["metric_id"] == "sales_amount_total"
    assert response.result.tables


def test_validation_snapshot_rejects_dimension_with_no_usable_source_data(
    lf_ceshi_database_path: Path,
):
    service = BusinessService(
        database_path=lf_ceshi_database_path,
        source_profile="validation_snapshot",
        source_name="LF_CESHI validation snapshot",
    )

    response = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2019年销售额最高的10个产品"),
            role="admin",
        )
    )

    assert response.result is None
    assert response.decision.reason == "dimension_not_ready"
    assert response.warnings == ["analytics_plan_missing"]
