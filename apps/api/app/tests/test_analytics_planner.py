from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.domain.analytics.planner import (
    AnalysisType,
    AnalyticsPlanner,
    AnalyticsQueryPlan,
)
from app.domain.analytics.time_model import TimeGranularity, TimeRange

QUESTION_CASE_FIXTURE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "analytics_question_cases.json"
)
QUESTION_CASES = json.loads(QUESTION_CASE_FIXTURE_PATH.read_text(encoding="utf-8"))["cases"]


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


def test_explicit_quarterly_phrase_is_not_downgraded_to_monthly():
    decision = AnalyticsPlanner().decide("按季度分析2019年订单数趋势", role="admin")

    assert decision.plan is not None
    assert decision.plan.granularity == TimeGranularity.quarter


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

    decision = planner.decide("请看一下业务情况", role="admin")

    assert decision.plan is None
    assert decision.reason == "semantic_candidate_rejected"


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


@pytest.mark.parametrize("case", QUESTION_CASES, ids=lambda case: case["id"])
def test_stage1_planner_matches_frozen_question_cases(case):
    planner = AnalyticsPlanner(
        reference_date=date(2020, 4, 2),
        environment="validation_snapshot",
    )
    decision = planner.decide(case["question"], role="admin")

    if case["expect"] != "plan":
        assert decision.plan is None
        assert decision.reason == case["reason"]
        return

    expected = case["expected_plan"]
    assert decision.capability == "descriptive_analytics"
    assert decision.plan is not None
    assert decision.plan.analysis_type.value == expected["analysis_type"]
    assert decision.plan.metric_ids == expected["metric_ids"]
    assert decision.plan.dimension_ids == expected["dimension_ids"]
    assert decision.plan.time_range.period_type == expected["period_type"]
    assert decision.plan.time_range.start.isoformat() == expected["start"]
    assert decision.plan.time_range.end.isoformat() == expected["end"]
    assert decision.plan.comparison.value == expected["comparison"]
    assert getattr(decision.plan, "granularity", None) == expected["granularity"]
    assert decision.plan.top_n == expected["top_n"]

    comparison_range = getattr(decision.plan, "comparison_time_range", None)
    if "comparison_start" not in expected:
        assert comparison_range is None
    else:
        assert comparison_range is not None
        assert comparison_range.start.isoformat() == expected["comparison_start"]
        assert comparison_range.end.isoformat() == expected["comparison_end"]
