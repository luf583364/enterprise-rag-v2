"""Pure ReportSnapshotV3 -> ReportRenderModel projection."""

from __future__ import annotations

from decimal import Decimal
import re

from app.application.report_render_model_builder import (
    REPORT_RENDERER_VERSION,
    RENDER_MODEL_SCHEMA_VERSION,
    report_render_input_hash,
)
from app.domain.agent_run.answer_view_model import SummaryBlockV1
from app.domain.agent_run.answer_view_model_v2 import (
    ChartBlockV2,
    DataTableBlockV2,
    MetricGridBlockV2,
)
from app.domain.agent_run.claims_v3 import (
    PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_FORMULA_ID,
)
from app.domain.reporting.chart_spec import NormalizedChartSeries, NormalizedChartSpec
from app.domain.reporting.render_model import (
    ExecutiveSummaryModel,
    FrozenDetailModel,
    RenderKpi,
    RenderTable,
    ReportHeaderModel,
    ReportLineageModel,
    ReportRenderModel,
)
from app.domain.reporting.snapshot_v3 import ReportSnapshotV3
from app.domain.reporting.template_models import ReportRenderTemplateRegistry

_BUSINESS_LABELS = {
    "sales_order_count": "销售订单数",
    "sales_amount_total": "销售总额",
    "sales_actual_payable_total": "实际应付金额",
    "shipment_count": "运单数",
    "delivery_quantity_total": "实际出库吨数",
    "sales_month": "销售月份",
    "shipment_leave_out_month": "出库月份",
}


class ReportSnapshotV3RenderModelBuilder:
    """Project one already-frozen report exactly once, without source IO."""

    def __init__(
        self,
        templates: ReportRenderTemplateRegistry | None = None,
        *,
        renderer_version: str = REPORT_RENDERER_VERSION,
    ) -> None:
        self._templates = templates or ReportRenderTemplateRegistry()
        self._renderer_version = renderer_version

    def build(self, snapshot: ReportSnapshotV3) -> ReportRenderModel:
        # Historical V3 variants have their own immutable hash validator.  Reuse
        # the concrete read model instead of coercing them into the current V3.
        resolved = type(snapshot).model_validate(snapshot.model_dump())
        report_type = _legacy_report_type(resolved)
        template = self._templates.for_report_type(report_type)
        blocks = tuple(
            block for item in resolved.base_snapshots for block in item.answer_view.blocks
        )
        metric_ids = {item.metric_id for item in resolved.metric_definition_versions}
        dimension_ids = {item.dimension_id for item in resolved.dimension_definition_versions}
        source = _safe_source_snapshot(resolved)
        return ReportRenderModel(
            schema_version=RENDER_MODEL_SCHEMA_VERSION,
            template_id=template.template_id,
            template_version=template.template_version,
            renderer_version=self._renderer_version,
            render_input_hash=report_render_input_hash(
                resolved.content_hash,
                template,
                self._renderer_version,
                {},
            ),
            report=ReportHeaderModel(
                report_id=resolved.report_snapshot_id,
                title=_title(resolved),
                subtitle=(
                    f"{resolved.reporting_period.period_start.isoformat()} 至 "
                    f"{resolved.reporting_period.period_end.isoformat()}"
                ),
                report_type=report_type,
                period_label=resolved.reporting_period.period_label,
                period_start=resolved.reporting_period.period_start,
                period_end=resolved.reporting_period.period_end,
                data_as_of=resolved.data_as_of,
                source_name=_business_source_name(resolved),
                source_version="2024-2025",
                snapshot_content_hash=resolved.content_hash,
                trace_id=None,
                report_created_at=resolved.creator_provenance.created_at,
                report_created_by=resolved.creator_provenance.actor_ref,
                report_created_by_role=resolved.creator_provenance.role_id,
            ),
            executive_summary=ExecutiveSummaryModel(
                narrative=_summary(blocks),
                limitations=_friendly_limitations(resolved),
            ),
            narratives=[],
            kpis=(
                _fixed_sales_monthly_kpis(resolved, metric_ids)
                if resolved.report_kind == "fixed_sales_monthly"
                else _kpis(blocks, metric_ids)
            ),
            charts=_charts(blocks, metric_ids),
            tables=_tables(blocks, metric_ids | dimension_ids),
            detail=FrozenDetailModel(
                available=False,
                unavailable_reason="fixed_report_contains_no_business_detail_rows",
            ),
            lineage=ReportLineageModel(
                source_query_ids=[],
                metric_versions={
                    item.metric_id: item.definition_version
                    for item in resolved.metric_definition_versions
                },
                source_snapshot=source,
                source_template_id=resolved.report_kind,
                source_template_version=resolved.schema_version,
                release_id=None,
            ),
        )


def _summary(blocks) -> str:
    summaries = tuple(item.body for item in blocks if isinstance(item, SummaryBlockV1))
    return "\n\n".join(summaries)


def _kpis(blocks, metric_ids: set[str]) -> list[RenderKpi]:
    result: list[RenderKpi] = []
    for block in blocks:
        if not isinstance(block, MetricGridBlockV2):
            continue
        for item in block.items:
            if item.metric_id not in metric_ids:
                continue
            result.append(
                RenderKpi(
                    metric_id=item.metric_id,
                    label=_business_label(item.metric_id),
                    raw_decimal_string=_exact_text(item.value),
                    display_value=item.formatted_value,
                    unit=item.unit,
                    status="ready",
                )
            )
    return result


def _fixed_sales_monthly_kpis(
    snapshot: ReportSnapshotV3,
    metric_ids: set[str],
) -> list[RenderKpi]:
    current_month = f"{snapshot.reporting_period.period_start:%Y-%m}"
    result: list[RenderKpi] = []
    resolved_metrics: set[str] = set()
    for base in snapshot.base_snapshots:
        blocks = base.answer_view.blocks
        grids = tuple(item for item in blocks if isinstance(item, MetricGridBlockV2))
        absolute_change = next(
            (
                item
                for grid in grids
                for item in grid.items
                if item.metric_id == PERIOD_ABSOLUTE_CHANGE_FORMULA_ID
            ),
            None,
        )
        percent_change = next(
            (
                item
                for grid in grids
                for item in grid.items
                if item.metric_id == PERIOD_PERCENT_CHANGE_FORMULA_ID
            ),
            None,
        )
        for table in (item for item in blocks if isinstance(item, DataTableBlockV2)):
            table_metric_ids = tuple(
                column.column_id for column in table.columns if column.column_id in metric_ids
            )
            if not table_metric_ids:
                continue
            current_rows = tuple(
                row
                for row in table.rows
                if any(
                    cell.column_id == "sales_month" and cell.value == current_month
                    for cell in row.cells
                )
            )
            if len(current_rows) != 1:
                raise ValueError("fixed sales report current month must resolve exactly once")
            cells = {cell.column_id: cell for cell in current_rows[0].cells}
            columns = {column.column_id: column for column in table.columns}
            for metric_id in table_metric_ids:
                if metric_id in resolved_metrics:
                    raise ValueError("fixed sales report metric resolves more than once")
                cell = cells[metric_id]
                resolved_metrics.add(metric_id)
                result.append(
                    RenderKpi(
                        metric_id=metric_id,
                        label=_business_label(metric_id),
                        raw_decimal_string=_exact_text(cell.value),
                        display_value=_fixed_sales_display(metric_id, cell.value),
                        unit=columns[metric_id].unit,
                        comparison_value=(
                            absolute_change.formatted_value
                            if absolute_change is not None and len(table_metric_ids) == 1
                            else None
                        ),
                        comparison_rate=(
                            percent_change.formatted_value
                            if percent_change is not None and len(table_metric_ids) == 1
                            else None
                        ),
                        status="ready",
                    )
                )
    if resolved_metrics != metric_ids:
        raise ValueError("fixed sales report KPI set does not match the frozen metric set")
    return sorted(result, key=lambda item: _fixed_sales_metric_order(item.metric_id))


def _fixed_sales_display(metric_id: str, value: object) -> str:
    if not isinstance(value, Decimal):
        return str(value)
    if metric_id == "sales_order_count":
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def _fixed_sales_metric_order(metric_id: str) -> int:
    return (
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    ).index(metric_id)


def _tables(blocks, allowed_column_ids: set[str]) -> list[RenderTable]:
    result: list[RenderTable] = []
    for block in blocks:
        if not isinstance(block, DataTableBlockV2):
            continue
        columns = [item for item in block.columns if item.column_id in allowed_column_ids]
        if not columns:
            continue
        selected_ids = {item.column_id for item in columns}
        result.append(
            RenderTable(
                table_id=block.block_id,
                title="月度明细",
                columns=[_business_label(item.column_id) for item in columns],
                rows=[
                    [cell.value for cell in row.cells if cell.column_id in selected_ids]
                    for row in block.rows
                ],
                total_rows=block.row_count,
                is_detail=False,
                render_warning=(
                    "frozen Answer View contains an external overflow artifact"
                    if block.row_count > block.preview_row_count
                    else None
                ),
            )
        )
    return result


def _charts(blocks, metric_ids: set[str]) -> list[NormalizedChartSpec]:
    result: list[NormalizedChartSpec] = []
    for block in blocks:
        if not isinstance(block, ChartBlockV2):
            continue
        chart_type = {
            "line": "line",
            "bar": "bar",
            "stacked_bar": "bar",
            "donut": "pie",
        }[block.chart_type]
        warning = None
        if block.chart_type == "stacked_bar":
            warning = "stacked_bar presentation degraded to bar"
        elif block.chart_type == "donut":
            warning = "donut presentation degraded to pie"
        series = [item for item in block.series if _semantic_id(item.label) in metric_ids]
        if not series:
            continue
        result.append(
            NormalizedChartSpec(
                chart_id=block.block_id,
                title="月度趋势",
                chart_type=chart_type,
                labels=list(block.categories),
                series=[
                    NormalizedChartSeries(
                        name=_business_label(_semantic_id(item.label)),
                        decimal_values=[_exact_text(value) or "" for value in item.values],
                        display_values=[_exact_text(value) or "" for value in item.values],
                    )
                    for item in series
                ],
                unit=block.unit,
                render_warning=warning,
            )
        )
    return result


def _safe_source_snapshot(snapshot: ReportSnapshotV3) -> dict[str, object]:
    return {
        "source_name": _business_source_name(snapshot),
        "source_version": "2024-2025",
        "metric_versions": {
            item.metric_id: item.definition_version for item in snapshot.metric_definition_versions
        },
        "dimension_versions": {
            item.dimension_id: item.definition_version
            for item in snapshot.dimension_definition_versions
        },
        "limitations": _friendly_limitations(snapshot),
    }


def _business_source_name(snapshot: ReportSnapshotV3) -> str:
    return (
        "LF 销售正式数据源"
        if snapshot.report_kind == "fixed_sales_monthly"
        else "LF 销售与物流正式数据源"
    )


def _friendly_limitations(snapshot: ReportSnapshotV3) -> list[str]:
    messages = {
        "SOURCE_CURRENCY_UNCONFIRMED": "销售金额币种尚未确认，报告保留源金额口径。",
        "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE": "基期为零时不展示变化率。",
        "INVALID_DATE_SENTINEL": "无效日期哨兵值已排除在月份聚合之外。",
        "ORDER_HEADER_CONFLICT": "存在订单头冲突，受影响订单已排除。",
        "SHIPMENT_CONFLICT": "存在运单核心字段冲突，受影响运单已排除。",
    }
    result: list[str] = []
    for item in snapshot.limitations:
        message = messages.get(item.code)
        if message is None and item.message != item.code:
            message = item.message
        if message is None and re.fullmatch(r"[A-Z0-9_]+", item.code):
            message = "存在已记录的数据质量限制，详见管理员审计视图。"
        if message is None:
            message = "存在已记录的业务限制，详见管理员审计视图。"
        if message not in result:
            result.append(message)
    return result


def _semantic_id(label: str) -> str:
    return label.removeprefix("metric.").removeprefix("dimension.")


def _business_label(semantic_id: str) -> str:
    try:
        return _BUSINESS_LABELS[semantic_id]
    except KeyError as exc:
        raise ValueError("fixed report contains an unapproved display field") from exc


def _exact_text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _legacy_report_type(snapshot: ReportSnapshotV3) -> str:
    return "sales_summary" if snapshot.report_kind == "fixed_sales_monthly" else "analysis_result"


def _title(snapshot: ReportSnapshotV3) -> str:
    return (
        "固定销售月报"
        if snapshot.report_kind == "fixed_sales_monthly"
        else "固定销售与物流并列报告"
    )


__all__ = ["ReportSnapshotV3RenderModelBuilder"]
