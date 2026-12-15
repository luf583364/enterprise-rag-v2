"""Security and contract tests for enhanced local XLSX normalization."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import openpyxl
import pytest
from openpyxl import Workbook

from app.domain.ingestion.parsers.xlsx_parser import XlsxParser
from app.domain.ingestion.normalization import DeterministicDocumentNormalizer
from app.application.ingestion.ingestion_evidence_builder import IngestionEvidenceBuilder
from app.domain.ingestion.models import IngestionJob
from app.domain.ingestion.xlsx_normalization import (
    XlsxResourceLimitExceeded,
    XlsxResourceLimits,
    XlsxWorkbookInspector,
)

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_attachment_formula_projection_preserves_types_without_changing_kb_values(tmp_path):
    path = tmp_path / "expressions.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.append(["Uncached", "Cached", "Literal", "Number"])
    sheet.append(["=SUM(1,2)", "=1-1", "=1+1", 7])
    sheet["C2"].data_type = "s"
    book.save(path)
    book.close()
    # Supply a real zero cache in OOXML, without evaluating any formula.
    with ZipFile(path) as source:
        members = {name: source.read(name) for name in source.namelist()}
    members["xl/worksheets/sheet1.xml"] = members["xl/worksheets/sheet1.xml"].replace(
        b"<f>1-1</f><v></v>", b"<f>1-1</f><v>0</v>"
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as target:
        for name, value in members.items():
            target.writestr(name, value)
    args = dict(file_id="f", file_name=path.name, content_type=XLSX_TYPE)
    parser = XlsxParser()
    kb_before = parser.parse(str(path), **args)
    attachment = parser.parse(str(path), **args, preserve_formulas=True)
    assert kb_before.tables[0].raw_matrix[1] == ["", "0", "=1+1", "7"]
    assert attachment.tables[0].raw_matrix[1] == [
        "[公式：=SUM(1,2)；缓存缺失，未计算]",
        "[公式：=1-1；缓存值：0]",
        "[文本：=1+1]",
        "7",
    ]
    from app.domain.ingestion.parsers.full_revision import candidate_topic_full_text
    from app.domain.ingestion.parsers.router import ParserRouter

    body = candidate_topic_full_text(path.read_bytes(), **args, local_router=ParserRouter([parser]))
    assert "\t".join(attachment.tables[0].raw_matrix[1]) in body
    assert parser.parse(str(path), **args) == kb_before


def _workbook(path: Path, *, rows: int = 2, hidden_sheet: bool = False) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Visible"
    sheet.append(["company", "model"])
    for index in range(1, rows):
        sheet.append([f"company-{index}", f"model-{index}"])
    sheet["C2"] = "=1+1"
    if hidden_sheet:
        hidden = workbook.create_sheet("Hidden")
        hidden.sheet_state = "hidden"
        hidden.append(["private", "value"])
    workbook.save(path)
    return path


def test_enhanced_parser_profiles_workbook_without_cell_samples(tmp_path: Path):
    path = _workbook(tmp_path / "profile.xlsx", hidden_sheet=True)
    with ZipFile(path, "a", compression=ZIP_DEFLATED) as archive:
        archive.writestr("xl/vbaProject.bin", b"not executable")
        archive.writestr("xl/externalLinks/externalLink1.xml", b"<externalLink/>")

    document = XlsxParser(enhanced_normalization=True).parse(
        str(path),
        file_id="f1",
        file_name="profile.xlsx",
        content_type=XLSX_TYPE,
    )

    diagnostics = document.xlsx_diagnostics
    assert diagnostics is not None
    assert diagnostics.macro_present is True
    assert diagnostics.external_link_count == 1
    assert diagnostics.hidden_sheet_count == 1
    assert diagnostics.formula_cell_count == 1
    assert diagnostics.formula_cached_value_missing_count == 1
    assert diagnostics.worksheet_count == 2
    assert diagnostics.table_count == 0
    assert diagnostics.non_empty_cell_count == 7
    dumped = diagnostics.model_dump_json()
    assert "company-1" not in dumped
    assert "model-1" not in dumped
    assert document.tables[0].context.sheet_name == "Visible"


def test_normalization_ignores_trailing_format_only_columns(tmp_path: Path):
    from openpyxl.styles import Font

    path = tmp_path / "styled.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["材料", "型号"])
    sheet.append(["纤维", "T-1"])
    sheet["GH2"].font = Font(bold=True)
    workbook.save(path)
    workbook.close()
    parsed = XlsxParser().parse(str(path), file_id="f", file_name=path.name, content_type=XLSX_TYPE)
    assert len(parsed.tables[0].raw_matrix[0]) > 100
    table = DeterministicDocumentNormalizer().normalize(parsed).document.tables[0]
    assert table.headers == ["材料", "型号"]
    assert table.rows[0].cells == {"材料": "纤维", "型号": "T-1"}
    assert table.rows[0].unnamed_cells == {}
    assert table.rows[0].source_span == "Sheet:r1"


def test_feature_off_skips_enhanced_profile_but_keeps_resource_validation(
    tmp_path: Path, monkeypatch
):
    path = _workbook(tmp_path / "legacy.xlsx")
    calls = {"validate": 0, "inspect": 0}
    real_validate = XlsxWorkbookInspector.validate

    def _validate(self, candidate):
        calls["validate"] += 1
        return real_validate(self, candidate)

    def _inspect(*_args, **_kwargs):
        calls["inspect"] += 1
        raise AssertionError("enhanced profile must stay disabled")

    monkeypatch.setattr(XlsxWorkbookInspector, "validate", _validate)
    monkeypatch.setattr(XlsxWorkbookInspector, "inspect", _inspect)
    document = XlsxParser(enhanced_normalization=False).parse(
        str(path),
        file_id="f1",
        file_name="legacy.xlsx",
        content_type=XLSX_TYPE,
    )

    assert document.xlsx_diagnostics is None
    assert document.tables
    assert calls == {"validate": 1, "inspect": 0}


def test_feature_off_still_rejects_resource_limit_before_business_parse(tmp_path: Path):
    path = _workbook(tmp_path / "off-limit.xlsx", rows=3)
    parser = XlsxParser(
        enhanced_normalization=False,
        inspector=XlsxWorkbookInspector(XlsxResourceLimits(max_cells_per_sheet=2)),
    )

    with pytest.raises(XlsxResourceLimitExceeded) as captured:
        parser.parse(
            str(path),
            file_id="f1",
            file_name="off-limit.xlsx",
            content_type=XLSX_TYPE,
        )

    assert captured.value.code == "SHEET_CELL_SCAN_COUNT_EXCEEDED"


def test_parser_never_keeps_links_or_vba_and_uses_data_only(tmp_path: Path, monkeypatch):
    path = _workbook(tmp_path / "safe-options.xlsx")
    real_loader = openpyxl.load_workbook
    calls: list[dict[str, object]] = []

    def _spy(*args, **kwargs):
        calls.append(dict(kwargs))
        return real_loader(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", _spy)
    XlsxParser(enhanced_normalization=True).parse(
        str(path),
        file_id="f1",
        file_name="safe-options.xlsx",
        content_type=XLSX_TYPE,
    )

    assert calls
    assert all(call["keep_links"] is False for call in calls)
    assert all(call["keep_vba"] is False for call in calls)
    assert all(call["keep_links"] is False and call["keep_vba"] is False for call in calls)
    assert calls[-1]["data_only"] is True
    assert any(call["data_only"] is False for call in calls)  # formula tokens are counted, not run


def test_normalization_preserves_safe_diagnostics_and_row_provenance(tmp_path: Path):
    path = _workbook(tmp_path / "provenance.xlsx")
    parsed = XlsxParser(enhanced_normalization=True).parse(
        str(path),
        file_id="f1",
        file_name="provenance.xlsx",
        content_type=XLSX_TYPE,
    )

    normalized = DeterministicDocumentNormalizer().normalize(parsed)

    assert normalized.xlsx_diagnostics is not None
    assert normalized.xlsx_diagnostics.formula_cell_count == 1
    assert normalized.warnings == [
        "XLSX_FORMULA_CACHE_MISSING: formulas were not evaluated (count=1)"
    ]
    assert normalized.reason_codes == ["XLSX_FORMULA_CACHE_MISSING"]
    table = normalized.document.tables[0]
    assert table.context.sheet_name == "Visible"
    assert table.rows[0].row_id == "r1"
    assert table.rows[0].source_span == "Visible:r1"

    evidence = IngestionEvidenceBuilder().build(
        normalized,
        IngestionJob(
            job_id="j1",
            kb_id="kb1",
            file_id="f1",
            file_name="provenance.xlsx",
            content_type=XLSX_TYPE,
            content_hash="sha256:safe",
        ),
    )
    assert evidence.warnings[0] == normalized.warnings[0]
    assert any("table-facts skipped" in warning for warning in evidence.warnings)
    metadata = evidence.records[0].metadata
    assert metadata["xlsx_formula_cell_count"] == 1
    assert metadata["xlsx_formula_cache_missing_count"] == 1
    assert metadata["xlsx_worksheet_count"] == 1
    assert metadata["xlsx_policy_reason_codes"] == ["XLSX_FORMULA_CACHE_MISSING"]
    assert "sheets" not in metadata


@pytest.mark.parametrize(
    ("override", "expected_code"),
    [
        ({"max_zip_members": 1}, "ZIP_MEMBER_COUNT_EXCEEDED"),
        ({"max_total_uncompressed_bytes": 10}, "ZIP_UNCOMPRESSED_BYTES_EXCEEDED"),
        ({"max_compression_ratio": 1.0}, "ZIP_COMPRESSION_RATIO_EXCEEDED"),
        ({"max_worksheets": 1}, "WORKSHEET_COUNT_EXCEEDED"),
        ({"max_rows_per_sheet": 1}, "SHEET_ROW_COUNT_EXCEEDED"),
        ({"max_columns_per_sheet": 1}, "SHEET_COLUMN_COUNT_EXCEEDED"),
        ({"max_cells_per_sheet": 2}, "SHEET_CELL_SCAN_COUNT_EXCEEDED"),
        ({"max_non_empty_cells": 2}, "NON_EMPTY_CELL_COUNT_EXCEEDED"),
    ],
)
def test_resource_limits_fail_closed_with_typed_safe_reason(
    tmp_path: Path,
    override: dict[str, int | float],
    expected_code: str,
):
    path = _workbook(tmp_path / f"{expected_code}.xlsx", rows=3, hidden_sheet=True)
    limits = XlsxResourceLimits(**override)

    with pytest.raises(XlsxResourceLimitExceeded) as captured:
        XlsxWorkbookInspector(limits).inspect(str(path))

    assert captured.value.code == expected_code
    assert captured.value.actual > captured.value.limit
    assert "company-" not in str(captured.value)


def test_cell_scan_limit_fails_before_iterating_sheet_cells(tmp_path: Path, monkeypatch):
    path = _workbook(tmp_path / "scan-limit.xlsx", rows=3)
    original_iter_rows = openpyxl.worksheet._read_only.ReadOnlyWorksheet.iter_rows

    def _must_not_iterate(self, *args, **kwargs):
        raise AssertionError("cell iteration must not start after dimension gate fails")

    monkeypatch.setattr(
        openpyxl.worksheet._read_only.ReadOnlyWorksheet,
        "iter_rows",
        _must_not_iterate,
    )
    try:
        with pytest.raises(XlsxResourceLimitExceeded) as captured:
            XlsxWorkbookInspector(XlsxResourceLimits(max_cells_per_sheet=2)).inspect(str(path))
    finally:
        monkeypatch.setattr(
            openpyxl.worksheet._read_only.ReadOnlyWorksheet,
            "iter_rows",
            original_iter_rows,
        )

    assert captured.value.code == "SHEET_CELL_SCAN_COUNT_EXCEEDED"


def test_table_count_is_real_ooxml_table_count_not_non_empty_sheet_count(tmp_path: Path):
    path = tmp_path / "tables.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["company", "model"])
    sheet.append(["ACME", "M-1"])
    from openpyxl.worksheet.table import Table

    sheet.add_table(Table(displayName="Products", ref="A1:B2"))
    workbook.create_sheet("Plain").append(["not", "a table"])
    workbook.save(path)

    diagnostics = XlsxWorkbookInspector().inspect(str(path))

    assert diagnostics.worksheet_count == 2
    assert diagnostics.table_count == 1
