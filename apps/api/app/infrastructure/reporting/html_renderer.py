"""Formal offline HTML reports rendered from a ReportRenderModel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from markupsafe import Markup

from app.domain.reporting.render_model import (
    REPORT_PERIOD_TABLE_TITLES,
    RenderTable,
    ReportRenderModel,
)
from app.domain.reporting.template_models import ReportRenderTemplateRegistry
from app.infrastructure.reporting.chart_renderer import ChartRenderer
from app.infrastructure.reporting.template_loader import ReportTemplateLoader


@dataclass(frozen=True)
class HtmlChartView:
    title: str
    chart_type: str
    data_uri: str | None
    warning: str | None
    fallback_table: RenderTable | None


@dataclass(frozen=True)
class HtmlDimensionSection:
    """A report page assembled only from already-frozen chart/table labels."""

    key: str
    title: str
    subtitle: str
    charts: tuple[HtmlChartView, ...]
    tables: tuple[RenderTable, ...]
    narratives: tuple[HtmlNarrativeBlock, ...]


@dataclass(frozen=True)
class HtmlNarrativeBlock:
    """An already-verified narrative copied from the frozen snapshot."""

    title: str
    body: str
    evidence: str | None


@dataclass(frozen=True)
class HtmlNarrativeView:
    """Presentation-only page plan.

    The view is deliberately derived from ``ReportRenderModel`` rather than a
    query service.  It makes page presence explicit so a report never pads a
    missing product/customer/region section with a decorative empty page.
    """

    primary_kpis: tuple[Any, ...]
    supporting_kpis: tuple[Any, ...]
    change_facts: tuple[str, ...]
    trend_charts: tuple[HtmlChartView, ...]
    trend_tables: tuple[RenderTable, ...]
    dimension_sections: tuple[HtmlDimensionSection, ...]
    executive_narratives: tuple[HtmlNarrativeBlock, ...]
    performance_narratives: tuple[HtmlNarrativeBlock, ...]
    governance_narratives: tuple[HtmlNarrativeBlock, ...]
    source_query_ids: tuple[str, ...]
    page_numbers: dict[str, int]
    page_count: int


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

    def render(
        self,
        model: ReportRenderModel,
        *,
        max_detail_rows: int = 20,
        include_technical_lineage: bool = True,
    ) -> bytes:
        if max_detail_rows < 0 or max_detail_rows > 20:
            raise ValueError("HTML preview detail limit must be between 0 and 20")
        rows = model.detail.rows[:max_detail_rows]
        caption = (
            f"预览 {len(rows)} / {model.detail.frozen_row_count} 行；"
            "完整明细请使用受权限控制的分页接口。"
        )
        return self._render(
            model,
            detail_rows=rows,
            detail_caption=caption,
            formal_export=False,
            include_technical_lineage=include_technical_lineage,
        )

    def render_export(
        self,
        model: ReportRenderModel,
        *,
        max_detail_rows: int,
        include_technical_lineage: bool = True,
    ) -> bytes:
        """Render a formal offline document from frozen rows only.

        Formal exports never truncate silently and never query a source system.
        """
        if max_detail_rows < 0:
            raise ValueError("PDF detail limit must be non-negative")
        if model.detail.frozen_row_count > max_detail_rows:
            raise ValueError("PDF 明细行数超过上限，请缩小范围后重试")
        rows = model.detail.rows
        caption = (
            f"正式报表共 {model.detail.frozen_row_count} 行冻结明细；所有行均来自同一不可变快照。"
        )
        return self._render(
            model,
            detail_rows=rows,
            detail_caption=caption,
            formal_export=True,
            include_technical_lineage=include_technical_lineage,
        )

    def _render(
        self,
        model: ReportRenderModel,
        *,
        detail_rows: list[list[Any]],
        detail_caption: str,
        formal_export: bool,
        include_technical_lineage: bool,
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
        view = _narrative_view(
            model,
            chart_views=chart_views,
            tables=tuple(table for table in model.tables if not table.is_detail),
            max_kpis=definition.max_kpis,
            include_cover=formal_export,
        )
        document = template.render(
            model=model,
            view=view,
            detail_rows=detail_rows,
            detail_caption=detail_caption,
            formal_export=formal_export,
            include_technical_lineage=include_technical_lineage,
            brand_seal_data_uri=self._loader.read_data_uri(
                model.template_id,
                "dhe-brand-seal-transparent.png",
            ),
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
                chart_type=spec.chart_type,
                data_uri=None,
                warning="图表暂不可用，已保留冻结数据表",
                fallback_table=fallback_table,
            )
        return HtmlChartView(
            title=spec.title,
            chart_type=spec.chart_type,
            data_uri=data_uri,
            warning=spec.render_warning,
            fallback_table=fallback_table,
        )


def _narrative_view(
    model: ReportRenderModel,
    *,
    chart_views: list[HtmlChartView],
    tables: tuple[RenderTable, ...],
    max_kpis: int,
    include_cover: bool = True,
) -> HtmlNarrativeView:
    """Make the report page plan without inferring new business facts.

    We only use labels, warning fields, and optional frozen observation/follow
    up fields already present in the snapshot governance metadata.  In
    particular, a missing product or region field is not guessed from data
    values and it cannot create a page or a conclusion by itself.
    """

    kpis = tuple(model.kpis[:max_kpis])
    sales_core = tuple(
        kpi
        for kpi in kpis
        if kpi.metric_id
        in {
            "sales_amount_total",
            "sales_order_count",
        }
    )
    primary_kpis = (
        tuple(sorted(sales_core, key=lambda item: item.metric_id != "sales_amount_total"))
        or kpis[:4]
    )
    supporting_kpis = tuple(kpi for kpi in kpis if kpi not in primary_kpis)
    changes = tuple(_comparison_fact(kpi) for kpi in kpis if _comparison_fact(kpi))
    trend_charts = tuple(chart for chart in chart_views if _chart_kind(chart) == "line")
    paired_trend_table_ids = {
        chart.fallback_table.table_id for chart in trend_charts if chart.fallback_table is not None
    }
    trend_tables = tuple(
        table
        for table in tables
        if table.table_id in paired_trend_table_ids
        or _label_matches(
            f"{table.table_id} {table.title}",
            ("trend", "momentum", "趋势", "时间", "月度"),
        )
    )[:1]
    structural_charts = tuple(
        chart for chart in chart_views if _chart_kind(chart) in {"bar", "pie"}
    )
    # Period aggregates are already shown in KPI comparisons, not distribution pages.
    structural_tables = tuple(
        table
        for table in tables
        if table not in trend_tables and table.title not in REPORT_PERIOD_TABLE_TITLES.values()
    )
    narratives = _report_narratives(model)
    dimension_sections = _dimension_sections(
        structural_charts,
        structural_tables,
        narratives=narratives,
    )

    keys = ["cover", "executive"] if include_cover else ["executive"]
    if kpis or trend_charts or trend_tables:
        keys.append("performance")
    keys.extend(section.key for section in dimension_sections)
    if model.detail.available:
        keys.append("detail")
    keys.append("governance")
    page_numbers = {key: index for index, key in enumerate(keys, start=1)}

    source_refs = tuple(model.lineage.source_query_ids)
    if not source_refs:
        citations = model.lineage.source_snapshot.get("citations", [])
        source_refs = tuple(
            str(item["citation_id"])
            for item in citations
            if isinstance(item, dict) and item.get("citation_id")
        )
    return HtmlNarrativeView(
        primary_kpis=primary_kpis,
        supporting_kpis=supporting_kpis,
        change_facts=changes,
        trend_charts=trend_charts,
        trend_tables=trend_tables,
        dimension_sections=dimension_sections,
        executive_narratives=narratives.get("executive", ()),
        performance_narratives=narratives.get("performance", ()),
        governance_narratives=narratives.get("governance", ()),
        source_query_ids=source_refs,
        page_numbers=page_numbers,
        page_count=len(keys),
    )


def _chart_kind(chart: HtmlChartView) -> str:
    return chart.chart_type


def _comparison_fact(kpi: Any) -> str | None:
    if kpi.comparison_rate is not None:
        return f"{kpi.label}：本期 {kpi.display_value}{_unit(kpi)}，相对比较期变化 {kpi.comparison_rate}%。"
    if kpi.comparison_value is not None:
        return f"{kpi.label}：本期 {kpi.display_value}{_unit(kpi)}，比较值 {kpi.comparison_value}{_unit(kpi)}。"
    return None


def _unit(kpi: Any) -> str:
    return f" {kpi.unit}" if kpi.unit else ""


def _dimension_sections(
    charts: tuple[HtmlChartView, ...],
    tables: tuple[RenderTable, ...],
    *,
    narratives: dict[str, tuple[HtmlNarrativeBlock, ...]],
) -> tuple[HtmlDimensionSection, ...]:
    """Group pages by the names supplied by the frozen snapshot.

    These token checks are purely presentational labels.  They do not unlock a
    field, select a data source, or derive a new dimension.
    """

    groups = (
        (
            "product",
            "产品组合",
            "仅展示本次快照中已授权的产品相关序列与汇总表。",
            ("产品", "product"),
        ),
        (
            "customer_region",
            "客户与区域",
            "仅展示本次快照中已授权的客户或区域相关序列与汇总表。",
            ("客户", "customer", "区域", "region"),
        ),
        ("structure", "结构与分布", "仅展示本次快照中冻结的分布、排名或结构数据。", ()),
    )
    remaining_charts = list(charts)
    remaining_tables = list(tables)
    sections: list[HtmlDimensionSection] = []
    for key, title, subtitle, tokens in groups:
        if tokens:
            selected_charts = tuple(
                chart for chart in remaining_charts if _label_matches(chart.title, tokens)
            )
            selected_tables = tuple(
                table for table in remaining_tables if _label_matches(table.title, tokens)
            )
            remaining_charts = [chart for chart in remaining_charts if chart not in selected_charts]
            remaining_tables = [table for table in remaining_tables if table not in selected_tables]
        else:
            selected_charts = tuple(remaining_charts)
            selected_tables = tuple(remaining_tables)
        bound_narratives = tuple(
            item
            for table in selected_tables
            for item in narratives.get(f"dimension:{_group_id(table.table_id)}", ())
        )
        section_narratives = tuple(dict.fromkeys((*narratives.get(key, ()), *bound_narratives)))
        if selected_charts or selected_tables:
            # The 16-row budget fits current 12-period tables; longer/wider tables need renderer-aware pagination.
            table_pages: list[tuple[RenderTable, ...]] = []
            current_page: list[RenderTable] = []
            current_row_count = 0
            for table in selected_tables:
                table_row_count = len(table.rows)
                if current_page and (
                    len(current_page) == 2 or current_row_count + table_row_count > 16
                ):
                    table_pages.append(tuple(current_page))
                    current_page = []
                    current_row_count = 0
                current_page.append(table)
                current_row_count += table_row_count
            if current_page or not table_pages:
                table_pages.append(tuple(current_page))
            for page_index, page_tables in enumerate(table_pages):
                sections.append(
                    HtmlDimensionSection(
                        key=key if page_index == 0 else f"{key}_{page_index + 1}",
                        title=title if page_index == 0 else f"{title}（续 {page_index + 1}）",
                        subtitle=subtitle,
                        charts=selected_charts[:2] if page_index == 0 else (),
                        tables=page_tables,
                        narratives=section_narratives if page_index == 0 else (),
                    )
                )
    return tuple(sections)


def _label_matches(label: str, tokens: tuple[str, ...]) -> bool:
    lowered = label.lower()
    return any(token.lower() in lowered for token in tokens)


def _group_id(render_id: str) -> str:
    head, separator, tail = render_id.rpartition("-")
    return head if separator and tail.isdigit() else render_id


def _report_narratives(
    model: ReportRenderModel,
) -> dict[str, tuple[HtmlNarrativeBlock, ...]]:
    """Project optional delivery prose without deriving any new claims.

    The renderer consumes only typed ``ReportNarrativeSnapshotV1`` values that
    were frozen by Delivery. It never reads a free-form lineage dictionary or
    turns missing data, internal tasks, or raw values into prose.
    """

    grouped: dict[str, list[HtmlNarrativeBlock]] = {}
    for item in model.business_narratives():
        key = (
            f"dimension:{item.data_view_ids[0]}"
            if item.placement == "dimension"
            else item.placement
        )
        bucket = grouped.setdefault(key, [])
        if len(bucket) >= 2:
            continue
        bucket.append(
            HtmlNarrativeBlock(
                title=item.title,
                body=item.body,
                evidence=" + ".join(item.citation_ids),
            )
        )
    return {key: tuple(value) for key, value in grouped.items()}
