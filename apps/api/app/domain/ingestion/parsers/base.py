"""Parser output contract + parser interface (P2 dispatch item 3).

Every parser — DOCX-native, Docling, Unstructured — must emit this *same*
normalized `ParsedDocument`, so the table-fact indexer and chunker never branch
on which parser ran. Tables keep their cell structure (headers + rows), never a
flattened string: that is the D5 root-cause fix — get the table right at
ingestion, not by patching rows/columns at answer time."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field


class ParsedTableRow(BaseModel):
    """One table row as an ordered header→cell map plus its provenance, so a
    citation can point at exactly this row (TF06 granularity = table_row)."""

    row_id: str
    cells: dict[str, str]
    source_span: str | None = None


class ParsedTable(BaseModel):
    table_id: str
    page: int | None = None
    caption: str | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[ParsedTableRow] = Field(default_factory=list)


class ParsedBlock(BaseModel):
    """A non-table text block (paragraph / heading / list item)."""

    block_id: str
    kind: str = "paragraph"
    text: str = ""
    page: int | None = None


class ParsedDocument(BaseModel):
    file_id: str
    file_name: str
    content_type: str
    blocks: list[ParsedBlock] = Field(default_factory=list)
    tables: list[ParsedTable] = Field(default_factory=list)


@runtime_checkable
class DocumentParser(Protocol):
    """A parser advertises which content it handles and returns a
    `ParsedDocument`. `supports()` is deterministic; `parse()` is where the
    heavy/business-specific work lives."""

    def supports(self, content_type: str, file_name: str) -> bool: ...

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument: ...
