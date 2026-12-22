"""Write and verify bounded XLSX exports with source coordinates."""

from __future__ import annotations

import io
from datetime import date, datetime, time
from math import isfinite
from typing import Mapping

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.infrastructure.office_table_operations import Table
from app.infrastructure.storage.office_artifacts import inspect_office_bytes


# Bounded local candidates, within the existing Office artifact/worker budgets.
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 128
MAX_OUTPUT_CELLS = 100_000


def _headers(values) -> tuple[str, ...]:
    columns = tuple(values)
    if any(not isinstance(v, str) or not v.strip() for v in columns) or len(set(columns)) != len(
        columns
    ):
        raise ValueError("table_headers_ambiguous")
    return columns


def write_table_candidate(
    tables: Mapping[str, Table], *, number_formats: Mapping[tuple[str, int, str], str] | None = None
) -> bytes:
    """New values-only XLSX + baseline/original row locations, not full cell lineage.

    This is mode A, not a replacement for a baseline workbook copy. Its bytes
    remain unverified until the task's Evidence/Analysis checks have succeeded.
    """
    if (
        not tables
        or len(tables) > 31
        or "来源明细" in tables
        or len({name.casefold() for name in tables}) != len(tables)
        or sum(len(t.rows) for t in tables.values()) + 1 > MAX_ROWS
    ):
        raise ValueError("table_output_budget_or_names_invalid")
    cells, text_bytes = 0, 0
    for name, table in tables.items():
        cells += (len(table.rows) + 1) * len(table.columns) + len(table.rows) * 5
        if cells > MAX_OUTPUT_CELLS:
            raise ValueError("table_output_cell_budget_exceeded")
        text_bytes += sum(len(c.encode("utf-8")) for c in table.columns)
        for row in table.rows:
            for value in (*row.values.values(), row.source_ref, row.sheet, name):
                if isinstance(value, str):
                    text_bytes += len(value.encode("utf-8"))
            if text_bytes > MAX_BYTES:
                raise ValueError("table_output_text_budget_exceeded")
    book = Workbook()
    book.iso_dates = True
    book.remove(book.active)
    lineage = []
    try:
        for name, table in tables.items():
            if not name or len(name) > 31 or not 1 <= len(table.columns) <= MAX_COLUMNS:
                raise ValueError("table_output_sheet_invalid")
            _headers(table.columns)
            ws = book.create_sheet(name)
            _write_row(ws, 1, table.columns)
            for row_number, row in enumerate(table.rows, 2):
                if set(row.values) - set(table.columns):
                    raise ValueError("table_output_extra_fields")
                _write_row(ws, row_number, [row.values.get(c) for c in table.columns])
                for column, field in enumerate(table.columns, 1):
                    fmt = (number_formats or {}).get((name, row_number, field))
                    if fmt is not None:
                        ws.cell(row_number, column).number_format = fmt
                lineage.append((name, row_number, row.source_ref, row.sheet, row.row_number))
        provenance = book.create_sheet("来源明细")
        _write_row(
            provenance, 1, ("结果工作表", "结果行", "基准或原记录引用", "原记录工作表", "原记录行")
        )
        for index, values in enumerate(lineage, 2):
            _write_row(provenance, index, values)
        for ws in book.worksheets:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="2F6D55")
            for c in range(1, ws.max_column + 1):
                ws.column_dimensions[get_column_letter(c)].width = 24
            ws.page_setup.orientation = "landscape"
            ws.page_setup.paperSize = ws.PAPERSIZE_A4
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 0
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.print_title_rows = "1:1"
        output = io.BytesIO()
        book.save(output)
        data = output.getvalue()
        if len(data) > MAX_BYTES:
            raise ValueError("table_output_budget_exceeded")
        inspect_office_bytes(data, "xlsx")
        reopened = load_workbook(io.BytesIO(data), data_only=False)
        try:
            for name, table in tables.items():
                for index, row in enumerate(table.rows, 2):
                    for col, field in enumerate(table.columns, 1):
                        expected = row.values.get(field)
                        actual = reopened[name].cell(index, col).value
                        if expected == "" and actual is None:
                            continue  # XLSX has one blank-cell representation for empty strings.
                        if expected != actual or type(expected) is not type(actual):
                            raise ValueError("table_output_roundtrip_changed_value")
                        fmt = (number_formats or {}).get((name, index, field))
                        if fmt is not None and reopened[name].cell(index, col).number_format != fmt:
                            raise ValueError("table_output_roundtrip_changed_format")
        finally:
            reopened.close()
        return data
    finally:
        book.close()


def _write_row(sheet, row_number: int, values) -> None:
    for index, value in enumerate(values, 1):
        if (
            value is not None
            and type(value) not in (str, bool, int, float, date, datetime, time)
            or type(value) is float
            and not isfinite(value)
            or isinstance(value, str)
            and len(value) > 32767
        ):
            raise ValueError("table_output_value_unsupported")
        cell = sheet.cell(row_number, index, value)
        if isinstance(value, str):
            # User/CSV strings beginning '=' must stay text, never become formulas.
            cell.data_type = "s"
