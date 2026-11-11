"""R4 formal HTML/XLSX/PDF smoke over one frozen 2019-vs-2020 snapshot."""

# ruff: noqa: E402 -- direct execution adds apps/api before app imports.

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz
from openpyxl import load_workbook

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.snapshot import ReportSnapshot, snapshot_content_hash
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")


def main() -> int:
    snapshot = _comparison_snapshot()
    model = ReportRenderService().build(snapshot)
    html = HtmlReportRenderer().render_export(model, max_detail_rows=100)
    xlsx = XlsxReportRenderer().render(model)
    pdf = PdfReportRenderer(timeout_seconds=45).render(
        html,
        expected_text=[model.report.title, "2299145758.00", "1937512624.00"],
    )

    with fitz.open(stream=pdf, filetype="pdf") as document:
        pdf_text = "".join(page.get_text() for page in document)
        page_count = document.page_count
    workbook = load_workbook(io.BytesIO(xlsx), data_only=True, read_only=True)
    workbook_values = {
        str(cell)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows(values_only=True)
        for cell in row
        if cell is not None
    }
    workbook.close()
    for expected in ("2299145758.00", "1937512624.00", "361633134.00"):
        if expected not in html.decode("utf-8") or expected not in pdf_text:
            raise AssertionError(f"frozen value missing from formal outputs: {expected}")
        if not any(expected.rstrip("0").rstrip(".") in value for value in workbook_values):
            raise AssertionError(f"frozen value missing from XLSX: {expected}")
    if not xlsx.startswith(b"PK") or page_count < 1:
        raise AssertionError("formal XLSX or PDF structure is invalid")
    html_text = html.decode("utf-8")
    for expected in (
        model.report.title,
        model.executive_summary.narrative,
        str(model.report.data_as_of),
        model.report.snapshot_content_hash,
        model.render_input_hash,
        "年度销售额对比",
    ):
        if expected not in html_text:
            raise AssertionError(f"formal HTML missing frozen field: {expected}")
    if "data:image/svg+xml;base64," not in html_text:
        raise AssertionError("formal HTML missing the deterministic static chart")

    with tempfile.TemporaryDirectory(prefix="report-r4-smoke-") as raw_dir:
        output = Path(raw_dir)
        (output / "comparison.html").write_bytes(html)
        (output / "comparison.xlsx").write_bytes(xlsx)
        (output / "comparison.pdf").write_bytes(pdf)
        result = {
            "status": "PASS",
            "sample": "2019_vs_2020_sales_comparison",
            "snapshot_hash": snapshot.content_hash,
            "render_input_hash": model.render_input_hash,
            "html_bytes": len(html),
            "xlsx_bytes": len(xlsx),
            "pdf_bytes": len(pdf),
            "pdf_pages": page_count,
            "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
            "kpi_chart_table_narrative_consistency": "PASS",
            "external_network": "blocked_by_browser_context_and_html_policy",
        }
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


def _comparison_snapshot() -> ReportSnapshot:
    metrics = [
        {
            "section_id": "summary",
            "items": [
                {
                    "metric_id": "sales_amount_2019",
                    "label": "2019 销售额",
                    "value": "2299145758.00",
                },
                {
                    "metric_id": "sales_amount_2020",
                    "label": "2020 销售额",
                    "value": "1937512624.00",
                    "comparison_value": "2299145758.00",
                    "comparison_rate": "-15.73",
                },
                {
                    "metric_id": "sales_amount_change",
                    "label": "销售额变化",
                    "value": "-361633134.00",
                },
            ],
        }
    ]
    charts = [
        {
            "section_id": "trend",
            "items": [
                {
                    "title": "2019 与 2020 销售额对比",
                    "metric_id": "sales_amount_total",
                    "labels": ["2019", "2020"],
                    "values": ["2299145758.00", "1937512624.00"],
                }
            ],
        }
    ]
    tables = [
        {
            "section_id": "trend",
            "items": [
                {
                    "title": "年度销售额对比",
                    "columns": ["year", "sales_amount_total"],
                    "rows": [
                        ["2019", "2299145758.00"],
                        ["2020", "1937512624.00"],
                    ],
                }
            ],
        },
        {
            "section_id": "details",
            "items": [
                {
                    "title": "冻结年度明细",
                    "columns": ["year", "sales_amount_total", "change_amount"],
                    "rows": [
                        ["2019", "2299145758.00", None],
                        ["2020", "1937512624.00", "-361633134.00"],
                    ],
                }
            ],
        },
    ]
    narrative = (
        "数据范围：2019-01-01 至 2020-12-31。"
        "2019 销售额 2299145758.00，2020 销售额 1937512624.00，"
        "确定性变化额 -361633134.00；本报告不解释原因。"
    )
    return ReportSnapshot(
        report_id="report-r4-2019-2020",
        report_type="sales_summary",
        period_type="year",
        period_start=date(2019, 1, 1),
        period_end=date(2020, 12, 31),
        data_as_of=datetime(2026, 7, 17, 9, 0, tzinfo=SHANGHAI),
        template_id="sales_summary",
        template_version="1.0",
        metrics_snapshot=metrics,
        charts_snapshot=charts,
        tables_snapshot=tables,
        narrative=narrative,
        source_query_ids=["r4-smoke-2019-2020"],
        release_id="r4-smoke",
        created_at=datetime(2026, 7, 17, 9, 0, tzinfo=SHANGHAI),
        created_by="r4-smoke",
        created_by_role="admin",
        content_hash=snapshot_content_hash(metrics, charts, tables, narrative),
    )


if __name__ == "__main__":
    raise SystemExit(main())
