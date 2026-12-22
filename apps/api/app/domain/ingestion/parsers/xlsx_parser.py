"""XLSX parser backed by openpyxl (TM-2).

The parser restores spreadsheet structure only: raw matrix, merged ranges, and
document context. Business semantics such as company/model/spec columns remain
the responsibility of the table-facts inference pipeline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils.cell import range_boundaries

from app.domain.ingestion.parsers.base import (
    DocumentContext,
    MergedRange,
    ParsedDocument,
    ParsedTable,
    XlsxTableRange,
)
from app.domain.ingestion.xlsx_normalization import XlsxWorkbookInspector

_XLSX_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class XlsxParser:
    def __init__(
        self,
        *,
        enhanced_normalization: bool = False,
        inspector: XlsxWorkbookInspector | None = None,
    ) -> None:
        self._enhanced_normalization = enhanced_normalization
        self._inspector = inspector or XlsxWorkbookInspector()

    def supports(self, content_type: str, file_name: str) -> bool:
        lowered_type = content_type.lower()
        return (
            file_name.lower().endswith(".xlsx")
            or lowered_type in _XLSX_TYPES
            or "spreadsheet" in lowered_type
        )

    def parse(
        self,
        path: str,
        *,
        file_id: str,
        file_name: str,
        content_type: str,
        preserve_formulas: bool = False,
    ) -> ParsedDocument:
        if self._enhanced_normalization:
            diagnostics = self._inspector.inspect(path)
        else:
            self._inspector.validate(path)
            diagnostics = None
        workbook = openpyxl.load_workbook(
            path,
            data_only=True,
            keep_links=False,
            keep_vba=False,
        )
        tables: list[ParsedTable] = []
        expressions = None

        try:
            if preserve_formulas:
                expressions = openpyxl.load_workbook(
                    path, data_only=False, keep_links=False, keep_vba=False
                )
            for worksheet in workbook.worksheets:
                raw_matrix, bold_columns = _sheet_cells(worksheet)
                if expressions is not None:
                    for row in expressions[worksheet.title].iter_rows():
                        for cell in row:
                            if cell.data_type == "f":
                                formula = getattr(cell.value, "text", cell.value)
                                cached = raw_matrix[cell.row - 1][cell.column - 1]
                                value = f"缓存值：{cached}" if cached else "缓存缺失，未计算"
                                raw_matrix[cell.row - 1][cell.column - 1] = (
                                    f"[公式：{formula}；{value}]"
                                )
                            elif cell.data_type == "s" and str(cell.value).startswith("="):
                                raw_matrix[cell.row - 1][cell.column - 1] = f"[文本：{cell.value}]"
                if _is_empty_matrix(raw_matrix):
                    continue

                context = DocumentContext(
                    file_id=file_id,
                    file_name=file_name,
                    source_type="xlsx",
                    sheet_name=worksheet.title,
                    document_title=Path(file_name).stem,
                )
                tables.append(
                    ParsedTable(
                        table_id=f"{file_id}:{worksheet.title}",
                        raw_matrix=raw_matrix,
                        merged_ranges=_merged_ranges(worksheet),
                        xlsx_table_ranges=_table_ranges(worksheet),
                        xlsx_bold_columns=bold_columns,
                        context=context,
                        parser_name="openpyxl",
                        parser_version=openpyxl.__version__,
                    )
                )
        finally:
            if expressions is not None:
                expressions.close()
            workbook.close()

        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[],
            tables=tables,
            xlsx_diagnostics=diagnostics,
        )


def _sheet_cells(worksheet: Any) -> tuple[list[list[str]], dict[int, frozenset[int]]]:
    matrix: list[list[str]] = []
    bold_columns: dict[int, frozenset[int]] = {}
    for row_index, row in enumerate(worksheet.iter_rows()):
        matrix.append([_cell_to_text(cell.value) for cell in row])
        bold = frozenset(
            col
            for col, cell in enumerate(row)
            if isinstance(cell.value, str)
            and cell.value.strip()
            and cell.has_style
            and cell.font.bold
        )
        if bold:
            bold_columns[row_index] = bold
    return matrix, bold_columns


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _merged_ranges(worksheet: Any) -> list[MergedRange]:
    return [
        MergedRange(
            row_start=cell_range.min_row - 1,
            row_end=cell_range.max_row - 1,
            col_start=cell_range.min_col - 1,
            col_end=cell_range.max_col - 1,
        )
        for cell_range in worksheet.merged_cells.ranges
    ]


def _table_ranges(worksheet: Any) -> list[XlsxTableRange]:
    ranges: list[XlsxTableRange] = []
    for table in worksheet.tables.values():
        left, top, right, bottom = range_boundaries(table.ref)
        ranges.append(
            XlsxTableRange(
                row_start=top - 1,
                row_end=bottom - 1,
                col_start=left - 1,
                col_end=right - 1,
                has_header=table.headerRowCount != 0,
            )
        )
    return ranges


def _is_empty_matrix(raw_matrix: list[list[str]]) -> bool:
    return not any(any(cell.strip() for cell in row) for row in raw_matrix)
