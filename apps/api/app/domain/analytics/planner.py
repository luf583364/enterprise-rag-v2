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
from app.domain.analytics.semantic_fallback import (
    SemanticPlanCandidate,
    candidate_to_plan_payload,
)
from app.domain.analytics.time_model import (
    ComparisonType,
    TimeGranularity,
    TimeRange,
    contains_relative_period_expression,
    resolve_time_expression,
)
from app.domain.workspace.models import BusinessCapability

AnalyticsEnvironment = Literal["smoke", "validation_snapshot", "production"]
PlanFallback = Callable[
    [str],
    "AnalyticsQueryPlan | SemanticPlanCandidate | dict[str, Any] | None",
]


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
    comparison_time_range: TimeRange | None = None
    granularity: TimeGranularity | None = None
    top_n: int | None = None
    filters: dict[str, str] = Field(default_factory=dict)
    product_master_id: str | None = None
    source_product_ids: list[str] = Field(default_factory=list)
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
    if plan.product_master_id is not None and "product" not in plan.dimension_ids:
        raise AnalyticsPlanError("product_master_id requires the product dimension")
    if plan.source_product_ids and plan.product_master_id is None:
        raise AnalyticsPlanError("source_product_ids require product_master_id")
    if len(plan.source_product_ids) != len(set(plan.source_product_ids)):
        raise AnalyticsPlanError("source_product_ids must be unique")
    if plan.comparison == ComparisonType.explicit_period and plan.comparison_time_range is None:
        raise AnalyticsPlanError("explicit_period comparison requires comparison_time_range")
    if plan.comparison != ComparisonType.explicit_period and plan.comparison_time_range is not None:
        raise AnalyticsPlanError(
            "comparison_time_range is only valid for explicit_period comparison"
        )
    return plan


def comparison_time_range(plan: AnalyticsQueryPlan) -> TimeRange | None:
    """Resolve the comparison range once for query selection and analysis."""

    current = plan.time_range
    if plan.comparison == ComparisonType.none:
        return None
    if plan.comparison == ComparisonType.explicit_period:
        return plan.comparison_time_range
    if plan.comparison == ComparisonType.previous_period:
        duration = (current.end - current.start).days + 1
        end = date.fromordinal(current.start.toordinal() - 1)
        start = date.fromordinal(end.toordinal() - duration + 1)
    elif plan.comparison == ComparisonType.yoy:
        start = _shift_year(current.start, -1)
        end = _shift_year(current.end, -1)
    else:
        # 环比 follows the selected calendar period; a quarter is not one month.
        months = {"quarter": 3, "half_year": 6, "year": 12}.get(current.period_type, 1)
        start = _shift_month(current.start, -months)
        end = _shift_month(current.end, -months)
        if current.end.day == calendar.monthrange(current.end.year, current.end.month)[1]:
            end = end.replace(day=calendar.monthrange(end.year, end.month)[1])
    return TimeRange(
        period_type=current.period_type,
        start=start,
        end=end,
        timezone=current.timezone,
    )


def matched_enrichment_dimensions(
    plan: AnalyticsQueryPlan,
    trigger_dimensions: list[str],
) -> tuple[str, ...]:
    """Return configured dimensions in plan order; no config means no enrichment."""

    configured = set(trigger_dimensions)
    return tuple(dimension_id for dimension_id in plan.dimension_ids if dimension_id in configured)


_ANALYTICS_SIGNALS = (
    "销售额",
    "销售收入",
    "销售情况",
    "销量",
    "销售数量",
    "订单数",
    "订单量",
    "客单价",
    "订单金额",
    "金额",
    "收入",
    "统计",
    "分析",
    "趋势",
    "走势",
    "同比",
    "环比",
    "排名",
    "占比",
    "分布",
    "贡献",
    "最高",
    "最低",
    "明细",
)
_AVG_ORDER_ALIASES = ("客单价", "单均", "平均订单", "平均销售额")
_TREND_ALIASES = (
    "趋势",
    "走势",
    "逐月",
    "每月",
    "各月",
    "逐季",
    "每季度",
    "各季度",
    "逐年",
    "每年",
    "最近",
    "近12个月",
)
_RANKING_ALIASES = ("排名", "最多", "最高", "最低", "下降最多")
_DISTRIBUTION_ALIASES = ("占比", "分布")
_RAW_ACCESS_PATTERNS = ("select *", "from sales_orders", "数据库所有列", "全部列")
_FORECAST_ALIASES = ("预测", "预估未来", "预计明年", "未来销售")
_UNREADY_METRIC_ALIASES = ("净利润", "毛利率", "利润率", "库存周转")
_REPORT_REQUEST_ALIASES = ("报表", "报告", "月报", "周报", "季报", "年报", "report")
_VALIDATION_READY_DIMENSIONS = {"time"}


class AnalyticsPlanner:
    def __init__(
        self,
        *,
        reference_date: date = date(2025, 12, 31),
        environment: AnalyticsEnvironment = "smoke",
        llm_fallback: PlanFallback | None = None,
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
    ) -> None:
        self._reference_date = reference_date
        self._environment = environment
        self._llm_fallback = llm_fallback
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled

    def decide(self, question: str, *, role: str) -> AnalyticsRouterDecision:
        normalized = question.strip().lower()
        if not normalized:
            return _no_plan("empty_question")
        if _requests_raw_database_access(normalized):
            return _no_plan("raw_database_access_forbidden")
        if _is_causal_question(normalized):
            return _no_plan("causal_question_boundary", capability="descriptive_analytics")
        if _is_forecast_question(normalized):
            return _no_plan("forecast_question_boundary", capability="descriptive_analytics")
        if _requests_unready_metric(normalized):
            return _no_plan("metric_not_ready")

        plan, clarification_reason = self._rule_plan(question, normalized, role=role)
        if clarification_reason is not None:
            return _no_plan(clarification_reason)
        if plan is not None:
            if self._environment == "validation_snapshot" and any(
                dimension not in _VALIDATION_READY_DIMENSIONS for dimension in plan.dimension_ids
            ):
                return _no_plan("dimension_not_ready")
            return self._validated_decision(plan, confidence="rule", reason="rule_match")

        if self._llm_fallback is not None:
            fallback = self._llm_fallback(question)
            if fallback is not None:
                try:
                    plan = self._plan_from_fallback(fallback, question=question, role=role)
                    return self._validated_decision(
                        plan,
                        confidence="llm_fallback",
                        reason="ambiguous_intent_llm_fallback",
                    )
                except (AnalyticsPlanError, ValueError):
                    return _no_plan("semantic_candidate_rejected")

        return AnalyticsRouterDecision(
            capability="general_chat",
            confidence="rule",
            plan=None,
            reason="no_analytics_signal",
        )

    def _plan_from_fallback(
        self,
        fallback: AnalyticsQueryPlan | SemanticPlanCandidate | dict[str, Any],
        *,
        question: str,
        role: str,
    ) -> AnalyticsQueryPlan:
        if isinstance(fallback, AnalyticsQueryPlan):
            return fallback
        if isinstance(fallback, SemanticPlanCandidate) or "time_expression" in fallback:
            candidate = (
                fallback
                if isinstance(fallback, SemanticPlanCandidate)
                else SemanticPlanCandidate.model_validate(fallback)
            )
            payload = candidate_to_plan_payload(
                candidate,
                reference_date=self._reference_date,
                requested_by_role=role,
                plan_id=_plan_id(question),
                relative_time_enabled=self._relative_time_enabled,
            )
            return AnalyticsQueryPlan.model_validate(payload)
        return AnalyticsQueryPlan.model_validate(fallback)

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

    def validate_derived_plan(
        self,
        plan: AnalyticsQueryPlan,
        *,
        reason: str = "context_inherited",
    ) -> AnalyticsRouterDecision:
        """Send deterministic follow-ups through the exact rule/LLM validation path."""

        if self._environment == "validation_snapshot" and any(
            dimension not in _VALIDATION_READY_DIMENSIONS for dimension in plan.dimension_ids
        ):
            return _no_plan("dimension_not_ready")
        return self._validated_decision(plan, confidence="rule", reason=reason)

    def _rule_plan(
        self,
        question: str,
        normalized: str,
        *,
        role: str,
    ) -> tuple[AnalyticsQueryPlan | None, str | None]:
        if (
            not _has_analytics_signal(normalized)
            and not (self._compact_date_range_enabled and "销售数据" in normalized)
            and not (
                self._relative_time_enabled and _has_token(normalized, _REPORT_REQUEST_ALIASES)
            )
        ):
            return None, None

        metrics = _metric_ids(normalized)
        analysis_type = _analysis_type(normalized)
        dimensions = _dimension_ids(normalized, analysis_type)
        resolution = resolve_time_expression(
            normalized,
            reference_date=self._reference_date,
            compact_same_year_ranges=self._compact_date_range_enabled,
            relative_periods=self._relative_time_enabled,
        )
        if resolution.missing_slots:
            if contains_relative_period_expression(normalized) and not self._relative_time_enabled:
                return None, "missing_time_range"
            if self._environment == "smoke":
                resolution = _legacy_smoke_time_resolution(
                    normalized,
                    reference_date=self._reference_date,
                    analysis_type=analysis_type,
                    dimensions=dimensions,
                )
            else:
                reason = (
                    "missing_year" if "year" in resolution.missing_slots else "missing_time_range"
                )
                return None, reason

        comparison = _comparison(normalized)
        if resolution.comparison_time_range is not None:
            comparison = ComparisonType.explicit_period
        granularity = resolution.granularity
        if analysis_type == AnalysisType.trend and granularity is None:
            granularity = TimeGranularity.month
        plan = AnalyticsQueryPlan(
            plan_id=_plan_id(question),
            analysis_type=analysis_type,
            metric_ids=metrics,
            dimension_ids=dimensions,
            time_range=resolution.time_range,
            comparison=comparison,
            comparison_time_range=resolution.comparison_time_range,
            granularity=granularity,
            top_n=_top_n(normalized) if analysis_type == AnalysisType.ranking else None,
            requested_by_role=role,
        )
        return plan, None


def _has_analytics_signal(text: str) -> bool:
    return _has_token(text, _ANALYTICS_SIGNALS) or "top" in text


def _is_causal_question(text: str) -> bool:
    return any(token in text for token in ("为什么", "为何", "什么原因", "原因是")) and any(
        token in text for token in ("销售", "销量", "订单", "金额", "下降", "增长")
    )


def _is_forecast_question(text: str) -> bool:
    return _has_token(text, _FORECAST_ALIASES) and _has_analytics_signal(text)


def _requests_raw_database_access(text: str) -> bool:
    return _has_token(text, _RAW_ACCESS_PATTERNS)


def _requests_unready_metric(text: str) -> bool:
    return _has_token(text, _UNREADY_METRIC_ALIASES)


def _metric_ids(text: str) -> list[str]:
    has_average = _has_token(text, _AVG_ORDER_ALIASES)
    text_without_average = text
    for alias in _AVG_ORDER_ALIASES:
        text_without_average = text_without_average.replace(alias, "")
    metrics: list[str] = []
    if any(token in text_without_average for token in ("销售额", "销售收入", "收入")) or (
        "金额" in text and not has_average
    ):
        metrics.append("sales_amount_total")
    if _has_token(text, ("订单数", "订单量", "订单明细", "订单列表")):
        metrics.append("order_count")
    if _has_token(text, ("销量", "销售数量")):
        metrics.append("sales_quantity_total")
    if has_average:
        metrics.append("avg_order_value")
    return metrics or ["sales_amount_total"]


def _analysis_type(text: str) -> AnalysisType:
    if _has_token(text, ("明细", "列表", "列出")):
        return AnalysisType.listing
    if _has_token(text, _TREND_ALIASES):
        return AnalysisType.trend
    if _has_token(text, _RANKING_ALIASES) or "top" in text:
        return AnalysisType.ranking
    if _has_token(text, _DISTRIBUTION_ALIASES):
        return AnalysisType.distribution
    if "贡献" in text:
        return AnalysisType.contribution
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


def _top_n(text: str) -> int:
    match = re.search(
        r"(?:top\s*|前\s*)(\d{1,3})|(\d{1,3})\s*个(?:客户|产品|区域|地区)",
        text,
        re.IGNORECASE,
    )
    if match:
        return min(int(match.group(1) or match.group(2)), 100)
    if any(token in text for token in ("下降最多", "最高", "最低")):
        return 1
    return 10


def _has_token(text: str, tokens: tuple[str, ...]) -> bool:
    return any(token in text for token in tokens)


def _plan_id(question: str) -> str:
    digest = hashlib.sha256(question.strip().encode("utf-8")).hexdigest()[:12]
    return f"analytics-{digest}"


def _no_plan(
    reason: str,
    *,
    capability: BusinessCapability = "clarify",
) -> AnalyticsRouterDecision:
    return AnalyticsRouterDecision(
        capability=capability,
        confidence="rule",
        plan=None,
        reason=reason,
    )


def _legacy_smoke_time_resolution(
    text: str,
    *,
    reference_date: date,
    analysis_type: AnalysisType,
    dimensions: list[str],
):
    """Preserve Batch 3 Smoke defaults; validation snapshots never use them."""

    from app.domain.analytics.time_model import TimeResolution

    if analysis_type == AnalysisType.trend:
        return TimeResolution(
            time_range=TimeRange(
                period_type="year",
                start=date(reference_date.year, 1, 1),
                end=reference_date,
            ),
            granularity=TimeGranularity.month,
        )
    if analysis_type == AnalysisType.ranking and "customer" in dimensions:
        return TimeResolution(
            time_range=TimeRange(
                period_type="custom",
                start=date(reference_date.year - 1, 1, 1),
                end=reference_date,
            )
        )
    if any(token in text for token in ("全部", "未知", "按单位")):
        return TimeResolution(
            time_range=TimeRange(
                period_type="custom",
                start=date(reference_date.year - 1, 1, 1),
                end=reference_date,
            )
        )
    return TimeResolution(
        time_range=TimeRange(
            period_type="month",
            start=reference_date.replace(day=1),
            end=reference_date,
        )
    )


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
