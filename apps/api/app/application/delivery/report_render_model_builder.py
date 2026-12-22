"""Deterministically project immutable report snapshots into render contracts."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from typing import Any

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
from app.domain.reporting.snapshot import (
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)
from app.domain.reporting.template_models import (
    ReportRenderTemplateRegistry,
    ReportTemplateDefinition,
)

RENDER_MODEL_SCHEMA_VERSION = 1
REPORT_RENDERER_VERSION = "report-renderer-2.4.1"


class ReportRenderHashMismatch(ValueError):
    pass


class ReportRenderModelBuilder:
    """Pure Snapshot -> RenderModel builder with no external collaborators."""

    def __init__(
        self,
        templates: ReportRenderTemplateRegistry | None = None,
        *,
        renderer_version: str = REPORT_RENDERER_VERSION,
    ) -> None:
        self._templates = templates or ReportRenderTemplateRegistry()
        self._renderer_version = renderer_version

    def build(
        self,
        snapshot: ReportSnapshot,
        *,
        render_options: dict[str, Any] | None = None,
    ) -> ReportRenderModel:
        self._validate_snapshot(snapshot)
        template = self._templates.for_report_type(snapshot.report_type)
        options = deepcopy(render_options or {})
        kpis = _build_kpis(snapshot)
        # Legacy Answer Views carry a formatted number plus its unit. Report
        # consumers render the unit separately. Keep the sealed snapshot intact.
        for kpi in kpis:
            if kpi.unit and kpi.raw_decimal_string is not None:
                number = kpi.display_value.removesuffix(f" {kpi.unit}")
                if number and number != kpi.display_value:
                    kpi.display_value = number
                    options["kpi_unit_layout"] = "separate"
        render_input_hash = report_render_input_hash(
            snapshot.content_hash,
            template,
            self._renderer_version,
            options,
        )
        source = deepcopy(snapshot.source_snapshot)
        limitations = [str(item) for item in source.get("limitations", [])]
        detail = _build_detail(snapshot)
        return ReportRenderModel(
            schema_version=RENDER_MODEL_SCHEMA_VERSION,
            template_id=template.template_id,
            template_version=template.template_version,
            renderer_version=self._renderer_version,
            render_input_hash=render_input_hash,
            report=ReportHeaderModel(
                report_id=snapshot.report_id,
                title=_report_title(snapshot.report_type),
                subtitle=f"{snapshot.period_start.isoformat()} 至 {snapshot.period_end.isoformat()}",
                report_type=snapshot.report_type,
                period_label=_period_label(snapshot),
                period_start=snapshot.period_start,
                period_end=snapshot.period_end,
                data_as_of=snapshot.data_as_of,
                source_name=str(source.get("source_name") or "unknown"),
                source_version=str(source.get("source_version") or "unknown"),
                snapshot_content_hash=snapshot.content_hash,
                trace_id=snapshot.trace_id,
                report_created_at=snapshot.created_at,
                report_created_by=snapshot.created_by,
                report_created_by_role=snapshot.created_by_role,
            ),
            executive_summary=ExecutiveSummaryModel(
                narrative=snapshot.narrative,
                limitations=limitations,
                knowledge_enrichment=deepcopy(source.get("knowledge_enrichment")),
            ),
            narratives=list(snapshot.narratives_snapshot),
            kpis=kpis,
            charts=_build_charts(snapshot),
            tables=_build_tables(snapshot),
            detail=detail,
            lineage=ReportLineageModel(
                source_query_ids=list(snapshot.source_query_ids),
                metric_versions=dict(snapshot.metric_versions),
                source_snapshot=source,
                source_template_id=snapshot.template_id,
                source_template_version=snapshot.template_version,
                release_id=snapshot.release_id,
            ),
        )

    @staticmethod
    def _validate_snapshot(snapshot: ReportSnapshot) -> None:
        expected = snapshot_content_hash(
            snapshot.metrics_snapshot,
            snapshot.charts_snapshot,
            snapshot.tables_snapshot,
            snapshot.narrative,
            report_governance_snapshot(snapshot),
        )
        if expected != snapshot.content_hash:
            raise ReportRenderHashMismatch("report snapshot content hash mismatch")


def report_render_input_hash(
    snapshot_content_hash: str,
    template: ReportTemplateDefinition,
    renderer_version: str,
    render_options: dict[str, Any],
) -> str:
    """Return the single renderer provenance hash for every report generation."""
    payload = {
        "snapshot_content_hash": snapshot_content_hash,
        "render_model_schema_version": RENDER_MODEL_SCHEMA_VERSION,
        "template_id": template.template_id,
        "template_version": template.template_version,
        "renderer_version": renderer_version,
        "render_options": render_options,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _build_kpis(snapshot: ReportSnapshot) -> list[RenderKpi]:
    result: list[RenderKpi] = []
    for group in snapshot.metrics_snapshot:
        for item in group.get("items", []):
            if not isinstance(item, dict):
                continue
            metric_id = str(item.get("metric_id") or "unknown")
            raw = _decimal_string(item.get("value"))
            result.append(
                RenderKpi(
                    metric_id=metric_id,
                    label=str(item.get("label") or metric_id),
                    raw_decimal_string=raw,
                    display_value=str(
                        item.get("display_value") or item.get("formatted_value") or raw or "—"
                    ),
                    unit=str(item["unit"]) if item.get("unit") is not None else None,
                    comparison_value=_decimal_string(
                        item.get("comparison_value", item.get("previous_value"))
                    ),
                    comparison_rate=_decimal_string(
                        item.get("comparison_rate", item.get("delta_pct"))
                    ),
                    status=str(item.get("status") or "ready"),
                )
            )
    return result


def _build_tables(snapshot: ReportSnapshot) -> list[RenderTable]:
    result: list[RenderTable] = []
    for group_index, group in enumerate(snapshot.tables_snapshot):
        section_id = str(group.get("section_id") or group_index)
        for item_index, item in enumerate(group.get("items", [])):
            if not isinstance(item, dict):
                continue
            columns = [str(value) for value in item.get("columns", [])]
            rows = deepcopy(item.get("rows", []))
            warning = None if columns else "frozen table has no declared columns"
            result.append(
                RenderTable(
                    table_id=f"{section_id}-{item_index}",
                    title=str(item.get("title") or section_id),
                    columns=columns,
                    rows=rows,
                    total_rows=len(rows),
                    is_detail=section_id == "details",
                    render_warning=warning,
                )
            )
    return result


def _build_detail(snapshot: ReportSnapshot) -> FrozenDetailModel:
    details = next(
        (group for group in snapshot.tables_snapshot if str(group.get("section_id")) == "details"),
        None,
    )
    if details is None or not details.get("items"):
        return FrozenDetailModel(
            available=False,
            unavailable_reason="snapshot_does_not_contain_frozen_detail",
        )
    item = details["items"][0]
    if not isinstance(item, dict):
        return FrozenDetailModel(
            available=False,
            unavailable_reason="snapshot_detail_shape_is_invalid",
        )
    rows = deepcopy(item.get("rows", []))
    columns = [str(value) for value in item.get("columns", [])]
    return FrozenDetailModel(
        available=True,
        frozen_row_count=len(rows),
        columns=columns,
        rows=rows,
    )


def _build_charts(snapshot: ReportSnapshot) -> list[NormalizedChartSpec]:
    charts: list[NormalizedChartSpec] = []
    table_groups = {
        str(group.get("section_id") or index): group.get("items", [])
        for index, group in enumerate(snapshot.tables_snapshot)
    }
    for group_index, group in enumerate(snapshot.charts_snapshot):
        section_id = str(group.get("section_id") or group_index)
        for item_index, item in enumerate(group.get("items", [])):
            table_items = table_groups.get(section_id, [])
            table_item = table_items[item_index] if item_index < len(table_items) else None
            charts.append(_normalize_chart(section_id, item_index, item, table_item))
    return charts


def _normalize_chart(
    section_id: str,
    index: int,
    item: Any,
    table_item: Any,
) -> NormalizedChartSpec:
    chart_id = f"{section_id}-{index}"
    if not isinstance(item, dict):
        return NormalizedChartSpec(
            chart_id=chart_id,
            title=section_id,
            chart_type="table",
            render_warning="historical chart payload is not an object",
        )
    title = str(
        item.get("title")
        or (table_item.get("title") if isinstance(table_item, dict) else None)
        or section_id
    )
    labels = item.get("labels")
    raw_series = item.get("series", [])
    chart_type = str(item.get("chart_type") or "table")
    if (
        isinstance(labels, list)
        and isinstance(raw_series, list)
        and chart_type in {"line", "bar", "pie"}
    ):
        normalized_series = []
        for raw in raw_series:
            if not isinstance(raw, dict) or not isinstance(raw.get("values"), list):
                continue
            values = [_decimal_string(value) or "" for value in raw["values"]]
            if len(values) != len(labels):
                continue
            normalized_series.append(
                NormalizedChartSeries(
                    name=str(raw.get("name") or "series"),
                    decimal_values=values,
                    display_values=list(values),
                )
            )
        if normalized_series:
            return NormalizedChartSpec(
                chart_id=chart_id,
                title=title,
                chart_type=chart_type,
                labels=[str(value) for value in labels],
                series=normalized_series,
                unit=str(item["unit"]) if item.get("unit") is not None else None,
            )
    if isinstance(item.get("labels"), list) and isinstance(item.get("values"), list):
        values = [_decimal_string(value) or "" for value in item["values"]]
        if values:
            return NormalizedChartSpec(
                chart_id=chart_id,
                title=title,
                chart_type="line",
                labels=[str(value) for value in item["labels"]],
                series=[
                    NormalizedChartSeries(
                        name=str(item.get("metric_id") or item.get("name") or "series"),
                        decimal_values=values,
                        display_values=list(values),
                    )
                ],
            )

    if chart_type not in {"line", "bar", "pie", "table"}:
        chart_type = "table"
    if chart_type == "line" and isinstance(raw_series, list):
        normalized: list[NormalizedChartSeries] = []
        labels: list[str] = []
        for raw in raw_series:
            if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
                continue
            pairs = [pair for pair in raw["data"] if isinstance(pair, list) and len(pair) >= 2]
            if not labels:
                labels = [str(pair[0]) for pair in pairs]
            values = [_decimal_string(pair[1]) or "" for pair in pairs]
            normalized.append(
                NormalizedChartSeries(
                    name=str(raw.get("metric_id") or raw.get("name") or "series"),
                    decimal_values=values,
                    display_values=list(values),
                )
            )
        if normalized:
            return NormalizedChartSpec(
                chart_id=chart_id,
                title=title,
                chart_type="line",
                labels=labels,
                series=normalized,
            )
    if chart_type in {"bar", "pie"}:
        normalized = _normalize_categorical_chart(
            chart_id,
            title,
            chart_type,
            raw_series,
            table_item,
        )
        if normalized is not None:
            return normalized
    return NormalizedChartSpec(
        chart_id=chart_id,
        title=title,
        chart_type=chart_type,
        render_warning=(
            None
            if chart_type == "table"
            else "chart payload requires the R2 chart normalizer; use its frozen data table"
        ),
    )


def _normalize_categorical_chart(
    chart_id: str,
    title: str,
    chart_type: str,
    raw_series: Any,
    table_item: Any,
) -> NormalizedChartSpec | None:
    if not isinstance(raw_series, list) or not raw_series or not isinstance(raw_series[0], dict):
        return None
    rows = raw_series[0].get("data")
    columns = table_item.get("columns") if isinstance(table_item, dict) else None
    if not isinstance(rows, list) or not isinstance(columns, list) or not columns:
        return None
    value_index = _categorical_value_index([str(column) for column in columns], chart_type)
    if value_index is None:
        return None
    label_end = _categorical_label_end([str(column) for column in columns], value_index)
    labels: list[str] = []
    values: list[str] = []
    for row in rows:
        if not isinstance(row, list) or len(row) <= value_index:
            continue
        label = " · ".join(
            str(value) for value in row[:label_end] if value is not None and str(value).strip()
        )
        labels.append(label or "unknown")
        values.append(_decimal_string(row[value_index]) or "")
    if not labels:
        return None
    resolved_type = "bar" if chart_type == "pie" and len(labels) > 8 else chart_type
    warning = (
        "pie category count exceeds 8; degraded to bar"
        if chart_type == "pie" and resolved_type == "bar"
        else None
    )
    return NormalizedChartSpec(
        chart_id=chart_id,
        title=title,
        chart_type=resolved_type,
        labels=labels,
        series=[
            NormalizedChartSeries(
                name=str(columns[value_index]),
                decimal_values=values,
                display_values=list(values),
            )
        ],
        render_warning=warning,
    )


def _categorical_value_index(columns: list[str], chart_type: str) -> int | None:
    if "current_value" in columns:
        return columns.index("current_value")
    if chart_type == "pie" and columns[-1] == "share_pct" and len(columns) >= 2:
        return len(columns) - 2
    return len(columns) - 1 if len(columns) >= 2 else None


def _categorical_label_end(columns: list[str], value_index: int) -> int:
    governed_value_columns = {
        "previous_value",
        "current_value",
        "delta",
        "delta_pct",
        "share_pct",
    }
    for index, column in enumerate(columns[:value_index]):
        if column in governed_value_columns:
            return max(index, 1)
    return max(value_index, 1)


def _decimal_string(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    try:
        Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return text


def _period_label(snapshot: ReportSnapshot) -> str:
    return f"{snapshot.period_start.isoformat()} 至 {snapshot.period_end.isoformat()}"


def _report_title(report_type: str) -> str:
    return {
        "sales_summary": "销售分析报告",
        "analysis_result": "经营分析报告",
    }.get(report_type, report_type)
