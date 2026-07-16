"""Deterministic presentation selection for governed analytics results."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from app.domain.analytics.planner import AnalysisType, AnalyticsQueryPlan

if TYPE_CHECKING:
    from app.domain.analytics.statistical import StructuredAnalysisResult

PresentationTemplate = Literal[
    "summary",
    "trend",
    "comparison",
    "ranking",
    "distribution",
    "listing",
    "empty",
]
PrimaryChartType = Literal["line", "bar", "pie", "comparison_bar", "none"]
PresentationSection = Literal[
    "context",
    "kpis",
    "primary_chart",
    "summary",
    "primary_table",
    "actions",
]


class PresentationSpec(BaseModel):
    """Rendering instructions derived only from the approved plan and result shape."""

    template: PresentationTemplate
    title: str
    summary: str
    primary_chart: PrimaryChartType
    primary_metric_id: str | None = None
    primary_chart_index: int | None = None
    primary_table_index: int | None = None
    show_kpis: bool = True
    detail_mode: Literal["none", "aggregate_table", "pageable_rows"] = "aggregate_table"
    display_order: list[PresentationSection] = Field(
        default_factory=lambda: [
            "context",
            "kpis",
            "primary_chart",
            "summary",
            "primary_table",
            "actions",
        ]
    )
    comparison_labels: list[str] = Field(default_factory=list)


def build_presentation(
    plan: AnalyticsQueryPlan,
    result: StructuredAnalysisResult,
) -> PresentationSpec:
    """Choose one stable presentation without interpreting business semantics."""

    if result.row_count == 0:
        return PresentationSpec(
            template="empty",
            title="未查询到数据",
            summary="所选时间范围内没有符合条件的记录。",
            primary_chart="none",
            primary_table_index=0 if result.tables else None,
            show_kpis=False,
            detail_mode="none",
        )

    table_index = 0 if result.tables else None
    if plan.analysis_type == AnalysisType.trend:
        return PresentationSpec(
            template="trend",
            title="时间趋势",
            summary="按所选时间粒度展示指标变化，缺失时间点保留为空值。",
            primary_chart="line",
            primary_metric_id=plan.metric_ids[0],
            primary_chart_index=_first_chart(result, "line"),
            primary_table_index=table_index,
        )

    if plan.analysis_type == AnalysisType.ranking:
        return PresentationSpec(
            template="ranking",
            title="排名分析",
            summary="按已批准维度和指标排序展示结果。",
            primary_chart="bar",
            primary_metric_id=plan.metric_ids[0],
            primary_chart_index=_first_chart(result, "bar"),
            primary_table_index=table_index,
        )

    if plan.analysis_type in {AnalysisType.distribution, AnalysisType.contribution}:
        row_count = len(result.tables[0].get("rows", [])) if result.tables else 0
        chart_type: PrimaryChartType = "pie" if 1 < row_count <= 8 else "bar"
        return PresentationSpec(
            template="distribution",
            title="分布分析",
            summary="展示各分组的确定性汇总结果。",
            primary_chart=chart_type,
            primary_metric_id=plan.metric_ids[0],
            primary_chart_index=_first_chart(result, "pie" if chart_type == "pie" else "bar"),
            primary_table_index=table_index,
        )

    if plan.analysis_type == AnalysisType.listing:
        return PresentationSpec(
            template="listing",
            title="范围内明细",
            summary="仅展示当前查询范围和权限允许的字段。",
            primary_chart="none",
            primary_table_index=table_index,
            show_kpis=False,
            detail_mode="pageable_rows",
        )

    if plan.comparison.value != "none":
        comparison_range = plan.comparison_time_range
        labels = []
        if comparison_range is not None:
            labels.append(
                _range_label(comparison_range.start.isoformat(), comparison_range.end.isoformat())
            )
        labels.append(
            _range_label(plan.time_range.start.isoformat(), plan.time_range.end.isoformat())
        )
        return PresentationSpec(
            template="comparison",
            title="期间对比",
            summary="并列展示两个期间的指标值与已确定计算的变化。",
            primary_chart="comparison_bar",
            primary_metric_id=plan.metric_ids[0],
            primary_table_index=table_index,
            comparison_labels=labels,
        )

    return PresentationSpec(
        template="summary",
        title="经营概览",
        summary="展示所选范围内的核心指标汇总。",
        primary_chart="none",
        primary_metric_id=plan.metric_ids[0],
        primary_table_index=table_index,
    )


def _first_chart(result: StructuredAnalysisResult, chart_type: str) -> int | None:
    return next(
        (index for index, chart in enumerate(result.charts) if chart.chart_type == chart_type),
        None,
    )


def _range_label(start: str, end: str) -> str:
    return start if start == end else f"{start} 至 {end}"
