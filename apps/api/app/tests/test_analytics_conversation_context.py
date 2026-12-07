from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.domain.analytics.conversation_context import (
    clarification_options,
    resolve_follow_up,
)
from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan
from app.domain.analytics.time_model import TimeRange
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def _plan() -> AnalyticsQueryPlan:
    return AnalyticsQueryPlan(
        plan_id="first-plan",
        analysis_type=AnalysisType.total,
        metric_ids=["sales_amount_total"],
        time_range=TimeRange(
            period_type="month",
            start=date(2025, 12, 1),
            end=date(2025, 12, 31),
            timezone="Asia/Shanghai",
        ),
        requested_by_role="admin",
    )


def _service(tmp_path: Path) -> BusinessService:
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    return BusinessService(
        database_path=database_path,
        source_profile="validation_snapshot",
        source_name="validation",
    )


def test_pure_follow_up_resolution_changes_only_requested_slots() -> None:
    metric = resolve_follow_up(
        "订单数呢？",
        previous_plan=_plan(),
        reference_date=date(2025, 12, 31),
    )
    assert metric.plan is not None
    assert metric.plan.metric_ids == ["order_count"]
    assert metric.plan.time_range == _plan().time_range

    monthly = resolve_follow_up(
        "按月看",
        previous_plan=_plan(),
        reference_date=date(2025, 12, 31),
    )
    assert monthly.plan is not None
    assert monthly.plan.analysis_type == AnalysisType.trend
    assert monthly.plan.dimension_ids == ["time"]
    assert monthly.plan.granularity.value == "month"


def test_same_session_inherits_but_generates_independent_plan(tmp_path: Path) -> None:
    service = _service(tmp_path)
    first = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售额", session_id="session-a"),
            role="admin",
        )
    )
    follow_up = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="订单数呢？", session_id="session-a"),
            role="admin",
        )
    )

    assert first.result is not None
    assert follow_up.result is not None
    assert follow_up.decision.reason == "context_inherited"
    assert follow_up.decision.plan.metric_ids == ["order_count"]
    assert follow_up.decision.plan.time_range == first.decision.plan.time_range
    assert follow_up.decision.plan.plan_id != first.decision.plan.plan_id


def test_time_and_granularity_follow_ups_keep_other_approved_slots(tmp_path: Path) -> None:
    service = _service(tmp_path)
    asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2019年销售额", session_id="session-a"),
            role="admin",
        )
    )
    changed_year = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="换成2020年", session_id="session-a"),
            role="admin",
        )
    )
    monthly = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="按月看", session_id="session-a"),
            role="admin",
        )
    )

    assert changed_year.decision.plan.time_range.start.isoformat() == "2020-01-01"
    assert changed_year.decision.plan.time_range.end.isoformat() == "2020-12-31"
    assert monthly.decision.plan.analysis_type == AnalysisType.trend
    assert monthly.decision.plan.granularity.value == "month"


def test_context_never_crosses_session_or_role_and_returns_clickable_options(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售额", session_id="session-a"),
            role="admin",
        )
    )

    other_session = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="订单数呢？", session_id="session-b"),
            role="admin",
        )
    )
    other_role = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="订单数呢？", session_id="session-a"),
            role="viewer",
        )
    )

    assert other_session.result is None
    assert other_role.result is None
    assert other_session.clarifications
    assert all(option.message for option in other_session.clarifications)


def test_boundary_question_never_inherits_context(tmp_path: Path) -> None:
    service = _service(tmp_path)
    asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售额", session_id="session-a"),
            role="admin",
        )
    )
    causal = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="为什么下降？", session_id="session-a"),
            role="admin",
        )
    )

    assert causal.result is None
    assert causal.decision.reason == "causal_question_boundary"
    assert causal.clarifications == []


def test_clarification_options_only_advertise_ready_time_capabilities() -> None:
    options = clarification_options(
        "dimension_not_ready",
        reference_date=date(2020, 4, 2),
        has_context=False,
    )

    assert [item.option_id for item in options] == [
        "monthly_time_trend",
        "year_order_count",
    ]
    assert all("客户" not in item.message and "产品" not in item.message for item in options)


def test_capability_recommendations_follow_source_and_role(tmp_path: Path) -> None:
    service = _service(tmp_path)

    admin = service.capabilities(role="admin")
    viewer = service.capabilities(role="viewer")

    assert admin.dimension_ids == ["time"]
    assert "sales_amount_total" in admin.metric_ids
    assert viewer.metric_ids == ["order_count"]
    assert all(
        "客户" not in question and "区域" not in question
        for question in admin.recommended_questions
    )
