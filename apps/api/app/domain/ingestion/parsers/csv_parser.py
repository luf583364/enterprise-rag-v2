"""Bounded UTF-8 CSV structure for opted-in chat attachments; no type inference."""

import csv
from pathlib import Path

from app.domain.ingestion.parsers.base import ParsedDocument, ParsedTable

MAX_CSV_BYTES = 50 * 1024 * 1024
MAX_CSV_ROWS = 100_000
MAX_CSV_COLUMNS = 1024
MAX_CSV_CELLS = 1_000_000
MAX_CSV_CHARS = 16_000_000


class CsvParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        return (
            file_name.lower().endswith(".csv")
            or content_type.split(";", 1)[0].lower() == "text/csv"
        )

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        if Path(path).stat().st_size > MAX_CSV_BYTES:
            raise ValueError("CSV_BYTE_LIMIT")
        rows: list[list[str]] = []
        cells = chars = 0
        with open(path, encoding="utf-8-sig", newline="") as source:
            # Keep csv's bounded field-size limit; never mutate its process-global setting.
            for row in csv.reader(source, strict=True):
                cells += len(row)
                chars += sum(len(value) for value in row)
                if (
                    len(rows) >= MAX_CSV_ROWS
                    or len(row) > MAX_CSV_COLUMNS
                    or cells > MAX_CSV_CELLS
                    or chars > MAX_CSV_CHARS
                ):
                    raise ValueError("CSV_RESOURCE_LIMIT")
                if any("\x00" in value for value in row):
                    raise ValueError("CSV_NUL_INVALID")
                rows.append(row)
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            tables=[
                ParsedTable(
                    table_id=f"{file_id}:csv",
                    raw_matrix=rows,
                    parser_name="csv",
                    parser_version="1",
                )
            ],
        )
