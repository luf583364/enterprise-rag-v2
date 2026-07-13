from __future__ import annotations

from datetime import date

import pytest

from app.domain.analytics.planner import (
    AnalysisType,
    AnalyticsPlanError,
    AnalyticsPlanner,
    AnalyticsQueryPlan,
)
from app.domain.analytics.time_model import TimeRange


@pytest.mark.parametrize(
    ("question", "analysis_type", "metrics", "dimensions"),
    [
        ("本月销售额", AnalysisType.total, ["sales_amount_total"], []),
        ("本月销售额和订单数", AnalysisType.total, ["sales_amount_total", "order_count"], []),
        ("本月平均销售额", AnalysisType.total, ["avg_order_value"], []),
        ("最近12个月销售额趋势", AnalysisType.trend, ["sales_amount_total"], ["time"]),
        ("Top 10 客户销售额", AnalysisType.ranking, ["sales_amount_total"], ["customer"]),
        ("本月各区域销售额占比", AnalysisType.distribution, ["sales_amount_total"], ["region"]),
        ("全部销售数量按单位分布", AnalysisType.distribution, ["sales_quantity_total"], []),
    ],
)
def test_rule_planner_covers_frozen_descriptive_question_types(
    question, analysis_type, metrics, dimensions
):
    decision = AnalyticsPlanner().decide(question, role="admin")

    assert decision.confidence == "rule"
    assert decision.plan is not None
    assert decision.plan.analysis_type == analysis_type
    assert decision.plan.metric_ids == metrics
    assert decision.plan.dimension_ids == dimensions


def test_causal_question_is_stopped_before_llm_or_query_planning():
    called = False

    def fallback(_question):
        nonlocal called
        called = True
        return None

    decision = AnalyticsPlanner(llm_fallback=fallback).decide("为什么销量下降", role="admin")

    assert decision.reason == "causal_question_boundary"
    assert decision.plan is None
    assert not called


def test_largest_decline_rule_requests_exactly_one_ranked_product():
    decision = AnalyticsPlanner().decide("本月环比下降最多的产品", role="admin")

    assert decision.plan is not None
    assert decision.plan.top_n == 1
    assert decision.plan.dimension_ids == ["product"]
    assert decision.plan.comparison.value == "mom"


def test_llm_fallback_uses_same_status_validation_as_rule_path():
    pending_plan = AnalyticsQueryPlan(
        plan_id="llm-pending",
        analysis_type="total",
        metric_ids=["oracle_sales_amount_total"],
        time_range=TimeRange(period_type="month", start=date(2025, 12, 1), end=date(2025, 12, 31)),
        requested_by_role="admin",
    )
    planner = AnalyticsPlanner(
        environment="production", llm_fallback=lambda _question: pending_plan
    )

    with pytest.raises(AnalyticsPlanError, match="not production-ready"):
        planner.decide("请看一下业务情况", role="admin")


def test_llm_fallback_valid_plan_also_passes_governed_sql_validation(monkeypatch):
    validated: list[str] = []
    fallback_plan = AnalyticsQueryPlan(
        plan_id="llm-valid",
        analysis_type="total",
        metric_ids=["order_count"],
        dimension_ids=["region"],
        filters={"region": "East' OR 1=1 --"},
        time_range=TimeRange(period_type="month", start=date(2025, 12, 1), end=date(2025, 12, 31)),
        requested_by_role="admin",
    )

    def validator(*args, **kwargs):
        validated.append(args[0].id)

    monkeypatch.setattr("app.domain.analytics.query_builder._validate_catalog_sql", validator)
    decision = AnalyticsPlanner(llm_fallback=lambda _question: fallback_plan).decide(
        "请看一下业务情况", role="admin"
    )

    assert decision.confidence == "llm_fallback"
    assert validated == ["llm-valid"]
