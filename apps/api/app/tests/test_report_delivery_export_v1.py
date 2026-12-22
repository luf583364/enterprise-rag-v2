from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.report_delivery_export_v1 import ReportDeliveryExportServiceV1
from app.application.delivery.report_delivery_snapshot_v1 import ReportDeliverySnapshotProjectorV1
from app.application.reporting.report_render_service import ReportRenderService
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.tests.test_delivery_planner_v1 import _delivery_case


class CountingProjector:
    def __init__(self) -> None:
        self.calls = 0
        self._projector = ReportDeliverySnapshotProjectorV1()

    def project(self, view_model, **kwargs):
        self.calls += 1
        return self._projector.project(view_model, **kwargs)


class CountingRenderService(ReportRenderService):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def build(self, snapshot):
        self.calls += 1
        return super().build(snapshot)


class FakePdfRenderer:
    def __init__(self) -> None:
        self.html = b""
        self.expected_text: list[str] = []

    def render(self, html, *, expected_text=None) -> bytes:
        self.html = html if isinstance(html, bytes) else html.encode("utf-8")
        self.expected_text = list(expected_text or [])
        return b"%PDF-1.7\nD6 frozen snapshot\n%%EOF"


def _answer_view() -> AnswerViewModelV1:
    _, snapshot, output, catalog, _, result = _delivery_case("analytics", surface="report")
    return DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )


def _answer_view_with_twelve_rows() -> AnswerViewModelV1:
    _, snapshot, output, catalog, _, result = _delivery_case("db", surface="report")
    view = DeterministicAnswerViewProjectorV1().project(
        result,
        output,
        snapshot,
        catalog,
    )
    table = next(block for block in view.blocks if block.kind == "data_table")
    source_row = table.rows[0]
    rows = []
    for index in range(12):
        first_cell = source_row.cells[0].model_copy(
            update={
                "value": f"ORDER-{index + 1:02d}",
                "formatted_value": f"ORDER-{index + 1:02d}",
            }
        )
        rows.append(
            source_row.model_copy(
                update={
                    "row_id": f"row-{index + 1:02d}",
                    "cells": (first_cell, *source_row.cells[1:]),
                }
            )
        )
    complete_table = table.model_copy(
        update={
            "rows": tuple(rows),
            "row_count": len(rows),
            "preview_row_count": len(rows),
        }
    )
    values = view.model_dump(exclude={"schema_version", "content_hash"})
    values["blocks"] = tuple(
        complete_table if block.block_id == table.block_id else block for block in view.blocks
    )
    return AnswerViewModelV1.create(**values)


def test_four_formats_share_one_projection_one_render_model_and_provenance() -> None:
    projector = CountingProjector()
    render_service = CountingRenderService()
    pdf = FakePdfRenderer()
    service = ReportDeliveryExportServiceV1(
        projector=projector,
        render_service=render_service,
        pdf_renderer=pdf,
    )

    result = service.render_all(
        _answer_view(),
        created_by="owner-1",
        created_by_role="analyst",
        release_id="release-d6",
    )

    assert projector.calls == 1
    assert render_service.calls == 1
    assert tuple(item.format for item in result.artifacts) == (
        "html",
        "pdf",
        "xlsx",
        "csv",
    )
    assert {item.snapshot_content_hash for item in result.artifacts} == {
        result.snapshot.content_hash
    }
    assert {item.render_input_hash for item in result.artifacts} == {
        result.render_model.render_input_hash
    }
    assert result.snapshot.content_hash in pdf.html.decode("utf-8")
    assert pdf.expected_text == [
        result.render_model.report.title,
        result.snapshot.content_hash,
    ]


def test_report_separates_metric_units_without_editing_the_frozen_view_or_snapshot() -> None:
    view = _answer_view()
    grid = next(block for block in view.blocks if block.kind == "metric_grid")
    snapshot = ReportDeliverySnapshotProjectorV1().project(
        view,
        created_by="owner-1",
        created_by_role="analyst",
    )
    original = snapshot.model_dump()
    rendered = ReportRenderService().build(snapshot)
    assert [(item.display_value, item.unit) for item in rendered.kpis] == [
        ("100", "CNY"),
        ("120", "CNY"),
    ]
    assert [item.formatted_value for item in grid.items] == ["100 CNY", "120 CNY"]
    assert snapshot.model_dump() == original
    assert rendered.report.snapshot_content_hash == snapshot.content_hash


def test_governed_narrative_survives_the_real_delivery_report_export_chain() -> None:
    result = ReportDeliveryExportServiceV1(
        projector=ReportDeliverySnapshotProjectorV1(governed_narratives_enabled=True),
        pdf_renderer=FakePdfRenderer(),
    ).render_all(
        _answer_view(),
        created_by="owner-1",
        created_by_role="analyst",
    )
    html = next(item.content for item in result.artifacts if item.format == "html").decode("utf-8")
    csv_content = next(item.content for item in result.artifacts if item.format == "csv").decode(
        "utf-8-sig"
    )
    xlsx_content = next(item.content for item in result.artifacts if item.format == "xlsx")

    assert result.snapshot.narratives_snapshot
    narrative = result.snapshot.narratives_snapshot[0]
    assert narrative.body in html
    assert narrative.citation_ids[0] in html
    assert narrative.body in csv_content
    assert narrative.citation_ids[0] in csv_content
    workbook = load_workbook(io.BytesIO(xlsx_content), data_only=False)
    overview_text = "\n".join(
        str(cell.value or "")
        for worksheet in workbook.worksheets
        for row in worksheet.iter_rows()
        for cell in row
    )
    assert narrative.body in overview_text
    assert narrative.citation_ids[0] in overview_text
    assert {item.snapshot_content_hash for item in result.artifacts} == {
        result.snapshot.content_hash
    }
    assert {item.render_input_hash for item in result.artifacts} == {
        result.render_model.render_input_hash
    }


def test_business_csv_is_bom_encoded_chinese_and_keeps_units_and_hash() -> None:
    result = ReportDeliveryExportServiceV1(
        projector=ReportDeliverySnapshotProjectorV1(),
        pdf_renderer=FakePdfRenderer(),
    ).render_all(
        _answer_view(),
        created_by="owner-1",
        created_by_role="analyst",
    )
    csv_artifact = next(item for item in result.artifacts if item.format == "csv")

    assert csv_artifact.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(csv_artifact.content.decode("utf-8-sig"))))
    assert rows[0] == ["内容类型", "区块标题", "行号", "字段", "值", "单位", "快照哈希"]
    assert any(row[5] == "CNY" for row in rows[1:])
    assert {row[6] for row in rows[1:]} == {result.snapshot.content_hash}


def test_xlsx_has_frozen_headers_and_same_snapshot_and_render_hashes() -> None:
    result = ReportDeliveryExportServiceV1(
        projector=ReportDeliverySnapshotProjectorV1(),
        pdf_renderer=FakePdfRenderer(),
    ).render_all(
        _answer_view(),
        created_by="owner-1",
        created_by_role="analyst",
    )
    xlsx = next(item for item in result.artifacts if item.format == "xlsx")
    workbook = load_workbook(io.BytesIO(xlsx.content), data_only=False)

    assert workbook["KPI 数据"].freeze_panes == "A2"
    assert workbook["排名与分布"].freeze_panes == "A2"
    lineage_values = {
        workbook["口径与追溯"].cell(row, 1).value: workbook["口径与追溯"].cell(row, 2).value
        for row in range(2, workbook["口径与追溯"].max_row + 1)
    }
    assert lineage_values["Snapshot Hash"] == result.snapshot.content_hash
    assert lineage_values["Render Input Hash"] == result.render_model.render_input_hash


def test_formal_html_and_pdf_input_do_not_truncate_tables_after_ten_rows() -> None:
    pdf = FakePdfRenderer()
    result = ReportDeliveryExportServiceV1(
        projector=ReportDeliverySnapshotProjectorV1(),
        pdf_renderer=pdf,
    ).render_all(
        _answer_view_with_twelve_rows(),
        created_by="owner-1",
        created_by_role="analyst",
    )
    html = next(item.content for item in result.artifacts if item.format == "html").decode("utf-8")

    assert "ORDER-01" in html
    assert "ORDER-12" in html
    assert "仅展示前 10 行" not in html
    assert "ORDER-12" in pdf.html.decode("utf-8")
    assert "thead { display: table-header-group; }" in html
