"""XLSX parser backed by openpyxl (TM-2).

The parser restores spreadsheet structure only: raw matrix, merged ranges, and
document context. Business semantics such as company/model/spec columns remain
the responsibility of the table-facts inference pipeline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl

from app.domain.ingestion.parsers.base import (
    DocumentContext,
    MergedRange,
    ParsedDocument,
    ParsedTable,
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
        self, path: str, *, file_id: str, file_name: str, content_type: str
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

        try:
            for worksheet in workbook.worksheets:
                raw_matrix = _raw_matrix(worksheet)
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
                        context=context,
                        parser_name="openpyxl",
                        parser_version=openpyxl.__version__,
                    )
                )
        finally:
            workbook.close()

        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[],
            tables=tables,
            xlsx_diagnostics=diagnostics,
        )


def _raw_matrix(worksheet: Any) -> list[list[str]]:
    return [
        [_cell_to_text(value) for value in row] for row in worksheet.iter_rows(values_only=True)
    ]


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


def _is_empty_matrix(raw_matrix: list[list[str]]) -> bool:
    return not any(any(cell.strip() for cell in row) for row in raw_matrix)
