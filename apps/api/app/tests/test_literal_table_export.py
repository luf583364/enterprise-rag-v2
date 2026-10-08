"""Synthetic formatter checks; no runtime registration or source/coverage proof."""

import csv
import io

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
import pytest

from app.infrastructure.reporting.literal_table_export import (
    LiteralTableExportError,
    render_literal_table_exports,
)


def test_literal_export_creates_no_temporary_worksheet_file(monkeypatch):
    def forbidden_temporary_file(*_args, **_kwargs):
        raise AssertionError("literal table content must stay in memory")

    monkeypatch.setattr(
        "openpyxl.worksheet._writer.create_temporary_file", forbidden_temporary_file
    )
    exported = render_literal_table_exports(("字段",), (("合成内容",),))
    assert exported.csv and exported.xlsx


@pytest.mark.parametrize("stage", ("build", "save"))
def test_workbook_is_closed_on_unexpected_build_or_save_failure(monkeypatch, stage):
    closed = []
    original_close = Workbook.close

    def close(workbook):
        closed.append(workbook)
        original_close(workbook)

    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic formatter failure")

    monkeypatch.setattr(Workbook, "close", close)
    if stage == "build":
        monkeypatch.setattr(Worksheet, "cell", fail)
    else:
        monkeypatch.setattr(
            "app.infrastructure.reporting.literal_table_export._MemoryExcelWriter.write_worksheet",
            fail,
        )
    with pytest.raises(RuntimeError, match="synthetic formatter failure"):
        render_literal_table_exports(("字段",), (("合成内容",),))
    assert len(closed) == 1


def test_literal_exports_preserve_all_ordered_rows_without_business_inference():
    columns = ("价格", "日期", "编号", "备注")
    rows = (
        ("001.20", "2026-01-02", "000123", '逗号,"引号"\n新行😀'),
        ("001.20", "2026-01-02", "000123", '逗号,"引号"\n新行😀'),
        ("", " ", "001", ""),
    )
    exported = render_literal_table_exports(columns, rows)
    assert tuple(map(tuple, csv.reader(io.StringIO(exported.csv.decode("utf-8-sig"))))) == (
        columns,
        *rows,
    )
    workbook = load_workbook(io.BytesIO(exported.xlsx), data_only=False)
    assert workbook.sheetnames == ["表格"]
    sheet = workbook.active
    assert tuple(
        tuple(cell.value if cell.value is not None else "" for cell in row)
        for row in sheet.iter_rows()
    ) == (columns, *rows)
    assert all(
        cell.data_type in {"s", "inlineStr"} and cell.number_format == "@"
        for row in sheet.iter_rows()
        for cell in row
    )
    assert not workbook._external_links
    workbook.close()


def test_formula_strings_are_display_escaped_only_in_csv_and_literal_in_xlsx():
    formulas = ("=SUM(A1:A2)", "+1", "-1", "@SUM(A1:A2)", "\t=1", "\r+1", "\n-1", "  @A1")
    exported = render_literal_table_exports(("=header",), tuple((text,) for text in formulas))
    csv_rows = list(csv.reader(io.StringIO(exported.csv.decode("utf-8-sig"), newline="")))
    assert csv_rows == [["'=header"], *[["'" + text] for text in formulas]]
    workbook = load_workbook(io.BytesIO(exported.xlsx), data_only=False)
    cells = [row[0] for row in workbook.active.iter_rows()]
    assert [cell.value for cell in cells] == ["=header", *formulas]
    assert all(cell.data_type == "s" and cell.number_format == "@" for cell in cells)
    workbook.close()


@pytest.mark.parametrize(
    ("columns", "rows", "limits", "reason"),
    (
        (("a",), (("x",), ("y",)), {"max_rows": 1}, "ROW_LIMIT"),
        (("a", "b"), (), {"max_columns": 1}, "COLUMN_LIMIT"),
        (("a", "b"), (("x", "y"),), {"max_cells": 3}, "CELL_LIMIT"),
        (("a",), (("😀😀",),), {"max_cell_chars": 3}, "CELL_TEXT_LIMIT"),
        (("a",), (("x" * 32_768,),), {}, "CELL_TEXT_LIMIT"),
        (("a",), (("汉字",),), {"max_bytes": 5}, "INPUT_BYTE_LIMIT"),
        (("a",), (("x",),), {"max_bytes": 100}, "FILE_BYTE_LIMIT"),
        (("a",), (("\x00",),), {}, "INVALID_CHARACTER"),
        (("a",), (("\ufffe",),), {}, "INVALID_CHARACTER"),
        (("a",), (("\ud800",),), {}, "INVALID_CHARACTER"),
        (("a",), ((1,),), {}, "NON_STRING_CELL"),
        (("a", "b"), (("x",),), {}, "INVALID_SHAPE"),
    ),
)
def test_capacity_and_unrepresentable_input_refuse_both_formats(columns, rows, limits, reason):
    with pytest.raises(LiteralTableExportError, match="TABLE_EXPORT_" + reason):
        render_literal_table_exports(columns, rows, **limits)
