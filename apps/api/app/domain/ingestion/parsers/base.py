"""Parser output contract + parser interface (P2 dispatch item 3).

Every parser — DOCX-native, Docling, Unstructured — must emit this *same*
normalized `ParsedDocument`, so the table-fact indexer and chunker never branch
on which parser ran. Tables keep their cell structure (headers + rows), never a
flattened string: that is the D5 root-cause fix — get the table right at
ingestion, not by patching rows/columns at answer time."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

SourceType = Literal["xlsx", "docx", "pdf", "image"]


class DocumentContext(BaseModel):
    """Where a table came from. Feeds company_source="document_context" and the
    audit/review trail (file, sheet, page, document title, an externally-known
    company e.g. from the upload form)."""

    file_id: str
    file_name: str
    source_type: SourceType
    sheet_name: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    document_title: str | None = None
    known_company: str | None = None
    language: list[str] = Field(default_factory=list)


class MergedRange(BaseModel):
    """A merged cell span in matrix coordinates (inclusive), so vertical merges
    (a model name spanning several spec rows) can be forward-filled at
    preprocess time instead of leaving inherited cells blank."""

    row_start: int
    row_end: int
    col_start: int
    col_end: int


class XlsxTableRange(BaseModel):
    """Excel's declared table rectangle in zero-based, inclusive coordinates."""

    row_start: int
    row_end: int
    col_start: int
    col_end: int
    has_header: bool


class XlsxTableBoundaryReview(BaseModel):
    file_name: str
    sheet_name: str
    cell_range: str

    def message(self) -> str:
        return (
            f"《{self.file_name}》的 {self.sheet_name}!{self.cell_range} 表格边界需要人工确认。"
            "请在 Excel 中分别选中各表，使用「插入 → 表格」标记范围后重新上传。"
        )


class XlsxTableBoundaryError(ValueError):
    def __init__(self, review: XlsxTableBoundaryReview) -> None:
        self.review = review
        super().__init__(review.message())


class ParsedTableRow(BaseModel):
    """One table row as an ordered header→cell map plus its provenance, so a
    citation can point at exactly this row (TF06 granularity = table_row)."""

    row_id: str
    cells: dict[str, str]
    unnamed_cells: dict[int, str] = Field(default_factory=dict)
    source_span: str | None = None
    page: int | None = None


class XlsxSheetDiagnostics(BaseModel):
    """Content-free sheet profile. It intentionally has no sheet name or cells."""

    sheet_index: int
    hidden: bool
    row_count: int
    column_count: int
    non_empty_cell_count: int
    formula_cell_count: int
    formula_cached_value_missing_count: int


class XlsxWorkbookDiagnostics(BaseModel):
    """Safe workbook-level diagnostics shared with the generic parsed document."""

    schema_version: str = "xlsx-workbook-diagnostics.v1"
    macro_present: bool = False
    external_link_count: int = 0
    hidden_sheet_count: int = 0
    formula_cell_count: int = 0
    formula_cached_value_missing_count: int = 0
    worksheet_count: int = 0
    table_count: int = 0
    non_empty_cell_count: int = 0
    zip_member_count: int = 0
    total_uncompressed_bytes: int = 0
    max_compression_ratio: float = 0.0
    sheets: list[XlsxSheetDiagnostics] = Field(default_factory=list)


class ParsedTable(BaseModel):
    table_id: str
    preceding_block_count: int | None = Field(default=None, ge=0)
    page: int | None = None
    caption: str | None = None
    # --- raw structural view (matrix-first parsers: openpyxl / OCR) ---
    raw_matrix: list[list[str]] = Field(default_factory=list)
    merged_ranges: list[MergedRange] = Field(default_factory=list)
    xlsx_table_ranges: list[XlsxTableRange] = Field(default_factory=list, exclude=True)
    xlsx_bold_columns: dict[int, frozenset[int]] = Field(default_factory=dict, exclude=True)
    title_candidates: list[str] = Field(default_factory=list)
    context: DocumentContext | None = None
    preview_html: str | None = None
    parser_name: str | None = None
    parser_version: str | None = None
    # --- post-preprocess view (filled by table_facts.preprocess) ---
    header_row_indices: list[int] = Field(default_factory=list)
    data_row_start: int | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[ParsedTableRow] = Field(default_factory=list)


class ParsedBlock(BaseModel):
    """A non-table text block (paragraph / heading / list item)."""

    block_id: str
    kind: str = "paragraph"
    text: str = ""
    page: int | None = None
    source_span: str | None = None
    # Optional structural context. Parsers that understand a hierarchy (for
    # example Markdown) populate this; legacy/plain-text parsers leave it
    # empty. Retrieval may use it without branching on a concrete parser.
    heading_path: list[str] = Field(default_factory=list)
    line_start: int | None = None
    line_end: int | None = None
    page_continuation: str | None = None


class ParsedDocument(BaseModel):
    file_id: str
    file_name: str
    content_type: str
    blocks: list[ParsedBlock] = Field(default_factory=list)
    tables: list[ParsedTable] = Field(default_factory=list)
    xlsx_diagnostics: XlsxWorkbookDiagnostics | None = None
    pdf_ocr_pages: frozenset[int] = Field(default_factory=frozenset, exclude=True)


class NeedsOcrError(RuntimeError):
    """A source still requires OCR before its evidence can be published."""

    code = "NEEDS_OCR"

    def __init__(
        self,
        message: str = "NEEDS_OCR: no usable embedded text; OCR is required",
        *,
        pages: set[int] | frozenset[int] = frozenset(),
    ) -> None:
        self.pages = tuple(sorted(pages))
        if self.pages:
            message += f"（页码：{'、'.join(map(str, self.pages))}）"
        super().__init__(message)


@runtime_checkable
class DocumentParser(Protocol):
    """A parser advertises which content it handles and returns a
    `ParsedDocument`. `supports()` is deterministic; `parse()` is where the
    heavy/business-specific work lives."""

    def supports(self, content_type: str, file_name: str) -> bool: ...

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument: ...
