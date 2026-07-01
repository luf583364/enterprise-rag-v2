"""pdfplumber-backed text-PDF table extraction (TM-3).

This infrastructure adapter intentionally emits only raw cell matrices. TM-1
preprocess/schema inference remains the only place that fills merged headers or
turns a row into a TableFact.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from app.domain.ingestion.parsers.advanced import RawTable


class PdfplumberTableExtractor:
    name = "pdfplumber"

    def __init__(self, *, table_settings: dict[str, Any] | None = None) -> None:
        self._pdfplumber = import_module("pdfplumber")
        self._table_settings = table_settings

    def extract(self, path: str) -> list[RawTable]:
        tables: list[RawTable] = []
        with self._pdfplumber.open(path) as pdf:
            for page_index, page in enumerate(pdf.pages, start=1):
                for matrix in self._extract_page_tables(page):
                    normalized = _normalize_matrix(matrix)
                    if _has_content(normalized):
                        tables.append(
                            RawTable(
                                page=int(getattr(page, "page_number", page_index)),
                                raw_matrix=normalized,
                                merged_ranges=[],
                            )
                        )
        return tables

    def _extract_page_tables(self, page) -> list[list[list[Any]]]:
        if self._table_settings is None:
            return page.extract_tables() or []
        return page.extract_tables(table_settings=self._table_settings) or []


def _normalize_matrix(matrix: list[list[Any]]) -> list[list[str]]:
    return [[_normalize_cell(cell) for cell in row] for row in matrix]


def _normalize_cell(cell: Any) -> str:
    if cell is None:
        return ""
    return str(cell).replace("\xa0", " ").strip()


def _has_content(matrix: list[list[str]]) -> bool:
    return any(any(cell for cell in row) for row in matrix)
