import csv
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.reporting.report_request_resolver import ReportRequestResolver
from app.domain.analytics.planner import AnalyticsQueryPlan
from app.domain.analytics.statistical import analyze_rows
from app.domain.analytics.time_model import TimeRange
from app.domain.query_routing.lf_metric_intent import requests_lf_fixed_sales_monthly_report
from app.domain.query_routing.report_work_intent import explicit_report_work_intent
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_goal_routing_service import (
    NOW,
    _Model,
    _envelope,
    _packet,
    _registries,
    _service,
)


@pytest.mark.parametrize("interaction_enabled", [False, True])
@pytest.mark.parametrize(
    ("instruction", "expected"),
    [
        ("重点看华东", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("聚焦第一事业部", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("有异常就继续调查", "REPORT_INVESTIGATION_REQUIRED"),
        ("解释销售下滑的原因", "REPORT_INVESTIGATION_REQUIRED"),
    ],
)
def test_standard_admission_does_not_discard_work_requirements(
    interaction_enabled, instruction, expected
):
    query = f"生成2025年7月销售月报，{instruction}"
    decision = ReportRequestResolver(sales_interaction_enabled=interaction_enabled).resolve(
        envelope=_envelope(query)
    )
    assert (decision.status, decision.reason_code, decision.request) == (
        "unsupported",
        expected,
        None,
    )
    assert not requests_lf_fixed_sales_monthly_report(query)


@pytest.mark.parametrize("negation", ["不必继续调查", "不用分析为什么", "不要解释下滑的原因"])
def test_standard_with_anomaly_notice_does_not_authorize_investigation(negation):
    query = f"出2025年7月销售月报，提示异常，{negation}"
    assert requests_lf_fixed_sales_monthly_report(query)
    result = ReportRequestResolver(sales_interaction_enabled=True).resolve(
        envelope=_envelope(query)
    )
    assert result.status == "resolved"


def test_investigation_work_is_independent_of_delivery():
    query = "查明销售下降的原因"
    for delivery in ("inline", "report"):
        work = explicit_report_work_intent(query, delivery=delivery)
        assert (work.work_mode, work.delivery) == ("investigation", delivery)


@pytest.mark.parametrize(
    "query", ["出一份2026年7月华东销售月报", "出一份2026年7月西南大区的销售报告"]
)
def test_named_sales_area_in_the_title_is_not_company_wide(query):
    result = ReportRequestResolver(sales_interaction_enabled=True).resolve(
        envelope=_envelope(query)
    )
    assert result.reason_code == "REPORT_FOCUS_BINDING_REQUIRED"
    assert not requests_lf_fixed_sales_monthly_report(query)


def test_executive_contribution_brief_requires_scoped_evidence():
    query = "给总经理一份2026年7月销售简报，解释华东对整体变化的贡献"
    result = ReportRequestResolver(sales_interaction_enabled=True).resolve(
        envelope=_envelope(query)
    )
    assert (result.status, result.reason_code, result.request) == (
        "unsupported",
        "REPORT_FOCUS_BINDING_REQUIRED",
        None,
    )
    declined = query.replace("给总经理一份", "别生成")
    assert ReportRequestResolver().resolve(envelope=_envelope(declined)).status == "not_report"


@pytest.mark.parametrize(
    ("instruction", "mode"),
    [
        ("提示重要异常", "standard"),
        ("重点看华东", "focused"),
        ("进一步调查原因", "investigation"),
    ],
)
def test_supervisor_receipt_uses_the_validated_route(instruction, mode):
    query = f"生成2025年7月销售月报，{instruction}"
    packet, envelope = _packet(query), _envelope(query)
    goals, _ = _registries()
    service = RoutePlanService(
        goal_routing=_service(
            _Model(RuntimeError("unexpected semantic fallback")),
            governed_standard_reports_v1_enabled=True,
        ),
        validator=RoutePlanValidator(goals),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )
    planning = service.plan(packet=packet, envelope=envelope)
    plan = SupervisorTaskPlanV1.build(packet=packet, envelope=envelope, planning=planning)
    restored = SupervisorTaskPlanV1.model_validate(plan.model_dump(mode="json"))
    assert restored.report_work_receipt == {
        "plan_hash": plan.content_hash,
        "intent": {
            "schema_version": "report-work-intent.v1",
            "work_mode": mode,
            "delivery": "report",
        },
    }
    assert planning.plan.disposition == ("proceed" if mode == "standard" else "reject")
    if mode != "standard":
        assert planning.grant is None
        assert restored.standard_report_goal is None


def test_synthetic_customer_region_and_direction_of_change():
    source = (
        Path(__file__).resolve().parents[4]
        / "tests/agent_acceptance/fixtures/report_work_modes/customer_sales.csv"
    )
    with source.open(encoding="utf-8", newline="") as handle:
        orders = list(csv.DictReader(handle))
    columns = [
        "order_id",
        "sale_date",
        "sales_amount",
        "order_status",
        "company_id",
        "customer_id",
        "region",
    ]
    rows = [
        [
            o["order_id"],
            o["sale_date"],
            o["sales_amount_cny"],
            "completed",
            "synthetic",
            o["customer_id"],
            o["customer_sales_region"],
        ]
        for o in orders
    ]
    cutoff = datetime(2026, 8, 1, tzinfo=UTC)

    def analyze(comparison, dimension=None, records=rows):
        plan = AnalyticsQueryPlan(
            plan_id="synthetic-july",
            analysis_type="ranking" if dimension else "total",
            metric_ids=["sales_amount_total"]
            if dimension
            else ["sales_amount_total", "order_count"],
            dimension_ids=[dimension] if dimension else [],
            comparison=comparison,
            requested_by_role="admin",
            time_range=TimeRange(period_type="month", start="2026-07-01", end="2026-07-31"),
        )
        return analyze_rows(
            plan,
            rows=records,
            columns=columns,
            source_query_id="synthetic-sales",
            generated_at=cutoff,
            data_as_of=cutoff,
        )

    sales, order_count = analyze("mom").kpis
    assert sales == {
        "metric_id": "sales_amount_total",
        "value": 2100000,
        "previous_value": 2400000,
        "delta": -300000,
        "delta_pct": Decimal("-12.50"),
    }
    assert (order_count["value"], order_count["delta"]) == (3, 0)
    july_orders = [o for o in orders if o["sale_date"].startswith("2026-07")]
    assert sum(Decimal(o["actual_payable_cny"]) for o in july_orders) == 2050000
    assert analyze("yoy").kpis[0]["delta"] == 400000
    assert analyze("mom", "region").tables[0]["rows"] == [
        ["华东", 1400000, 1000000, -400000],
        ["华南", 1000000, 1100000, 100000],
    ]
    east = [row for row in rows if row[-1] == "华东"]
    customers = analyze("mom", "customer", east).tables[0]["rows"]
    assert [(row[0], row[-1]) for row in customers] == [("E1", -350000), ("E2", -50000)]
    shipped_east = sum(
        int(o["sales_amount_cny"]) for o in july_orders if o["shipping_region"] == "华东"
    )
    assert shipped_east == 500000
