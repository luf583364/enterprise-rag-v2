from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.chat import require_business_analytics
from app.application.data_services.business_service import (
    BusinessAnalyticsRequest,
    BusinessService,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.bootstrap.container import get_container
from app.core.flags import require_flag
from app.domain.analytics.narrative import CAUSAL_BOUNDARY_MESSAGE, SECTION_LABELS
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.identity.models import UserStatus
from app.domain.observability.models import AuditRecord
from app.main import create_app
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, TableEvent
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


def _actor() -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="admin-1",
        actor_username="admin-1",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({BUSINESS_ANALYTICS_CAPABILITY}),
        authorization_revision=7,
    )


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


def test_business_lookup_uses_governed_query_and_viewer_does_not_receive_price(tmp_path: Path):
    service = _service(tmp_path)

    async def collect():
        return [
            event
            async for event in service.stream(
                ChatRequest(
                    message="查询订单 SM2024010001",
                    workspace_mode="business",
                ),
                role="viewer",
            )
        ]

    events = asyncio.run(collect())
    table = next(event for event in events if isinstance(event, TableEvent))

    assert table.columns == ["order_id", "sale_date", "order_status", "company_id"]
    assert table.rows[0][0] == "SM2024010001"
    assert "sales_amount" not in table.columns
    assert table.source is not None
    assert table.source.source_kind == "database"
    assert table.source.source_profile == "smoke"
    assert table.source.source_id == "sales_smoke"
    assert table.source.source_name == "Sales Smoke Dataset"


def test_business_analytics_route_returns_decimal_strings_and_fixed_sections(
    tmp_path: Path,
):
    service = _service(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(business_service=service)
    app.dependency_overrides[require_business_analytics] = _actor
    app.dependency_overrides[require_flag("chat_api")] = lambda: None

    with TestClient(app) as client:
        response = client.post(
            "/api/business/analytics",
            json={"message": "本月销售额", "narrative_mode": "template"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["result"]["kpis"][0]["value"] == "33775.89"
    assert all(f"【{label}】" in body["narrative"] for label in SECTION_LABELS)


def test_business_sse_analysis_emits_structured_table_without_not_ready_warning(tmp_path: Path):
    service = _service(tmp_path)

    async def collect():
        return [
            event
            async for event in service.stream(
                ChatRequest(message="本月销售额", workspace_mode="business"),
                role="admin",
            )
        ]

    events = asyncio.run(collect())

    table = next(event for event in events if isinstance(event, TableEvent))
    assert table.source is not None
    assert table.source.source_kind == "analytics"
    assert table.source.source_profile == "smoke"
    assert table.source.source_name == "Sales Smoke Dataset"
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert "【核心指标】" in answer
    assert "尚未开放" not in answer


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
