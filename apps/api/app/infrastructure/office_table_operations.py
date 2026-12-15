"""Row and source coordinates for controlled query exports."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceRow:
    values: dict[str, object]
    source_ref: str
    sheet: str
    row_number: int


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[SourceRow, ...]
