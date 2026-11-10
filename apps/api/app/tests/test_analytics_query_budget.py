from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest

from app.application.data_services.business_service import BusinessAnalyticsRequest, BusinessService
from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan
from app.domain.analytics.query_budget import (
    QueryBudget,
    QueryBudgetExceeded,
    budget_message,
    enforce_plan_budget,
)
from app.domain.analytics.time_model import TimeRange
from scripts.seed_sales_smoke_db import seed_sales_smoke_db


def _plan(start: date, end: date) -> AnalyticsQueryPlan:
    return AnalyticsQueryPlan(
        plan_id="budget-plan",
        analysis_type=AnalysisType.total,
        metric_ids=["sales_amount_total"],
        time_range=TimeRange(period_type="custom", start=start, end=end),
        requested_by_role="admin",
    )


def _service(tmp_path: Path, budget: QueryBudget) -> BusinessService:
    database_path = tmp_path / "sales_smoke.db"
    seed_sales_smoke_db(database_path)
    return BusinessService(database_path=database_path, query_budget=budget)


def test_plan_range_budget_has_actionable_suggestions() -> None:
    with pytest.raises(QueryBudgetExceeded) as raised:
        enforce_plan_budget(
            _plan(date(2018, 1, 1), date(2022, 12, 31)),
            QueryBudget(max_selected_days=366),
        )

    assert raised.value.code == "time_range_too_large"
    assert "缩小到单个年度或季度" in budget_message(raised.value)


def test_row_budget_refuses_instead_of_truncating(tmp_path: Path) -> None:
    service = _service(tmp_path, QueryBudget(max_result_rows=1))

    response = asyncio.run(
        service.analyze(
            BusinessAnalyticsRequest(message="2025年12月销售额"),
            role="admin",
            request_id="budget-row",
        )
    )

    assert response.result is None
    assert response.trace_id == "budget-row"
    assert response.warnings == ["query_budget_exceeded", "result_rows_too_large"]
    assert "缩小到季度或月份" in response.narrative


def test_source_concurrency_budget_refuses_without_running_query(tmp_path: Path) -> None:
    service = _service(tmp_path, QueryBudget(source_concurrency=1))
    assert service._source_semaphore.acquire(timeout=0)
    try:
        response = asyncio.run(
            service.analyze(
                BusinessAnalyticsRequest(message="2025年12月销售额"),
                role="admin",
            )
        )
    finally:
        service._source_semaphore.release()

    assert response.result is None
    assert "source_concurrency_exceeded" in response.warnings
    assert "稍后重试" in response.narrative
