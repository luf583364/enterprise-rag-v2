"""PyMuPDF-backed table extraction using the project's core PDF dependency.

Unlike plain page text, ``Page.find_tables()`` keeps the physical cell grid.
Merged-cell spans are reconstructed from cell bounding boxes so the existing
table preprocessor can forward-fill model names and shared performance values
without any product-specific rules.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Sequence

from app.domain.ingestion.parsers.advanced import RawTable
from app.domain.ingestion.parsers.base import MergedRange

_COORD_TOLERANCE = 0.5


class PymupdfTableExtractor:
    name = "pymupdf"

    def __init__(self, *, table_settings: dict[str, Any] | None = None) -> None:
        self._fitz = import_module("fitz")
        self._table_settings = table_settings or {}

    def extract(self, path: str) -> list[RawTable]:
        tables: list[RawTable] = []
        with self._fitz.open(path) as pdf:
            for page_index, page in enumerate(pdf, start=1):
                finder = page.find_tables(**self._table_settings)
                for table_index, table in enumerate(finder.tables):
                    matrix = _normalize_matrix(table.extract())
                    if not _has_content(matrix):
                        continue
                    tables.append(
                        RawTable(
                            page=page_index,
                            caption=f"page:{page_index}:table:{table_index}",
                            raw_matrix=matrix,
                            merged_ranges=_infer_merged_ranges(table.rows),
                        )
                    )
        return tables


def _infer_merged_ranges(rows: Sequence[Any]) -> list[MergedRange]:
    """Infer inclusive matrix spans from the physical cell rectangles."""

    if not rows:
        return []
    row_starts = [_row_start(row) for row in rows]
    column_count = max((len(getattr(row, "cells", ())) for row in rows), default=0)
    column_starts = [_column_start(rows, column) for column in range(column_count)]
    merges: list[MergedRange] = []
    seen: set[tuple[int, int, int, int]] = set()

    for row_index, row in enumerate(rows):
        for column_index, cell in enumerate(getattr(row, "cells", ())):
            if cell is None:
                continue
            x0, y0, x1, y1 = (float(value) for value in cell)
            row_end = _span_end(row_starts, row_index, y1)
            column_end = _span_end(column_starts, column_index, x1)
            if row_end == row_index and column_end == column_index:
                continue
            marker = (row_index, row_end, column_index, column_end)
            if marker in seen:
                continue
            seen.add(marker)
            merges.append(
                MergedRange(
                    row_start=row_index,
                    row_end=row_end,
                    col_start=column_index,
                    col_end=column_end,
                )
            )
    return merges


def _row_start(row: Any) -> float | None:
    starts = [float(cell[1]) for cell in getattr(row, "cells", ()) if cell is not None]
    return min(starts, default=None)


def _column_start(rows: Sequence[Any], column: int) -> float | None:
    starts = [
        float(row.cells[column][0])
        for row in rows
        if column < len(getattr(row, "cells", ())) and row.cells[column] is not None
    ]
    return min(starts, default=None)


def _span_end(starts: Sequence[float | None], start_index: int, far_edge: float) -> int:
    end = start_index
    for index in range(start_index + 1, len(starts)):
        axis_start = starts[index]
        if axis_start is None:
            continue
        if axis_start < far_edge - _COORD_TOLERANCE:
            end = index
            continue
        break
    return end


def _normalize_matrix(matrix: list[list[Any]]) -> list[list[str]]:
    return [["" if cell is None else str(cell).strip() for cell in row] for row in matrix]


def _has_content(matrix: list[list[str]]) -> bool:
    return any(any(cell for cell in row) for row in matrix)
