"""Formal offline HTML reports rendered from a ReportRenderModel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from markupsafe import Markup

from app.domain.reporting.render_model import RenderTable, ReportRenderModel
from app.domain.reporting.template_models import ReportRenderTemplateRegistry
from app.infrastructure.reporting.chart_renderer import ChartRenderer
from app.infrastructure.reporting.template_loader import ReportTemplateLoader


@dataclass(frozen=True)
class HtmlChartView:
    title: str
    data_uri: str | None
    warning: str | None
    fallback_table: RenderTable | None


class HtmlReportRenderer:
    def __init__(
        self,
        *,
        templates: ReportRenderTemplateRegistry | None = None,
        loader: ReportTemplateLoader | None = None,
        charts: ChartRenderer | None = None,
    ) -> None:
        self._templates = templates or ReportRenderTemplateRegistry()
        self._loader = loader or ReportTemplateLoader()
        self._charts = charts or ChartRenderer()

    def render(self, model: ReportRenderModel, *, max_detail_rows: int = 20) -> bytes:
        if max_detail_rows < 0 or max_detail_rows > 20:
            raise ValueError("HTML preview detail limit must be between 0 and 20")
        rows = model.detail.rows[:max_detail_rows]
        caption = (
            f"预览 {len(rows)} / {model.detail.frozen_row_count} 行；"
            "完整明细请使用受权限控制的分页接口。"
        )
        return self._render(model, detail_rows=rows, detail_caption=caption)

    def render_export(self, model: ReportRenderModel, *, max_detail_rows: int) -> bytes:
        """Render a formal offline document from frozen rows only.

        Formal exports never truncate silently and never query a source system.
        """
        if max_detail_rows < 0:
            raise ValueError("PDF detail limit must be non-negative")
        if model.detail.frozen_row_count > max_detail_rows:
            raise ValueError("PDF 明细行数超过上限，请缩小范围后重试")
        rows = model.detail.rows
        caption = f"冻结明细 {len(rows)} 行；内容来自不可变报告快照。"
        return self._render(model, detail_rows=rows, detail_caption=caption)

    def _render(
        self,
        model: ReportRenderModel,
        *,
        detail_rows: list[list[Any]],
        detail_caption: str,
    ) -> bytes:
        definition = self._templates.for_report_type(model.report.report_type)
        if (
            model.template_id != definition.template_id
            or model.template_version != definition.template_version
        ):
            raise ValueError("render model template does not match the registered template")

        environment = self._loader.environment(model.template_id)
        template = environment.get_template("report.html.j2")
        tables_by_id = {table.table_id: table for table in model.tables if not table.is_detail}
        chart_views = [
            self._chart_view(spec, tables_by_id.get(spec.chart_id))
            for spec in model.charts[: definition.max_primary_charts]
        ]
        document = template.render(
            model=model,
            kpis=model.kpis[: definition.max_kpis],
            charts=chart_views,
            tables=[table for table in model.tables if not table.is_detail],
            detail_rows=detail_rows,
            detail_caption=detail_caption,
            report_css=Markup(self._loader.read_text(model.template_id, "report.css")),
            report_print_css=Markup(self._loader.read_text(model.template_id, "report_print.css")),
        )
        return document.encode("utf-8")

    def _chart_view(
        self,
        spec,
        fallback_table: RenderTable | None,
    ) -> HtmlChartView:
        try:
            data_uri = self._charts.render_data_uri(spec)
        except Exception:
            return HtmlChartView(
                title=spec.title,
                data_uri=None,
                warning="图表暂不可用，已保留冻结数据表",
                fallback_table=fallback_table,
            )
        return HtmlChartView(
            title=spec.title,
            data_uri=data_uri,
            warning=spec.render_warning,
            fallback_table=fallback_table,
        )
