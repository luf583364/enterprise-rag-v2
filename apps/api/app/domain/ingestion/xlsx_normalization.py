"""Read-only XLSX safety inspection and content-free workbook diagnostics.

This module implements principles reviewed from a general XLSX Skill without
executing third-party code.  It never evaluates formulas, macros, external
links, or network resources and never records cell values.
"""

from __future__ import annotations

from pathlib import Path
from zipfile import BadZipFile, ZipFile

import openpyxl
from pydantic import BaseModel, Field

from app.domain.ingestion.parsers.base import XlsxSheetDiagnostics, XlsxWorkbookDiagnostics


class XlsxResourceLimits(BaseModel):
    max_zip_members: int = Field(default=10_000, ge=1)
    max_total_uncompressed_bytes: int = Field(default=512 * 1024 * 1024, ge=1)
    max_compression_ratio: float = Field(default=200.0, gt=0)
    max_worksheets: int = Field(default=256, ge=1)
    max_rows_per_sheet: int = Field(default=200_000, ge=1)
    max_columns_per_sheet: int = Field(default=10_000, ge=1)
    max_cells_per_sheet: int = Field(default=5_000_000, ge=1)
    max_non_empty_cells: int = Field(default=2_000_000, ge=1)


class XlsxResourceLimitExceeded(RuntimeError):
    """Typed, content-free fail-closed resource rejection."""

    def __init__(self, code: str, *, actual: int | float, limit: int | float) -> None:
        self.code = code
        self.actual = actual
        self.limit = limit
        super().__init__(f"{code}: actual={actual}, limit={limit}")


class XlsxWorkbookInspector:
    def __init__(self, limits: XlsxResourceLimits | None = None) -> None:
        self._limits = limits or XlsxResourceLimits()

    def validate(self, path: str) -> None:
        """Always-on resource gate without enhanced formula/risk profiling."""
        _inspect_zip(Path(path), self._limits)
        workbook = openpyxl.load_workbook(
            path,
            read_only=True,
            data_only=True,
            keep_links=False,
            keep_vba=False,
        )
        try:
            _validate_workbook_shape(workbook, self._limits, count_non_empty=True)
        finally:
            workbook.close()

    def inspect(self, path: str) -> XlsxWorkbookDiagnostics:
        archive = _inspect_zip(Path(path), self._limits)
        # Formula view reads formula tokens as strings; it never evaluates them.
        formula_book = openpyxl.load_workbook(
            path,
            read_only=True,
            data_only=False,
            keep_links=False,
            keep_vba=False,
        )
        # Cached view is used only to count formula caches. Cell values never
        # leave this function or enter diagnostics.
        cached_book = openpyxl.load_workbook(
            path,
            read_only=True,
            data_only=True,
            keep_links=False,
            keep_vba=False,
        )
        try:
            _validate_workbook_shape(formula_book, self._limits, count_non_empty=False)
            sheets: list[XlsxSheetDiagnostics] = []
            total_non_empty = 0
            total_formulas = 0
            total_missing_cache = 0
            hidden_count = 0
            for index, (formula_sheet, cached_sheet) in enumerate(
                zip(formula_book.worksheets, cached_book.worksheets, strict=True)
            ):
                row_count = int(formula_sheet.max_row or 0)
                column_count = int(formula_sheet.max_column or 0)
                if row_count > self._limits.max_rows_per_sheet:
                    _raise_limit(
                        "SHEET_ROW_COUNT_EXCEEDED", row_count, self._limits.max_rows_per_sheet
                    )
                if column_count > self._limits.max_columns_per_sheet:
                    _raise_limit(
                        "SHEET_COLUMN_COUNT_EXCEEDED",
                        column_count,
                        self._limits.max_columns_per_sheet,
                    )
                cell_scan_count = row_count * column_count
                if cell_scan_count > self._limits.max_cells_per_sheet:
                    _raise_limit(
                        "SHEET_CELL_SCAN_COUNT_EXCEEDED",
                        cell_scan_count,
                        self._limits.max_cells_per_sheet,
                    )
                non_empty = 0
                formulas = 0
                missing_cache = 0
                for formula_row, cached_row in zip(
                    formula_sheet.iter_rows(),
                    cached_sheet.iter_rows(),
                    strict=False,
                ):
                    for formula_cell, cached_cell in zip(formula_row, cached_row, strict=False):
                        if formula_cell.value is not None:
                            non_empty += 1
                            total_non_empty += 1
                            if total_non_empty > self._limits.max_non_empty_cells:
                                _raise_limit(
                                    "NON_EMPTY_CELL_COUNT_EXCEEDED",
                                    total_non_empty,
                                    self._limits.max_non_empty_cells,
                                )
                        if formula_cell.data_type == "f":
                            formulas += 1
                            if cached_cell.value is None:
                                missing_cache += 1
                total_formulas += formulas
                total_missing_cache += missing_cache
                hidden = formula_sheet.sheet_state != "visible"
                hidden_count += int(hidden)
                sheets.append(
                    XlsxSheetDiagnostics(
                        sheet_index=index,
                        hidden=hidden,
                        row_count=row_count,
                        column_count=column_count,
                        non_empty_cell_count=non_empty,
                        formula_cell_count=formulas,
                        formula_cached_value_missing_count=missing_cache,
                    )
                )
            return XlsxWorkbookDiagnostics(
                macro_present=archive["macro_present"],
                external_link_count=archive["external_link_count"],
                hidden_sheet_count=hidden_count,
                formula_cell_count=total_formulas,
                formula_cached_value_missing_count=total_missing_cache,
                worksheet_count=len(sheets),
                table_count=int(archive["table_count"]),
                non_empty_cell_count=total_non_empty,
                zip_member_count=archive["zip_member_count"],
                total_uncompressed_bytes=archive["total_uncompressed_bytes"],
                max_compression_ratio=archive["max_compression_ratio"],
                sheets=sheets,
            )
        finally:
            formula_book.close()
            cached_book.close()


def _inspect_zip(path: Path, limits: XlsxResourceLimits) -> dict[str, int | float | bool]:
    try:
        with ZipFile(path, "r") as archive:
            members = archive.infolist()
    except BadZipFile as exc:
        raise XlsxResourceLimitExceeded("INVALID_XLSX_ARCHIVE", actual=1, limit=0) from exc
    if len(members) > limits.max_zip_members:
        _raise_limit("ZIP_MEMBER_COUNT_EXCEEDED", len(members), limits.max_zip_members)
    total_uncompressed = sum(member.file_size for member in members)
    if total_uncompressed > limits.max_total_uncompressed_bytes:
        _raise_limit(
            "ZIP_UNCOMPRESSED_BYTES_EXCEEDED",
            total_uncompressed,
            limits.max_total_uncompressed_bytes,
        )
    ratios = [
        member.file_size / max(1, member.compress_size)
        for member in members
        if member.file_size
    ]
    max_ratio = max(ratios, default=0.0)
    if max_ratio > limits.max_compression_ratio:
        _raise_limit("ZIP_COMPRESSION_RATIO_EXCEEDED", max_ratio, limits.max_compression_ratio)
    names = [member.filename.replace("\\", "/").lower() for member in members]
    return {
        "macro_present": any(name.endswith("vbaproject.bin") for name in names),
        "external_link_count": sum(
            name.startswith("xl/externallinks/") and name.endswith(".xml") for name in names
        ),
        "table_count": sum(
            name.startswith("xl/tables/") and name.endswith(".xml") for name in names
        ),
        "zip_member_count": len(members),
        "total_uncompressed_bytes": total_uncompressed,
        "max_compression_ratio": max_ratio,
    }


def _validate_workbook_shape(workbook, limits: XlsxResourceLimits, *, count_non_empty: bool) -> None:
    if len(workbook.worksheets) > limits.max_worksheets:
        _raise_limit("WORKSHEET_COUNT_EXCEEDED", len(workbook.worksheets), limits.max_worksheets)
    total_non_empty = 0
    for worksheet in workbook.worksheets:
        row_count = int(worksheet.max_row or 0)
        column_count = int(worksheet.max_column or 0)
        if row_count > limits.max_rows_per_sheet:
            _raise_limit("SHEET_ROW_COUNT_EXCEEDED", row_count, limits.max_rows_per_sheet)
        if column_count > limits.max_columns_per_sheet:
            _raise_limit(
                "SHEET_COLUMN_COUNT_EXCEEDED",
                column_count,
                limits.max_columns_per_sheet,
            )
        cell_scan_count = row_count * column_count
        if cell_scan_count > limits.max_cells_per_sheet:
            _raise_limit(
                "SHEET_CELL_SCAN_COUNT_EXCEEDED",
                cell_scan_count,
                limits.max_cells_per_sheet,
            )
        if not count_non_empty:
            continue
        for row in worksheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    total_non_empty += 1
                    if total_non_empty > limits.max_non_empty_cells:
                        _raise_limit(
                            "NON_EMPTY_CELL_COUNT_EXCEEDED",
                            total_non_empty,
                            limits.max_non_empty_cells,
                        )


def _raise_limit(code: str, actual: int | float, limit: int | float) -> None:
    raise XlsxResourceLimitExceeded(code, actual=actual, limit=limit)
