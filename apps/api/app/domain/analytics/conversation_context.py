"""Bounded, deterministic follow-up resolution for descriptive analytics."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan
from app.domain.analytics.time_model import ComparisonType, TimeGranularity, resolve_time_expression


class ClarificationOption(BaseModel):
    option_id: str
    label: str
    message: str


class ContextResolution(BaseModel):
    plan: AnalyticsQueryPlan | None = None
    inherited_fields: list[str] = []
    reason: str


def resolve_follow_up(
    message: str,
    *,
    previous_plan: AnalyticsQueryPlan | None,
    reference_date: date,
    relative_time_enabled: bool = False,
) -> ContextResolution:
    """Resolve only approved short follow-ups; unrelated text never inherits."""

    if previous_plan is None:
        return ContextResolution(reason="no_previous_plan")
    normalized = message.strip().lower()
    if not normalized or len(normalized) > 40:
        return ContextResolution(reason="not_bounded_follow_up")

    updates: dict[str, object] = {}
    inherited: list[str] = []
    metric_ids = _metric_follow_up(normalized)
    if metric_ids:
        updates["metric_ids"] = metric_ids
        inherited.extend(["time_range", "filters", "dimensions"])

    time_resolution = resolve_time_expression(
        normalized,
        reference_date=reference_date,
        relative_periods=relative_time_enabled,
    )
    if not time_resolution.missing_slots:
        updates.update(
            {
                "time_range": time_resolution.time_range,
                "comparison": (
                    ComparisonType.explicit_period
                    if time_resolution.comparison_time_range is not None
                    else ComparisonType.none
                ),
                "comparison_time_range": time_resolution.comparison_time_range,
            }
        )
        if time_resolution.granularity is not None:
            updates["granularity"] = time_resolution.granularity
        inherited.extend(["metrics", "filters", "dimensions"])

    granularity = _granularity_follow_up(normalized)
    if granularity is not None:
        updates.update(
            {
                "analysis_type": AnalysisType.trend,
                "dimension_ids": ["time"],
                "granularity": granularity,
            }
        )
        inherited.extend(["metrics", "time_range", "filters"])

    comparison = _comparison_follow_up(normalized)
    if comparison is not None:
        updates.update({"comparison": comparison, "comparison_time_range": None})
        inherited.extend(["metrics", "time_range", "filters", "dimensions"])

    if not updates:
        return ContextResolution(reason="not_bounded_follow_up")
    return ContextResolution(
        plan=previous_plan.model_copy(update=updates),
        inherited_fields=sorted(set(inherited)),
        reason="context_inherited",
    )


def clarification_options(
    reason: str,
    *,
    reference_date: date,
    has_context: bool,
) -> list[ClarificationOption]:
    """Build suggestions from capabilities guaranteed by the current time-only source."""

    year = reference_date.year
    if reason in {"missing_year", "missing_time_range"}:
        return [
            ClarificationOption(
                option_id="latest_year_total",
                label=f"查看 {year} 年销售额",
                message=f"{year}年销售额是多少？",
            ),
            ClarificationOption(
                option_id="recent_12_month_trend",
                label="查看最近 12 个月趋势",
                message="查看最近12个月销售额趋势",
            ),
        ]
    if reason == "dimension_not_ready":
        return [
            ClarificationOption(
                option_id="monthly_time_trend",
                label="改为按月查看",
                message=f"按月分析{year}年销售额趋势",
            ),
            ClarificationOption(
                option_id="year_order_count",
                label=f"查看 {year} 年订单数",
                message=f"{year}年订单数是多少？",
            ),
        ]
    options = [
        ClarificationOption(
            option_id="latest_year_total",
            label=f"查看 {year} 年销售额",
            message=f"{year}年销售额是多少？",
        ),
        ClarificationOption(
            option_id="latest_year_monthly",
            label=f"查看 {year} 年月度趋势",
            message=f"按月分析{year}年销售额趋势",
        ),
    ]
    if has_context:
        options.insert(
            0,
            ClarificationOption(
                option_id="inherit_order_count",
                label="沿用范围查看订单数",
                message="订单数呢？",
            ),
        )
    return options


def _metric_follow_up(text: str) -> list[str]:
    metrics: list[str] = []
    if any(token in text for token in ("销售额", "销售收入", "收入")):
        metrics.append("sales_amount_total")
    if any(token in text for token in ("订单数", "订单量")):
        metrics.append("order_count")
    if any(token in text for token in ("销量", "销售数量")):
        metrics.append("sales_quantity_total")
    if any(token in text for token in ("客单价", "平均订单")):
        metrics.append("avg_order_value")
    return metrics


def _granularity_follow_up(text: str) -> TimeGranularity | None:
    if any(token in text for token in ("按月", "逐月", "每月")):
        return TimeGranularity.month
    if any(token in text for token in ("按季度", "逐季", "每季度")):
        return TimeGranularity.quarter
    if any(token in text for token in ("按年", "逐年", "每年")):
        return TimeGranularity.year
    return None


def _comparison_follow_up(text: str) -> ComparisonType | None:
    if "同比" in text:
        return ComparisonType.yoy
    if "环比" in text:
        return ComparisonType.mom
    return None
