"""Rule-first descriptive analytics planning with one validation path."""

from __future__ import annotations

import hashlib
import calendar
import re
from collections.abc import Callable
from datetime import date
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.analytics.dimension_registry import (
    dimension_by_id,
    is_available_for_production as dimension_available_for_production,
)
from app.domain.analytics.metric_registry import (
    is_available_for_production as metric_available_for_production,
    metric_by_id,
)
from app.domain.analytics.time_model import ComparisonType, TimeRange
from app.domain.workspace.models import BusinessCapability

AnalyticsEnvironment = Literal["smoke", "production"]
PlanFallback = Callable[[str], "AnalyticsQueryPlan | dict[str, Any] | None"]


class AnalysisType(str, Enum):
    total = "total"
    trend = "trend"
    ranking = "ranking"
    distribution = "distribution"
    contribution = "contribution"
    listing = "listing"


class AnalyticsQueryPlan(BaseModel):
    plan_id: str
    analysis_type: AnalysisType
    metric_ids: list[str]
    dimension_ids: list[str] = Field(default_factory=list)
    time_range: TimeRange
    comparison: ComparisonType = ComparisonType.none
    top_n: int | None = None
    filters: dict[str, str] = Field(default_factory=dict)
    requested_by_role: str

    @field_validator("metric_ids")
    @classmethod
    def _require_metrics(cls, value: list[str]) -> list[str]:
        if not value or len(value) != len(set(value)):
            raise ValueError("metric_ids must be non-empty and unique")
        return value

    @field_validator("dimension_ids")
    @classmethod
    def _require_unique_dimensions(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("dimension_ids must be unique")
        return value

    @field_validator("top_n")
    @classmethod
    def _bound_top_n(cls, value: int | None) -> int | None:
        if value is not None and not 1 <= value <= 100:
            raise ValueError("top_n must be between 1 and 100")
        return value


class AnalyticsRouterDecision(BaseModel):
    capability: BusinessCapability
    confidence: Literal["rule", "llm_fallback"]
    plan: AnalyticsQueryPlan | None
    reason: str


class AnalyticsPlanError(ValueError):
    pass


def validate_plan_contract(
    plan: AnalyticsQueryPlan, *, environment: AnalyticsEnvironment
) -> AnalyticsQueryPlan:
    """Apply the same registry/status checks to rule and LLM plans."""

    for metric_id in plan.metric_ids:
        try:
            definition = metric_by_id(metric_id)
        except KeyError as exc:
            raise AnalyticsPlanError(f"unknown metric: {metric_id}") from exc
        if environment == "production" and not metric_available_for_production(definition):
            raise AnalyticsPlanError(f"metric is not production-ready: {metric_id}")

    for dimension_id in plan.dimension_ids:
        try:
            definition = dimension_by_id(dimension_id)
        except KeyError as exc:
            raise AnalyticsPlanError(f"unknown dimension: {dimension_id}") from exc
        if environment == "production" and not dimension_available_for_production(definition):
            raise AnalyticsPlanError(f"dimension is not production-ready: {dimension_id}")

    unknown_filters = set(plan.filters) - set(plan.dimension_ids)
    if unknown_filters:
        raise AnalyticsPlanError(
            f"filters must reference declared dimensions: {sorted(unknown_filters)}"
        )
    return plan


def comparison_time_range(plan: AnalyticsQueryPlan) -> TimeRange | None:
    """Resolve the comparison range once for query selection and analysis."""

    current = plan.time_range
    if plan.comparison == ComparisonType.none:
        return None
    if plan.comparison == ComparisonType.previous_period:
        duration = (current.end - current.start).days + 1
        end = date.fromordinal(current.start.toordinal() - 1)
        start = date.fromordinal(end.toordinal() - duration + 1)
    elif plan.comparison == ComparisonType.yoy:
        start = _shift_year(current.start, -1)
        end = _shift_year(current.end, -1)
    else:
        start = _shift_month(current.start, -1)
        end = _shift_month(current.end, -1)
    return TimeRange(
        period_type=current.period_type,
        start=start,
        end=end,
        timezone=current.timezone,
    )


class AnalyticsPlanner:
    def __init__(
        self,
        *,
        reference_date: date = date(2025, 12, 31),
        environment: AnalyticsEnvironment = "smoke",
        llm_fallback: PlanFallback | None = None,
    ) -> None:
        self._reference_date = reference_date
        self._environment = environment
        self._llm_fallback = llm_fallback

    def decide(self, question: str, *, role: str) -> AnalyticsRouterDecision:
        normalized = question.strip().lower()
        if not normalized:
            return AnalyticsRouterDecision(
                capability="clarify",
                confidence="rule",
                plan=None,
                reason="empty_question",
            )
        if _is_causal_question(normalized):
            return AnalyticsRouterDecision(
                capability="descriptive_analytics",
                confidence="rule",
                plan=None,
                reason="causal_question_boundary",
            )

        plan = self._rule_plan(question, normalized, role=role)
        if plan is not None:
            return self._validated_decision(plan, confidence="rule", reason="rule_match")

        if self._llm_fallback is not None:
            fallback = self._llm_fallback(question)
            if fallback is not None:
                plan = AnalyticsQueryPlan.model_validate(fallback)
                return self._validated_decision(
                    plan,
                    confidence="llm_fallback",
                    reason="ambiguous_intent_llm_fallback",
                )

        return AnalyticsRouterDecision(
            capability="general_chat",
            confidence="rule",
            plan=None,
            reason="no_analytics_signal",
        )

    def _validated_decision(
        self,
        plan: AnalyticsQueryPlan,
        *,
        confidence: Literal["rule", "llm_fallback"],
        reason: str,
    ) -> AnalyticsRouterDecision:
        validated = validate_plan_contract(plan, environment=self._environment)
        # Import locally to keep planner/query-builder dependency one-way at import time.
        from app.domain.analytics.query_builder import build_analytics_query

        build_analytics_query(validated)
        return AnalyticsRouterDecision(
            capability="descriptive_analytics",
            confidence=confidence,
            plan=validated,
            reason=reason,
        )

    def _rule_plan(self, question: str, normalized: str, *, role: str) -> AnalyticsQueryPlan | None:
        if not _has_analytics_signal(normalized):
            return None

        metrics = _metric_ids(normalized)
        analysis_type = _analysis_type(normalized)
        dimensions = _dimension_ids(normalized, analysis_type)
        comparison = _comparison(normalized)
        time_range = _time_range(
            normalized,
            reference_date=self._reference_date,
            analysis_type=analysis_type,
            dimensions=dimensions,
        )
        return AnalyticsQueryPlan(
            plan_id=_plan_id(question),
            analysis_type=analysis_type,
            metric_ids=metrics,
            dimension_ids=dimensions,
            time_range=time_range,
            comparison=comparison,
            top_n=_top_n(normalized) if analysis_type == AnalysisType.ranking else None,
            requested_by_role=role,
        )


def _has_analytics_signal(text: str) -> bool:
    return any(
        token in text
        for token in (
            "销售额",
            "销量",
            "销售数量",
            "订单数",
            "客单价",
            "统计",
            "分析",
            "总量",
            "趋势",
            "同比",
            "环比",
            "排名",
            "top",
            "占比",
            "分布",
            "贡献",
            "最高",
            "最低",
            "平均",
        )
    )


def _is_causal_question(text: str) -> bool:
    return any(token in text for token in ("为什么", "为何", "什么原因", "原因是")) and any(
        token in text for token in ("销售", "销量", "订单", "金额", "下降", "增长")
    )


def _metric_ids(text: str) -> list[str]:
    if any(token in text for token in ("客单价", "单均", "平均订单", "平均销售额")):
        return ["avg_order_value"]
    metrics: list[str] = []
    if any(token in text for token in ("销售额", "金额", "收入")):
        metrics.append("sales_amount_total")
    if any(token in text for token in ("订单数", "订单量")):
        metrics.append("order_count")
    if any(token in text for token in ("销量", "销售数量", "数量")):
        metrics.append("sales_quantity_total")
    return metrics or ["sales_amount_total"]


def _analysis_type(text: str) -> AnalysisType:
    if any(token in text for token in ("趋势", "走势", "逐月", "最近12个月")):
        return AnalysisType.trend
    if any(token in text for token in ("排名", "top", "最多", "最高", "下降最多")):
        return AnalysisType.ranking
    if any(token in text for token in ("占比", "分布")):
        return AnalysisType.distribution
    if "贡献" in text:
        return AnalysisType.contribution
    if any(token in text for token in ("明细", "列表")):
        return AnalysisType.listing
    return AnalysisType.total


def _dimension_ids(text: str, analysis_type: AnalysisType) -> list[str]:
    dimensions: list[str] = []
    if "客户" in text:
        dimensions.append("customer")
    if "产品" in text:
        dimensions.append("product")
    if any(token in text for token in ("区域", "地区")):
        dimensions.append("region")
    if analysis_type == AnalysisType.trend:
        dimensions.append("time")
    return dimensions


def _comparison(text: str) -> ComparisonType:
    if "同比" in text:
        return ComparisonType.yoy
    if "环比" in text:
        return ComparisonType.mom
    return ComparisonType.none


def _time_range(
    text: str,
    *,
    reference_date: date,
    analysis_type: AnalysisType,
    dimensions: list[str],
) -> TimeRange:
    month_start = reference_date.replace(day=1)
    if analysis_type == AnalysisType.trend or "最近12个月" in text:
        return TimeRange(
            period_type="year",
            start=date(reference_date.year, 1, 1),
            end=reference_date,
        )
    if analysis_type == AnalysisType.ranking and "customer" in dimensions:
        return TimeRange(
            period_type="custom",
            start=date(reference_date.year - 1, 1, 1),
            end=reference_date,
        )
    if "全部" in text or "未知" in text or "按单位" in text:
        return TimeRange(
            period_type="custom",
            start=date(reference_date.year - 1, 1, 1),
            end=reference_date,
        )
    return TimeRange(period_type="month", start=month_start, end=reference_date)


def _top_n(text: str) -> int:
    match = re.search(r"(?:top\s*|前\s*)(\d{1,3})", text, re.IGNORECASE)
    if match:
        return min(int(match.group(1)), 100)
    if any(token in text for token in ("下降最多", "最高", "最低")):
        return 1
    return 10


def _plan_id(question: str) -> str:
    digest = hashlib.sha256(question.strip().encode("utf-8")).hexdigest()[:12]
    return f"analytics-{digest}"


def _shift_year(value: date, years: int) -> date:
    target_year = value.year + years
    target_day = min(value.day, calendar.monthrange(target_year, value.month)[1])
    return date(target_year, value.month, target_day)


def _shift_month(value: date, months: int) -> date:
    absolute_month = value.year * 12 + value.month - 1 + months
    target_year, month_index = divmod(absolute_month, 12)
    target_month = month_index + 1
    target_day = min(value.day, calendar.monthrange(target_year, target_month)[1])
    return date(target_year, target_month, target_day)
