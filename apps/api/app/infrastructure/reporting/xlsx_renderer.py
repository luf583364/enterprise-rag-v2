"""Formal business XLSX rendering from an immutable ReportRenderModel."""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.drawing.image import Image as WorksheetImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.domain.reporting.chart_spec import NormalizedChartSpec
from app.domain.reporting.render_model import RenderTable, ReportRenderModel
from app.infrastructure.reporting.chart_renderer import ChartRenderError, ChartRenderer

_INVALID_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")
_FORMULA_PREFIXES = ("=", "+", "-", "@")
_ORDER_COLUMN_TOKENS = (
    "order_no",
    "orderno",
    "ordernum",
    "order_id",
    "订单号",
    "订单编号",
)
_AMOUNT_COLUMN_TOKENS = (
    "amount",
    "sales",
    "revenue",
    "price",
    "cost",
    "金额",
    "销售额",
    "销售总额",
    "单价",
)
_INTEGER_COLUMN_TOKENS = (
    "count",
    "quantity",
    "qty",
    "订单数",
    "数量",
)
_PERCENT_COLUMN_TOKENS = (
    "rate",
    "percent",
    "pct",
    "同比",
    "环比",
    "占比",
)

_BRAND = "2F6D55"
_BRAND_DARK = "183F31"
_BRAND_PALE = "E9F2ED"
_HEADER_FILL = PatternFill("solid", fgColor=_BRAND)
_SUBHEADER_FILL = PatternFill("solid", fgColor=_BRAND_PALE)
_ZEBRA_FILL = PatternFill("solid", fgColor="F6F8F6")
_THIN_BORDER = Border(bottom=Side(style="thin", color="D9E2DC"))


class XlsxRenderError(ValueError):
    pass


class XlsxRenderLimitExceeded(XlsxRenderError):
    pass


class XlsxReportRenderer:
    """Render a readable workbook without querying or recalculating facts."""

    def __init__(
        self,
        *,
        chart_renderer: ChartRenderer | None = None,
        max_rows: int = 100_000,
        max_cells: int = 1_000_000,
    ) -> None:
        self._chart_renderer = chart_renderer or ChartRenderer()
        self.max_rows = max_rows
        self.max_cells = max_cells

    def business_row_count(self, model: ReportRenderModel) -> int:
        detail_rows = len(model.detail.rows) if model.detail.available else 0
        table_rows = sum(len(table.rows) for table in model.tables if not table.is_detail)
        chart_rows = sum(len(chart.labels) for chart in model.charts)
        return len(model.kpis) + table_rows + chart_rows + detail_rows

    def render(
        self,
        model: ReportRenderModel,
        *,
        include_technical_lineage: bool = True,
    ) -> bytes:
        self._validate(model)
        workbook = Workbook()
        workbook.iso_dates = True
        used_names: set[str] = set()
        image_streams: list[io.BytesIO] = []

        summary = workbook.active
        summary.title = safe_sheet_name("报告摘要", used_names)
        self._render_summary(
            summary,
            model,
            image_streams,
            include_technical_lineage=include_technical_lineage,
        )

        if model.kpis:
            kpi_sheet = workbook.create_sheet(safe_sheet_name("KPI 数据", used_names))
            if include_technical_lineage:
                self._render_kpis(kpi_sheet, model)
            else:
                self._render_business_kpis(kpi_sheet, model)

        trend_charts = [chart for chart in model.charts if chart.chart_type == "line"]
        if trend_charts:
            self._render_chart_sections(
                workbook.create_sheet(safe_sheet_name("趋势分析", used_names)),
                trend_charts,
            )

        ranking_charts = [chart for chart in model.charts if chart.chart_type in {"bar", "pie"}]
        business_tables = [table for table in model.tables if not table.is_detail]
        if ranking_charts or business_tables:
            self._render_rankings(
                workbook.create_sheet(safe_sheet_name("排名与分布", used_names)),
                ranking_charts,
                business_tables,
            )

        if model.charts:
            chart_sheet = workbook.create_sheet(safe_sheet_name("图表数据", used_names))
            if include_technical_lineage:
                self._render_chart_data(chart_sheet, model)
            else:
                self._render_business_chart_data(chart_sheet, model)

        if model.detail.available:
            detail = workbook.create_sheet(safe_sheet_name("订单明细", used_names))
            self._render_detail(detail, model)

        if model.kpis or model.lineage.metric_versions:
            definition_sheet = workbook.create_sheet(safe_sheet_name("指标口径", used_names))
            if include_technical_lineage:
                self._render_metric_definitions(definition_sheet, model)
            else:
                self._render_business_metric_definitions(definition_sheet, model)

        scope_sheet_name = "口径与追溯" if include_technical_lineage else "口径与范围"
        scope_sheet = workbook.create_sheet(safe_sheet_name(scope_sheet_name, used_names))
        if include_technical_lineage:
            self._render_lineage(scope_sheet, model)
        else:
            self._render_business_scope(scope_sheet, model)

        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()

    def _validate(self, model: ReportRenderModel) -> None:
        if model.detail.available and model.detail.frozen_row_count != len(model.detail.rows):
            raise XlsxRenderLimitExceeded("冻结明细不完整，已拒绝导出")
        for table in model.tables:
            if table.total_rows != len(table.rows):
                raise XlsxRenderLimitExceeded(f"冻结业务表 {table.table_id} 不完整，已拒绝导出")
        row_count = self.business_row_count(model)
        if row_count > self.max_rows:
            raise XlsxRenderLimitExceeded("正式 XLSX 行数超过上限，请缩小范围后重试")
        cell_count = (
            sum(
                len(table.columns) * len(table.rows)
                for table in model.tables
                if not table.is_detail
            )
            + len(model.detail.columns) * len(model.detail.rows)
            + sum(len(chart.labels) * max(len(chart.series), 1) for chart in model.charts)
            + len(model.kpis) * 8
        )
        if cell_count > self.max_cells:
            raise XlsxRenderLimitExceeded("正式 XLSX 单元格数量超过上限，请缩小范围后重试")

    def _render_summary(
        self,
        sheet: Worksheet,
        model: ReportRenderModel,
        image_streams: list[io.BytesIO],
        *,
        include_technical_lineage: bool,
    ) -> None:
        sheet.merge_cells("A1:H2")
        title = sheet["A1"]
        title.value = safe_excel_text(model.report.title)
        title.font = Font(size=22, bold=True, color="FFFFFF")
        title.fill = PatternFill("solid", fgColor=_BRAND_DARK)
        title.alignment = Alignment(vertical="center")
        for row in sheet["A1:H2"]:
            for cell in row:
                cell.fill = PatternFill("solid", fgColor=_BRAND_DARK)

        metadata = (
            ("报告周期", model.report.period_label),
            ("数据来源", model.report.source_name),
            ("来源版本", model.report.source_version),
            ("数据截止时间", model.report.data_as_of),
            ("报告生成时间", model.report.report_created_at),
        )
        if include_technical_lineage:
            metadata += (("Snapshot Hash", model.report.snapshot_content_hash),)
        for row_index, (label, value) in enumerate(metadata, start=4):
            _set_cell(sheet.cell(row_index, 1), label)
            sheet.cell(row_index, 1).font = Font(bold=True, color=_BRAND_DARK)
            _set_cell(sheet.cell(row_index, 2), value)
            sheet.merge_cells(start_row=row_index, start_column=2, end_row=row_index, end_column=8)

        kpi_row = 11
        for index, kpi in enumerate(model.kpis[:5]):
            column = 1 + index * 2
            sheet.merge_cells(
                start_row=kpi_row,
                start_column=column,
                end_row=kpi_row,
                end_column=min(column + 1, 8),
            )
            sheet.merge_cells(
                start_row=kpi_row + 1,
                start_column=column,
                end_row=kpi_row + 2,
                end_column=min(column + 1, 8),
            )
            _set_cell(sheet.cell(kpi_row, column), kpi.label)
            sheet.cell(kpi_row, column).font = Font(bold=True, color=_BRAND)
            _set_cell(
                sheet.cell(kpi_row + 1, column),
                kpi.raw_decimal_string or kpi.display_value,
                semantic_name=kpi.metric_id,
            )
            sheet.cell(kpi_row + 1, column).font = Font(size=16, bold=True)

        narrative_row = 15
        _section_title(sheet, narrative_row, "描述性结论", end_column=8)
        sheet.merge_cells(
            start_row=narrative_row + 1,
            start_column=1,
            end_row=narrative_row + 4,
            end_column=8,
        )
        governed_narratives = [
            (
                f"{item.title}\n{item.body}\n依据：{' + '.join(item.citation_ids)}"
                if include_technical_lineage
                else f"{item.title}\n{item.body}"
            )
            for item in model.business_narratives()
        ]
        narrative_text = "\n\n".join(
            dict.fromkeys([model.executive_summary.narrative, *governed_narratives])
        )
        _set_cell(sheet.cell(narrative_row + 1, 1), narrative_text)
        sheet.cell(narrative_row + 1, 1).alignment = Alignment(wrap_text=True, vertical="top")

        chart_row = narrative_row + 6
        chart = next((item for item in model.charts if item.chart_type != "table"), None)
        if chart is not None:
            try:
                image_stream = io.BytesIO(self._chart_renderer.render_png(chart))
                image_streams.append(image_stream)
                image = WorksheetImage(image_stream)
                image.width = 720
                image.height = 360
                sheet.add_image(image, f"A{chart_row}")
                chart_row += 19
            except ChartRenderError:
                _set_cell(sheet.cell(chart_row, 1), "主图不可用，详见图表数据 Sheet。")
                chart_row += 2

        _section_title(sheet, chart_row, "限制说明", end_column=8)
        limitations = model.executive_summary.limitations or ["无额外限制说明。"]
        for offset, limitation in enumerate(limitations, start=1):
            sheet.merge_cells(
                start_row=chart_row + offset,
                start_column=1,
                end_row=chart_row + offset,
                end_column=8,
            )
            _set_cell(sheet.cell(chart_row + offset, 1), f"• {limitation}")

        sheet.sheet_view.showGridLines = False
        sheet.freeze_panes = "A4"
        sheet.column_dimensions["A"].width = 20
        for column in range(2, 9):
            sheet.column_dimensions[get_column_letter(column)].width = 16
        _print_setup(sheet, orientation="portrait")

    def _render_kpis(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        headers = (
            "指标 ID",
            "指标名称",
            "原始值",
            "展示值",
            "单位",
            "对比值",
            "对比率",
            "状态",
        )
        _write_header(sheet, headers)
        for row_index, kpi in enumerate(model.kpis, start=2):
            values = (
                kpi.metric_id,
                kpi.label,
                kpi.raw_decimal_string,
                kpi.display_value,
                kpi.unit,
                kpi.comparison_value,
                kpi.comparison_rate,
                kpi.status,
            )
            for column, value in enumerate(values, start=1):
                semantic = kpi.metric_id
                if column == 7:
                    semantic = f"{semantic}_rate"
                _set_cell(sheet.cell(row_index, column), value, semantic_name=semantic)
            _zebra(sheet, row_index, len(headers))
        _finalize_tabular_sheet(sheet, len(headers), max(sheet.max_row, 1))

    def _render_business_kpis(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        headers = ("指标名称", "精确值", "展示值", "单位")
        _write_header(sheet, headers)
        for row_index, kpi in enumerate(model.kpis, start=2):
            values = (
                kpi.label,
                kpi.raw_decimal_string,
                kpi.display_value,
                kpi.unit,
            )
            for column, value in enumerate(values, start=1):
                _set_cell(
                    sheet.cell(row_index, column),
                    value,
                    semantic_name=kpi.metric_id,
                )
            _zebra(sheet, row_index, len(headers))
        _finalize_tabular_sheet(sheet, len(headers), max(sheet.max_row, 1))

    def _render_chart_sections(self, sheet: Worksheet, charts: list[NormalizedChartSpec]) -> None:
        row = 1
        for chart in charts:
            row = _write_chart_block(sheet, row, chart)
        _finish_blocks(sheet)

    def _render_rankings(
        self,
        sheet: Worksheet,
        charts: list[NormalizedChartSpec],
        tables: list[RenderTable],
    ) -> None:
        row = 1
        for chart in charts:
            row = _write_chart_block(sheet, row, chart)
        for table in tables:
            row = _write_table_block(sheet, row, table)
        _finish_blocks(sheet)

    def _render_chart_data(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        headers = (
            "图表 ID",
            "标题",
            "类型",
            "类别",
            "系列",
            "冻结值",
            "展示值",
            "单位",
            "渲染提示",
        )
        _write_header(sheet, headers)
        row_index = 2
        for chart in model.charts:
            if not chart.series:
                values = (
                    chart.chart_id,
                    chart.title,
                    chart.chart_type,
                    "",
                    "",
                    "",
                    "",
                    chart.unit,
                    chart.render_warning,
                )
                for column, value in enumerate(values, start=1):
                    _set_cell(sheet.cell(row_index, column), value)
                row_index += 1
                continue
            for series in chart.series:
                for index, label in enumerate(chart.labels):
                    frozen = (
                        series.decimal_values[index] if index < len(series.decimal_values) else ""
                    )
                    display = (
                        series.display_values[index] if index < len(series.display_values) else ""
                    )
                    values = (
                        chart.chart_id,
                        chart.title,
                        chart.chart_type,
                        label,
                        series.name,
                        frozen,
                        display,
                        chart.unit,
                        chart.render_warning,
                    )
                    for column, value in enumerate(values, start=1):
                        semantic = f"chart_{chart.unit or ''}" if column == 6 else None
                        _set_cell(sheet.cell(row_index, column), value, semantic_name=semantic)
                    _zebra(sheet, row_index, len(headers))
                    row_index += 1
        _finalize_tabular_sheet(sheet, len(headers), max(row_index - 1, 1))

    def _render_business_chart_data(
        self,
        sheet: Worksheet,
        model: ReportRenderModel,
    ) -> None:
        headers = ("图表标题", "类别", "系列", "精确值", "展示值", "单位")
        _write_header(sheet, headers)
        row_index = 2
        for chart in model.charts:
            for series in chart.series:
                for index, label in enumerate(chart.labels):
                    frozen = (
                        series.decimal_values[index] if index < len(series.decimal_values) else ""
                    )
                    display = (
                        series.display_values[index] if index < len(series.display_values) else ""
                    )
                    values = (
                        chart.title,
                        label,
                        series.name,
                        frozen,
                        display,
                        chart.unit,
                    )
                    for column, value in enumerate(values, start=1):
                        _set_cell(sheet.cell(row_index, column), value)
                    _zebra(sheet, row_index, len(headers))
                    row_index += 1
        _finalize_tabular_sheet(sheet, len(headers), max(row_index - 1, 1))

    def _render_detail(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        _write_header(sheet, tuple(model.detail.columns))
        for row_index, row in enumerate(model.detail.rows, start=2):
            for column_index, column_name in enumerate(model.detail.columns, start=1):
                value = row[column_index - 1] if column_index - 1 < len(row) else None
                _set_cell(
                    sheet.cell(row_index, column_index),
                    value,
                    semantic_name=column_name,
                    force_text=_is_order_column(column_name),
                )
            _zebra(sheet, row_index, len(model.detail.columns))
        _finalize_tabular_sheet(
            sheet, len(model.detail.columns), max(len(model.detail.rows) + 1, 1)
        )

    def _render_metric_definitions(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        headers = ("指标 ID", "指标名称", "单位", "状态", "口径版本", "说明")
        _write_header(sheet, headers)
        for row_index, kpi in enumerate(model.kpis, start=2):
            values = (
                kpi.metric_id,
                kpi.label,
                kpi.unit,
                kpi.status,
                model.lineage.metric_versions.get(kpi.metric_id, "未在快照中声明"),
                "指标数值来自冻结快照；本工作簿不使用公式重新计算。",
            )
            for column, value in enumerate(values, start=1):
                _set_cell(sheet.cell(row_index, column), value)
            _zebra(sheet, row_index, len(headers))
        _finalize_tabular_sheet(sheet, len(headers), max(sheet.max_row, 1))

    def _render_business_metric_definitions(
        self,
        sheet: Worksheet,
        model: ReportRenderModel,
    ) -> None:
        headers = ("指标名称", "单位", "口径说明")
        _write_header(sheet, headers)
        for row_index, kpi in enumerate(model.kpis, start=2):
            values = (
                kpi.label,
                kpi.unit,
                "指标数值来自同一冻结分析结果；本工作簿不重新计算。",
            )
            for column, value in enumerate(values, start=1):
                _set_cell(sheet.cell(row_index, column), value)
            _zebra(sheet, row_index, len(headers))
        _finalize_tabular_sheet(sheet, len(headers), max(sheet.max_row, 1))

    def _render_lineage(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        _write_header(sheet, ("追溯字段", "冻结值"))
        rows = (
            ("报告 ID", model.report.report_id),
            ("报告类型", model.report.report_type),
            ("Snapshot Hash", model.report.snapshot_content_hash),
            ("Render Input Hash", model.render_input_hash),
            ("RenderModel Schema", model.schema_version),
            ("模板", f"{model.template_id}@{model.template_version}"),
            ("渲染器", model.renderer_version),
            (
                "来源模板",
                f"{model.lineage.source_template_id}@{model.lineage.source_template_version}",
            ),
            ("数据来源", model.report.source_name),
            ("来源版本", model.report.source_version),
            ("数据截止时间", model.report.data_as_of),
            ("报告创建时间", model.report.report_created_at),
            ("报告创建者", model.report.report_created_by),
            ("Trace ID", model.report.trace_id or "—"),
            ("Release ID", model.lineage.release_id or "—"),
            ("来源查询 ID", "\n".join(model.lineage.source_query_ids) or "—"),
            (
                "Evidence 引用 ID",
                "\n".join(
                    str(item["citation_id"])
                    for item in model.lineage.source_snapshot.get("citations", [])
                    if isinstance(item, dict) and item.get("citation_id")
                )
                or "—",
            ),
            ("限制说明", "\n".join(model.executive_summary.limitations) or "—"),
        )
        for row_index, (label, value) in enumerate(rows, start=2):
            _set_cell(sheet.cell(row_index, 1), label)
            _set_cell(sheet.cell(row_index, 2), value)
            sheet.cell(row_index, 2).alignment = Alignment(wrap_text=True, vertical="top")
            _zebra(sheet, row_index, 2)
        _finalize_tabular_sheet(sheet, 2, len(rows) + 1)

    def _render_business_scope(self, sheet: Worksheet, model: ReportRenderModel) -> None:
        _write_header(sheet, ("业务字段", "值"))
        rows = (
            ("报告名称", model.report.title),
            ("统计期间", model.report.period_label),
            ("数据来源", model.report.source_name),
            ("来源版本", model.report.source_version),
            ("数据截止时间", model.report.data_as_of),
            ("报告创建时间", model.report.report_created_at),
            ("创建者角色", model.report.report_created_by_role),
            ("限制说明", "\n".join(model.executive_summary.limitations) or "无额外限制说明。"),
        )
        for row_index, (label, value) in enumerate(rows, start=2):
            _set_cell(sheet.cell(row_index, 1), label)
            _set_cell(sheet.cell(row_index, 2), value)
            sheet.cell(row_index, 2).alignment = Alignment(wrap_text=True, vertical="top")
            _zebra(sheet, row_index, 2)
        _finalize_tabular_sheet(sheet, 2, len(rows) + 1)


def safe_sheet_name(raw: str, used: set[str]) -> str:
    base = _INVALID_SHEET_CHARS.sub("_", str(raw)).strip(" '")[:31] or "数据"
    candidate = base
    counter = 2
    while candidate in used:
        suffix = f"-{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def safe_excel_text(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _set_cell(
    cell: Cell,
    value: Any,
    *,
    semantic_name: str | None = None,
    force_text: bool = False,
) -> None:
    if value is None:
        cell.value = ""
        return
    if isinstance(value, (datetime, date)):
        if isinstance(value, datetime) and value.tzinfo is not None:
            value = value.replace(tzinfo=None)
        cell.value = value
        cell.number_format = "yyyy-mm-dd hh:mm:ss" if isinstance(value, datetime) else "yyyy-mm-dd"
        return
    if isinstance(value, bool):
        cell.value = value
        return
    if force_text:
        cell.value = safe_excel_text(value)
        cell.number_format = "@"
        return
    if isinstance(value, (int, float, Decimal)):
        _set_numeric(cell, Decimal(str(value)), semantic_name)
        return
    text = str(value)
    decimal = _parse_decimal(text)
    if decimal is not None and _is_numeric_column(semantic_name):
        _set_numeric(cell, decimal, semantic_name)
        return
    cell.value = safe_excel_text(text)
    cell.number_format = "@" if text.startswith(_FORMULA_PREFIXES) else "General"


def _set_numeric(cell: Cell, value: Decimal, semantic_name: str | None) -> None:
    significant_digits = len(value.as_tuple().digits)
    if significant_digits > 15:
        cell.value = format(value, "f")
        cell.number_format = "@"
        return
    cell.value = value
    name = (semantic_name or "").lower()
    if _contains_any(name, _PERCENT_COLUMN_TOKENS):
        cell.number_format = "0.00%" if abs(value) <= 1 else '0.00"%"'
    elif _contains_any(name, _INTEGER_COLUMN_TOKENS):
        cell.number_format = "#,##0"
    elif _contains_any(name, _AMOUNT_COLUMN_TOKENS):
        cell.number_format = "#,##0.00"
    else:
        cell.number_format = "#,##0.00"


def _parse_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _is_numeric_column(name: str | None) -> bool:
    lowered = (name or "").lower()
    return _contains_any(
        lowered,
        _AMOUNT_COLUMN_TOKENS + _INTEGER_COLUMN_TOKENS + _PERCENT_COLUMN_TOKENS,
    )


def _is_order_column(name: str) -> bool:
    lowered = name.lower().replace(" ", "")
    return _contains_any(lowered, _ORDER_COLUMN_TOKENS)


def _contains_any(value: str, tokens: tuple[str, ...]) -> bool:
    return any(token in value for token in tokens)


def _write_header(sheet: Worksheet, headers: tuple[str, ...]) -> None:
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(1, column)
        cell.value = safe_excel_text(header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 28


def _section_title(sheet: Worksheet, row: int, title: str, *, end_column: int) -> None:
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end_column)
    cell = sheet.cell(row, 1)
    cell.value = safe_excel_text(title)
    cell.font = Font(bold=True, color=_BRAND_DARK)
    cell.fill = _SUBHEADER_FILL
    cell.alignment = Alignment(vertical="center")


def _write_chart_block(sheet: Worksheet, start_row: int, chart: NormalizedChartSpec) -> int:
    series_count = max(len(chart.series), 1)
    end_column = max(series_count + 1, 2)
    _section_title(sheet, start_row, chart.title, end_column=end_column)
    headers = [chart.x_axis_label or "类别"] + [series.name for series in chart.series]
    if len(headers) == 1:
        headers.append("冻结值")
    header_row = start_row + 1
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(header_row, column)
        cell.value = safe_excel_text(header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
    for index, label in enumerate(chart.labels):
        row_index = header_row + index + 1
        _set_cell(sheet.cell(row_index, 1), label)
        for series_index, series in enumerate(chart.series, start=2):
            value = series.decimal_values[index] if index < len(series.decimal_values) else None
            _set_cell(
                sheet.cell(row_index, series_index),
                value,
                semantic_name=f"chart_{chart.unit or ''}",
            )
        _zebra(sheet, row_index, end_column)
    warning_row = header_row + len(chart.labels) + 1
    if chart.render_warning:
        _set_cell(sheet.cell(warning_row, 1), f"提示：{chart.render_warning}")
        warning_row += 1
    return warning_row + 1


def _write_table_block(sheet: Worksheet, start_row: int, table: RenderTable) -> int:
    end_column = max(len(table.columns), 2)
    _section_title(sheet, start_row, table.title, end_column=end_column)
    header_row = start_row + 1
    for column, header in enumerate(table.columns, start=1):
        cell = sheet.cell(header_row, column)
        cell.value = safe_excel_text(header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
    for offset, row in enumerate(table.rows, start=1):
        row_index = header_row + offset
        for column, column_name in enumerate(table.columns, start=1):
            value = row[column - 1] if column - 1 < len(row) else None
            _set_cell(
                sheet.cell(row_index, column),
                value,
                semantic_name=column_name,
                force_text=_is_order_column(column_name),
            )
        _zebra(sheet, row_index, len(table.columns))
    next_row = header_row + len(table.rows) + 1
    if table.render_warning:
        _set_cell(sheet.cell(next_row, 1), f"提示：{table.render_warning}")
        next_row += 1
    return next_row + 1


def _zebra(sheet: Worksheet, row_index: int, columns: int) -> None:
    for column in range(1, columns + 1):
        cell = sheet.cell(row_index, column)
        cell.border = _THIN_BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        if row_index % 2 == 0:
            cell.fill = _ZEBRA_FILL


def _finalize_tabular_sheet(sheet: Worksheet, columns: int, rows: int) -> None:
    sheet.freeze_panes = "A2"
    if columns and rows:
        sheet.auto_filter.ref = f"A1:{get_column_letter(columns)}{rows}"
    _fit_columns(sheet, columns)
    _print_setup(sheet, orientation="landscape")


def _finish_blocks(sheet: Worksheet) -> None:
    _fit_columns(sheet, sheet.max_column)
    sheet.freeze_panes = "A2"
    _print_setup(sheet, orientation="landscape")


def _fit_columns(sheet: Worksheet, columns: int) -> None:
    for column in range(1, columns + 1):
        letter = get_column_letter(column)
        width = 12
        for cell in sheet[letter]:
            if cell.value is not None:
                width = max(width, min(len(str(cell.value)) + 2, 48))
        sheet.column_dimensions[letter].width = width


def _print_setup(sheet: Worksheet, *, orientation: str) -> None:
    sheet.page_setup.orientation = orientation
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_options.horizontalCentered = True
    sheet.sheet_view.showGridLines = False
