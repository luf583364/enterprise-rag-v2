"""Hard query budgets for governed descriptive analytics."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.analytics.planner import AnalyticsQueryPlan, comparison_time_range


@dataclass(frozen=True)
class QueryBudget:
    max_selected_days: int = 1_100
    max_result_rows: int = 50_000
    db_timeout_seconds: float = 5.0
    source_concurrency: int = 4


class QueryBudgetExceeded(ValueError):
    def __init__(self, code: str, message: str, suggestions: tuple[str, ...]) -> None:
        super().__init__(message)
        self.code = code
        self.suggestions = suggestions


def enforce_plan_budget(plan: AnalyticsQueryPlan, budget: QueryBudget) -> None:
    comparison = comparison_time_range(plan)
    start = min(
        plan.time_range.start,
        comparison.start if comparison is not None else plan.time_range.start,
    )
    end = max(
        plan.time_range.end,
        comparison.end if comparison is not None else plan.time_range.end,
    )
    selected_days = (end - start).days + 1
    if selected_days > budget.max_selected_days:
        raise QueryBudgetExceeded(
            "time_range_too_large",
            f"查询范围为 {selected_days} 天，超过 {budget.max_selected_days} 天上限。",
            ("缩小到单个年度或季度", "减少对比期间"),
        )


def enforce_row_budget(row_count: int, budget: QueryBudget) -> None:
    if row_count > budget.max_result_rows:
        raise QueryBudgetExceeded(
            "result_rows_too_large",
            f"查询命中 {row_count} 行，超过 {budget.max_result_rows} 行上限。",
            ("缩小到季度或月份", "增加已批准维度筛选", "减少 Top N"),
        )


def budget_message(error: QueryBudgetExceeded) -> str:
    return f"{error} 建议：{'；'.join(error.suggestions)}。"
