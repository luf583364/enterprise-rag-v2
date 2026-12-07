from __future__ import annotations

import csv
import io
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.api.auth import get_authorization_context_or_api_key, require_authenticated_or_api_key
from app.api.reports import require_report_export, require_report_read
from app.application.bootstrap.container import get_container
from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.export_renderer import ExportFormat, ExportRenderer
from app.domain.reporting.snapshot import (
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)
from app.infrastructure.reporting.xlsx_renderer import (
    XlsxRenderLimitExceeded,
    XlsxReportRenderer,
    safe_sheet_name,
)
from app.main import create_app
from app.tests._report_export_fixtures import (
    export_context,
    report_authorization,
    report_principal,
    sample_snapshot,
)


def test_business_xlsx_uses_named_sections_without_json_paths_or_formulas():
    snapshot = sample_snapshot()
    model = ReportRenderService().build(snapshot)
    before = model.model_dump(mode="json")

    content = XlsxReportRenderer().render(model)

    assert model.model_dump(mode="json") == before
    workbook = load_workbook(io.BytesIO(content), data_only=False)
    assert workbook.sheetnames == [
        "报告摘要",
        "KPI 数据",
        "趋势分析",
        "排名与分布",
        "图表数据",
        "指标口径",
        "口径与追溯",
    ]
    values = _workbook_values(workbook)
    assert "33775.89" in values
    assert "unknown" in values
    assert snapshot.narrative in values
    assert not any("items[" in value or ".rows[" in value for value in values)
    assert not any(
        cell.data_type == "f"
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
    )
    assert workbook._external_links == []
    assert len(workbook["报告摘要"]._images) == 1


def test_frozen_detail_sheet_is_conditional_and_preserves_order_ids_as_text():
    without_detail = ReportRenderService().build(sample_snapshot())
    plain_book = load_workbook(
        io.BytesIO(XlsxReportRenderer().render(without_detail)), data_only=False
    )
    assert "订单明细" not in plain_book.sheetnames

    snapshot = _snapshot_with_details(
        sample_snapshot(),
        columns=["order_no", "customer", "note"],
        rows=[
            ["000012340001", "=2+2", "+SUM(A1:A2)"],
            ["SM2024010001", "-danger", "@cmd"],
        ],
    )
    model = ReportRenderService().build(snapshot)

    workbook = load_workbook(io.BytesIO(XlsxReportRenderer().render(model)), data_only=False)

    detail = workbook["订单明细"]
    assert detail.freeze_panes == "A2"
    assert detail.auto_filter.ref == "A1:C3"
    assert detail["A2"].value == "000012340001"
    assert detail["A2"].number_format == "@"
    assert detail["A3"].value == "SM2024010001"
    assert detail["B2"].value == "'=2+2"
    assert detail["C2"].value == "'+SUM(A1:A2)"
    assert detail["B3"].value == "'-danger"
    assert detail["C3"].value == "'@cmd"


def test_xlsx_rejects_incomplete_or_oversized_frozen_detail_without_truncating():
    snapshot = _snapshot_with_details(
        sample_snapshot(),
        columns=["order_no", "amount"],
        rows=[["A-1", "1.00"], ["A-2", "2.00"]],
    )
    model = ReportRenderService().build(snapshot)

    with pytest.raises(XlsxRenderLimitExceeded, match="行数超过上限"):
        XlsxReportRenderer(max_rows=1).render(model)

    incomplete = model.model_copy(
        update={"detail": model.detail.model_copy(update={"frozen_row_count": 3})}
    )
    with pytest.raises(XlsxRenderLimitExceeded, match="冻结明细不完整"):
        XlsxReportRenderer().render(incomplete)


def test_xlsx_sheet_name_is_sanitized_bounded_and_unique():
    used: set[str] = set()
    first = safe_sheet_name("排名[华东]:销售/金额*?\\", used)
    second = safe_sheet_name("排名[华东]:销售/金额*?\\", used)

    assert first == "排名_华东__销售_金额___"
    assert second.endswith("-2")
    assert len(first) <= 31
    assert len(second) <= 31
    assert not set("[]:*?/\\").intersection(first)


def test_csv_remains_audit_snapshot_with_explicit_filename_and_path_projection():
    snapshot = sample_snapshot()

    rendered = ExportRenderer().render(snapshot, ExportFormat.csv)

    assert rendered.filename.endswith("_审计快照.csv")
    rows = list(csv.reader(io.StringIO(rendered.content.decode("utf-8-sig"))))
    assert rows[0] == ["section", "section_id", "path", "value"]
    assert ["tables", "region_distribution", "items[0].rows[1][0]", "unknown"] in rows


def test_xlsx_export_api_persists_and_downloads_formal_business_workbook(tmp_path):
    container, snapshot, _sessions, _outbox = export_context(tmp_path)
    app = create_app()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[require_authenticated_or_api_key] = report_principal
    app.dependency_overrides[get_authorization_context_or_api_key] = report_authorization
    app.dependency_overrides[require_report_read] = report_authorization
    app.dependency_overrides[require_report_export] = report_authorization

    with TestClient(app) as client:
        response = client.post(
            f"/api/reports/{snapshot.report_id}/export",
            json={"format": "xlsx"},
        )
        assert response.status_code == 200
        artifact = response.json()
        download = client.get(
            f"/api/reports/{snapshot.report_id}/export/{artifact['artifact_id']}/download"
        )

    assert download.status_code == 200
    workbook = load_workbook(io.BytesIO(download.content), data_only=False)
    assert workbook.sheetnames[0] == "报告摘要"
    assert "图表数据" in workbook.sheetnames
    assert all(cell.data_type != "f" for sheet in workbook for row in sheet for cell in row)


def _snapshot_with_details(
    snapshot: ReportSnapshot,
    *,
    columns: list[str],
    rows: list[list[str]],
) -> ReportSnapshot:
    tables = deepcopy(snapshot.tables_snapshot)
    tables.append(
        {
            "section_id": "details",
            "items": [{"title": "订单明细", "columns": columns, "rows": rows}],
        }
    )
    content_hash = snapshot_content_hash(
        snapshot.metrics_snapshot,
        snapshot.charts_snapshot,
        tables,
        snapshot.narrative,
        report_governance_snapshot(snapshot),
    )
    return snapshot.model_copy(update={"tables_snapshot": tables, "content_hash": content_hash})


def _workbook_values(workbook) -> list[str]:
    return [
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]
