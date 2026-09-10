"""Declarative report templates shared by all six report periods."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.domain.analytics.planner import AnalysisType
from app.domain.analytics.time_model import ComparisonType
from app.domain.reporting.period_resolver import ReportPeriod


class ReportPlanSpec(BaseModel):
    section_id: str
    analysis_type: AnalysisType
    metric_ids: list[str]
    dimension_ids: list[str] = Field(default_factory=list)
    comparison: ComparisonType = ComparisonType.none
    top_n: int | None = None


class ReportTemplate(BaseModel):
    template_id: str
    template_version: str
    display_name: str
    supported_periods: tuple[ReportPeriod, ...]
    sections: tuple[str, ...]
    chart_granularity: dict[ReportPeriod, Literal["day", "week", "month"]]
    detail_level: Literal["summary", "standard"]
    plans: tuple[ReportPlanSpec, ...]


_SALES_SUMMARY = ReportTemplate(
    template_id="sales_summary",
    template_version="1.0",
    display_name="销售经营报告",
    supported_periods=("day", "week", "month", "quarter", "half_year", "year"),
    sections=("核心指标", "时间趋势", "区域分布"),
    chart_granularity={
        "day": "day",
        "week": "day",
        "month": "day",
        "quarter": "month",
        "half_year": "month",
        "year": "month",
    },
    detail_level="standard",
    plans=(
        ReportPlanSpec(
            section_id="summary",
            analysis_type=AnalysisType.total,
            metric_ids=["sales_amount_total", "order_count", "avg_order_value"],
            comparison=ComparisonType.previous_period,
        ),
        ReportPlanSpec(
            section_id="trend",
            analysis_type=AnalysisType.trend,
            metric_ids=["sales_amount_total"],
            dimension_ids=["time"],
        ),
        ReportPlanSpec(
            section_id="region_distribution",
            analysis_type=AnalysisType.distribution,
            metric_ids=["sales_amount_total"],
            dimension_ids=["region"],
        ),
    ),
)

_LOGISTICS_SUMMARY = ReportTemplate(
    template_id="logistics_summary",
    template_version="1.0",
    display_name="Logistics operations report",
    supported_periods=("day", "week", "month"),
    sections=("Core metrics", "Time trend"),
    chart_granularity={
        "day": "day",
        "week": "day",
        "month": "month",
    },
    detail_level="standard",
    plans=(
        ReportPlanSpec(
            section_id="summary",
            analysis_type=AnalysisType.total,
            metric_ids=["shipment_count", "delivery_quantity_total"],
            comparison=ComparisonType.previous_period,
        ),
        ReportPlanSpec(
            section_id="trend",
            analysis_type=AnalysisType.trend,
            metric_ids=["shipment_count", "delivery_quantity_total"],
            dimension_ids=["time"],
        ),
    ),
)


class ReportTemplateRegistry:
    """Read-only lookup; period differences are data, never service branches."""

    def __init__(
        self,
        templates: tuple[ReportTemplate, ...] = (_SALES_SUMMARY, _LOGISTICS_SUMMARY),
    ) -> None:
        self._templates = {template.template_id: template for template in templates}

    def get(self, template_id: str, period_type: ReportPeriod) -> ReportTemplate:
        try:
            template = self._templates[template_id]
        except KeyError as exc:
            raise KeyError(f"unknown report template: {template_id}") from exc
        if period_type not in template.supported_periods:
            raise ValueError(f"template {template_id!r} does not support period {period_type!r}")
        return template

    def list(self) -> list[ReportTemplate]:
        return list(self._templates.values())
