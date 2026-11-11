"""Bounded table candidates from authorized bytes; no upload, model or download entry point.

The caller owns authorization and version binding. These helpers neither grant
access nor certify business correctness. Copy/edit preservation is not implemented.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256
from math import isfinite
from typing import Mapping

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.infrastructure.office_table_operations import SourceRow, Table
from app.infrastructure.storage.office_artifacts import inspect_office_bytes


# Bounded local candidates, within the existing Office artifact/worker budgets.
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 128
MAX_OUTPUT_CELLS = 100_000


@dataclass(frozen=True)
class TableArea:
    header_row: int
    first_row: int
    last_row: int
    first_column: int
    last_column: int

    def __post_init__(self):
        values = (
            self.header_row,
            self.first_row,
            self.last_row,
            self.first_column,
            self.last_column,
        )
        if (
            any(type(v) is not int for v in values)
            or not 1 <= self.header_row < self.first_row <= self.last_row <= MAX_ROWS
            or not 1 <= self.first_column <= self.last_column <= MAX_COLUMNS
        ):
            raise ValueError("table_area_invalid")


@dataclass(frozen=True)
class SelectedTable:
    table: Table
    input_sha256: str
    # One format per data row/column, preserving display-only leading zero formats.
    number_formats: tuple[tuple[str, ...], ...]
    formula_cells: frozenset[tuple[int, str]] = frozenset()


def _input(data: bytes, source_ref: str) -> None:
    if not data or len(data) > MAX_BYTES or not source_ref:
        raise ValueError("table_input_budget_or_identity_invalid")


def _headers(values) -> tuple[str, ...]:
    columns = tuple(values)
    if any(not isinstance(v, str) or not v.strip() for v in columns) or len(set(columns)) != len(
        columns
    ):
        raise ValueError("table_headers_ambiguous")
    return columns


def read_xlsx_table(
    data: bytes,
    *,
    source_ref: str,
    sheet: str,
    area: TableArea,
    include_hidden: bool = False,
    structure_only: bool = False,
    preserve_formulas: bool = False,
) -> SelectedTable:
    _input(data, source_ref)
    # Reuse the shared ZIP/XML/active-content/formula and workbook shape gate.
    inspect_office_bytes(data, "xlsx")
    book = load_workbook(io.BytesIO(data), data_only=False, keep_links=False)
    try:
        if sheet not in book.sheetnames:
            raise ValueError("table_sheet_missing")
        ws = book[sheet]
        if area.last_row > ws.max_row or area.last_column > ws.max_column:
            raise ValueError("table_area_outside_sheet")
        if not include_hidden and (
            ws.sheet_state != "visible"
            or any(
                ws.row_dimensions[r].hidden
                for r in (area.header_row, *range(area.first_row, area.last_row + 1))
            )
            or any(
                d.hidden and (d.min or 1) <= area.last_column and (d.max or 1) >= area.first_column
                for d in ws.column_dimensions.values()
            )
        ):
            raise ValueError("table_hidden_selection_requires_confirmation")
        for merged in ws.merged_cells.ranges:
            if (
                merged.min_row <= area.last_row
                and merged.max_row >= area.header_row
                and merged.min_col <= area.last_column
                and merged.max_col >= area.first_column
            ):
                raise ValueError("table_merged_selection_unsupported")
        for table in ws.tables.values():
            from openpyxl.utils.cell import range_boundaries

            left, top, right, bottom = range_boundaries(table.ref)
            if (
                table.totalsRowCount
                and area.first_row <= bottom <= area.last_row
                and left <= area.last_column
                and right >= area.first_column
            ):
                raise ValueError("table_totals_selection_requires_exclusion")
        header = [
            ws.cell(area.header_row, c) for c in range(area.first_column, area.last_column + 1)
        ]
        if any(c.data_type in {"f", "e"} for c in header):
            raise ValueError("table_header_formula_or_error")
        columns = _headers(c.value for c in header)
        rows, formats, formulas = [], [], set()
        if structure_only:
            return SelectedTable(Table(columns, ()), sha256(data).hexdigest(), ())
        for cells in ws.iter_rows(
            min_row=area.first_row,
            max_row=area.last_row,
            min_col=area.first_column,
            max_col=area.last_column,
        ):
            if any(
                c.data_type == "e" or (c.data_type == "f" and not preserve_formulas) for c in cells
            ):
                # Never substitute a possibly stale formula cache for verified values.
                raise ValueError("table_formula_or_error_requires_verification")
            formulas.update(
                (c.row, name) for name, c in zip(columns, cells, strict=True) if c.data_type == "f"
            )
            rows.append(
                SourceRow(
                    dict(zip(columns, (c.value for c in cells))), source_ref, sheet, cells[0].row
                )
            )
            formats.append(tuple(c.number_format for c in cells))
        return SelectedTable(
            Table(columns, tuple(rows)),
            sha256(data).hexdigest(),
            tuple(formats),
            frozenset(formulas),
        )
    finally:
        book.close()


def read_csv_table(
    data: bytes,
    *,
    source_ref: str,
    area: TableArea,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
) -> SelectedTable:
    _input(data, source_ref)
    if encoding not in {"utf-8", "utf-8-sig", "gb18030"} or delimiter not in {",", ";", "\t"}:
        raise ValueError("table_csv_dialect_unsupported")
    try:
        text = data.decode(encoding, errors="strict")
        if "\x00" in text:
            raise ValueError("table_csv_nul_rejected")
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        records, starts = [], []
        previous_end = 0
        for record in reader:
            if len(records) >= MAX_ROWS or len(record) > MAX_COLUMNS:
                raise ValueError("table_csv_budget_exceeded")
            starts.append(previous_end + 1)
            records.append(record)
            previous_end = reader.line_num
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("table_csv_decode_or_structure_invalid") from exc
    if area.last_row > len(records):
        raise ValueError("table_area_outside_sheet")
    header = records[area.header_row - 1]
    if area.last_column > len(header):
        raise ValueError("table_area_outside_sheet")
    columns = _headers(header[area.first_column - 1 : area.last_column])
    rows = []
    for index in range(area.first_row - 1, area.last_row):
        if len(records[index]) != len(header):
            raise ValueError("table_csv_ragged_record")
        values = records[index][area.first_column - 1 : area.last_column]
        rows.append(SourceRow(dict(zip(columns, values)), source_ref, "CSV", starts[index]))
    formats = tuple(tuple("@" for _ in columns) for _ in rows)
    return SelectedTable(Table(columns, tuple(rows)), sha256(data).hexdigest(), formats)


def write_table_candidate(
    tables: Mapping[str, Table], *, number_formats: Mapping[tuple[str, int, str], str] | None = None
) -> bytes:
    """New values-only XLSX + baseline/original row locations, not full cell lineage.

    This is mode A, not a replacement for a baseline workbook copy. Its bytes
    remain unverified until the task's Evidence/Analysis checks have succeeded.
    Enrichment callers must also export TableResult.matches/changes and issues.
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
