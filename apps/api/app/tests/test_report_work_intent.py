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
        ("只显示销售额", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("仅统计销售订单数", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("只包含实际应付金额", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("不要查订单数量", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("仅限 销售总额", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("排除实际应付", "REPORT_FOCUS_BINDING_REQUIRED"),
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


@pytest.mark.parametrize("governed", [False, True])
@pytest.mark.parametrize(
    ("instruction", "reason"),
    [
        *[
            (scope, "REPORT_FOCUS_BINDING_REQUIRED")
            for scope in (
                "只要销售额",
                "不需要查实际应付",
                "仅销售订单数",
                "只列销售额",
                "仅统计订单数",
                "不包含实际应付金额",
                "不用算销售订单数",
                "指标仅限：销售额",
                "只统计作废销售订单数",
                "销售额就够了",
                "仅展示应付金额",
                "只保留营业额",
                "仅看订单数",
                "只含零售订单",
                "只要前十名",
                "销售额不需要",
                "只关注销售额",
                "只写销售额",
            )
        ],
        ("先不要查", "LF_EXECUTION_DEFERRED"),
        ("不要查询数据库，只要报告", "LF_EXECUTION_DEFERRED"),
        ("先不查销售数据", "LF_EXECUTION_DEFERRED"),
        ("不要执行查询", "LF_EXECUTION_DEFERRED"),
        ("等我确认后再执行", "LF_EXECUTION_DEFERRED"),
        ("先别查数据库", "LF_EXECUTION_DEFERRED"),
        ("取消查库", "LF_EXECUTION_DEFERRED"),
        ("不要查任何数据", "LF_EXECUTION_DEFERRED"),
        ("仅限华东", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("只统计直营店", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("仅使用华东数据", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("只包括直营店的数据", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("扣除退款", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("不包含作废订单", "REPORT_FOCUS_BINDING_REQUIRED"),
        ("仅用本月1号到15号，只要报告", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("不允许查库", "LF_EXECUTION_DEFERRED"),
        ("不要生成了", "LF_EXECUTION_DEFERRED"),
        ("只统计上半月", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("截止到15号", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("只做前三周", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("按区域拆分", "REPORT_FAMILY_NOT_SUPPORTED"),
    ],
)
def test_fixed_monthly_fallback_cannot_expand_an_explicit_metric_limit(
    governed, instruction, reason
):
    from app.tests.test_semantic_task_context import proposal, runtime

    query = f"生成2024年2月销售月报，{instruction}"
    fallback = proposal(query, "business.descriptive_analysis", output="summary")
    service, model, _, _, envelope, packet = runtime(query, tasks=[fallback])
    routing = service._goal_routing
    routing._governed_standard_reports_v1_enabled = governed
    routing._sales_report_interaction_enabled = governed
    routing.attach_data_query_rule_guard(
        lambda *_: pytest.fail("focused work cannot authorize a standard metric set"),
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    result = routing.route(envelope=envelope, packet=packet)
    assert result.status == "reject" and result.reason_codes == (reason,)
    assert not model.calls and result.grant is None


@pytest.mark.parametrize(
    "selection",
    [
        "销售额和到账金额",
        "金额",
        "营业收入",
        "销售额或销售订单数",
        "销售额、销售总额",
        "销售订单数，按客户拆分",
        "实际应付金额并导出文件",
        "销售额并分析原因",
        "销售额，仅限上海",
        "销售额和2024年5月的销售订单数",
        "上半月销售额",
        "销售额，先不要查",
        "销售额和销售订单数，不要订单数",
        "销售额和运单数",
    ],
)
def test_unbound_inline_work_cannot_select_a_standard_or_generic_total(selection):
    from app.tests.test_semantic_task_context import runtime

    query = f"请在聊天中展示2024年2月销售月报，列出{selection}。"
    service, model, _, _, envelope, packet = runtime(query)
    routing = service._goal_routing
    routing._analysis_clarification_enabled = True
    routing.attach_data_query_rule_guard(
        lambda *_: pytest.fail("no scope can be granted for a partially parsed request"),
        goal_analytics_available=True,
    )
    result = routing.route(envelope=envelope, packet=packet)
    assert result.status == "reject" and result.grant is None
    assert not model.calls and not requests_lf_fixed_sales_monthly_report(query)


def test_inline_monthly_requires_explicit_closed_period_and_chat_delivery():
    from app.domain.agent_run.resolver import resolve_inline_sales_month

    def select(month, **preferences):
        query = f"{month}的销售月报直接发在对话里，仅列订单数、应付金额。"
        envelope = _envelope(query)
        return resolve_inline_sales_month(
            query,
            envelope.model_copy(
                update={
                    "delivery_preference": envelope.delivery_preference.model_copy(
                        update=preferences
                    )
                }
            ),
        )

    selected = select("上个月")
    assert selected and selected[0].start.isoformat() == "2026-06-01"
    assert selected[1] == ("sales_order_count", "sales_actual_payable_total")
    assert select("2024年5月", mode="report") is None
    assert select("2024年5月", export_formats=("xlsx",)) is None
    for month in (
        "",
        "五月",
        "本月",
        "2026年7月",
        "2027年1月",
        "2025年13月",
        "2026年一三月",
        "2025年到2026年1月",
        "2025年6月15日",
    ):
        assert select(month) is None


@pytest.mark.parametrize(
    "instruction",
    [
        "包含销售额",
        "只要报告",
        "不用解释销售额",
        "标题用《只查销售额》",
        "不要仅统计销售额，按标准三项来",
        "不必只显示销售额",
        "只列销售订单数、销售额和实际应付金额",
        "只要销售总额、订单数量和实际应付金额",
        "不要只看销售额",
        "只要标准月报",
        "不要明细",
        "不需要额外解释",
    ],
)
def test_delivery_choice_or_mention_does_not_limit_monthly_metrics(instruction):
    query = f"生成2024年2月销售月报，{instruction}"
    result = ReportRequestResolver(sales_interaction_enabled=True).resolve(
        envelope=_envelope(query)
    )
    assert result.status == "resolved" and requests_lf_fixed_sales_monthly_report(query)
    if instruction == "只要报告":
        assert result.request.deliverable_spec.response_mode == "report_only"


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
