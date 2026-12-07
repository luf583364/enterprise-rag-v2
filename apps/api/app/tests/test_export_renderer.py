from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer
from app.tests._report_export_fixtures import sample_snapshot


def test_all_renderers_preserve_snapshot_fields_and_dynamic_xlsx_sheets():
    snapshot = sample_snapshot()
    model = ReportRenderService().build(snapshot)
    xlsx_renderer = XlsxReportRenderer()
    renderer = ExportRenderer(
        xlsx_renderer=lambda _snapshot: xlsx_renderer.render(model),
        xlsx_row_counter=lambda _snapshot: xlsx_renderer.business_row_count(model),
    )

    markdown = renderer.render(snapshot, ExportFormat.markdown).content.decode("utf-8")
    html = renderer.render(snapshot, ExportFormat.html).content.decode("utf-8")
    csv_bytes = renderer.render(snapshot, ExportFormat.csv).content
    xlsx_bytes = renderer.render(snapshot, ExportFormat.xlsx).content

    for rendered in (markdown, html, csv_bytes.decode("utf-8-sig")):
        assert "33775.89" in rendered
        assert "unknown" in rendered
        assert snapshot.narrative in rendered

    rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
    assert rows[0] == ["section", "section_id", "path", "value"]
    assert ["tables", "region_distribution", "items[0].rows[1][0]", "unknown"] in rows

    workbook = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    assert workbook.sheetnames == [
        "报告摘要",
        "KPI 数据",
        "趋势分析",
        "排名与分布",
        "图表数据",
        "指标口径",
        "口径与追溯",
    ]
    values = [str(cell.value) for sheet in workbook for row in sheet for cell in row]
    assert "33775.89" in values
    assert "unknown" in values
    assert snapshot.narrative in values
