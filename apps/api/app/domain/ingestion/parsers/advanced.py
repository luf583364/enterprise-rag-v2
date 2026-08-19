"""TM-3 advanced PDF: table extraction + scanned-PDF/image OCR (seam).

Heavy deps (Docling/pdfplumber/RapidOCR) live behind two Protocols so the domain
stays import-light and testable. `AdvancedPdfParser` composes the existing
text-first `PdfTextParser` with an optional table extractor and an optional OCR
engine, choosing internally:

  embedded text present → text blocks (+ extractor tables)
  no usable text + OCR engine → OCR blocks/tables
  no usable text + no OCR → NeedsOcrError (unchanged terminal state)

Tables it emits use the same `ParsedTable.raw_matrix` shape as the openpyxl path,
so the TM-1 mapping/preprocess pipeline maps columns→fields with no new branch.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.domain.ingestion.parsers.base import (
    MergedRange,
    NeedsOcrError,
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
)
from app.domain.ingestion.parsers.pdf_parser import PDF_LOW_QUALITY_BLOCK_KIND, PdfTextParser

_PDF_TYPES = {"application/pdf"}
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


class RawTable(BaseModel):
    """A table as a raw cell matrix + merge spans — engine-neutral."""

    page: int | None = None
    caption: str | None = None
    raw_matrix: list[list[str]] = Field(default_factory=list)
    merged_ranges: list[MergedRange] = Field(default_factory=list)


class OcrPage(BaseModel):
    page: int
    text: str = ""
    tables: list[RawTable] = Field(default_factory=list)


class OcrResult(BaseModel):
    pages: list[OcrPage] = Field(default_factory=list)


@runtime_checkable
class OcrEngine(Protocol):
    """Recognizes scanned PDFs / images. Real impls (RapidOCR/PaddleOCR/Docling)
    live in infrastructure and are config-gated optional extras."""

    name: str

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult: ...


@runtime_checkable
class PdfTableExtractor(Protocol):
    """Extracts tables from a *text* PDF (pdfplumber/Docling TableFormer)."""

    name: str

    def extract(self, path: str) -> list[RawTable]: ...


class AdvancedPdfParser:
    def __init__(
        self,
        *,
        table_extractor: PdfTableExtractor | None = None,
        ocr_engine: OcrEngine | None = None,
        lang: str = "ch",
        text_parser: object | None = None,
    ) -> None:
        # text_parser is injectable for tests; defaults to the real PyMuPDF parser.
        self._text = text_parser or PdfTextParser()
        self._tables = table_extractor
        self._ocr = ocr_engine
        self._lang = lang

    def supports(self, content_type: str, file_name: str) -> bool:
        ct, fn = content_type.lower(), file_name.lower()
        if ct in _PDF_TYPES or fn.endswith(".pdf"):
            return True
        # Accepted images always belong to this parser. When OCR is not
        # configured, ``parse`` raises NeedsOcrError so the shared ingestion
        # service reports the governed ``needs_ocr`` terminal state instead of
        # turning a known image format into a generic unsupported-file failure.
        return ct.startswith("image/") or fn.endswith(_IMAGE_EXTS)

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        is_pdf = content_type.lower() in _PDF_TYPES or file_name.lower().endswith(".pdf")
        if is_pdf:
            try:
                doc = self._text.parse(
                    path, file_id=file_id, file_name=file_name, content_type=content_type
                )
            except NeedsOcrError:
                if self._ocr is None:
                    raise
                return self._ocr_parse(path, file_id, file_name, content_type)
            low_quality_pages = {
                block.page
                for block in doc.blocks
                if block.kind == PDF_LOW_QUALITY_BLOCK_KIND and block.page is not None
            }
            if self._ocr is not None and low_quality_pages:
                ocr_result = self._ocr.recognize(
                    path,
                    content_type=content_type,
                    lang=self._lang,
                    pages=low_quality_pages,
                )
                doc = _replace_low_quality_blocks(doc, ocr_result, file_id=file_id)
            if self._tables is not None:
                doc.tables.extend(_to_parsed_tables(self._tables.extract(path), self._tables.name))
            return doc

        # image route (only reachable when an OCR engine is configured)
        if self._ocr is None:
            raise NeedsOcrError()
        return self._ocr_parse(path, file_id, file_name, content_type)

    def _ocr_parse(
        self, path: str, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        assert self._ocr is not None
        result = self._ocr.recognize(path, content_type=content_type, lang=self._lang, pages=None)
        blocks: list[ParsedBlock] = []
        tables: list[ParsedTable] = []
        for page in result.pages:
            if page.text.strip():
                blocks.append(
                    ParsedBlock(
                        block_id=f"{file_id}-ocr-p{page.page}",
                        kind="ocr_text",
                        text=page.text,
                        page=page.page,
                        source_span=f"page={page.page}",
                    )
                )
            tables.extend(_to_parsed_tables(page.tables, self._ocr.name, page=page.page))
        if not blocks and not tables:
            raise NeedsOcrError("NEEDS_OCR: OCR produced no usable text or tables")
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=tables,
        )


def _replace_low_quality_blocks(
    doc: ParsedDocument, result: OcrResult, *, file_id: str
) -> ParsedDocument:
    ocr_text_by_page = {page.page: page.text.strip() for page in result.pages if page.text.strip()}
    blocks: list[ParsedBlock] = []
    for block in doc.blocks:
        if block.kind != PDF_LOW_QUALITY_BLOCK_KIND or block.page not in ocr_text_by_page:
            blocks.append(block)
            continue
        assert block.page is not None
        blocks.append(
            ParsedBlock(
                block_id=f"{file_id}-ocr-p{block.page}",
                kind="ocr_text",
                text=ocr_text_by_page[block.page],
                page=block.page,
                source_span=f"page:{block.page}",
            )
        )
    return doc.model_copy(update={"blocks": blocks})


def _to_parsed_tables(
    raw: list[RawTable], parser_name: str, *, page: int | None = None
) -> list[ParsedTable]:
    out: list[ParsedTable] = []
    for index, table in enumerate(raw):
        out.append(
            ParsedTable(
                table_id=f"{parser_name}-{page if page is not None else 'p'}-{index}",
                page=table.page if table.page is not None else page,
                caption=table.caption,
                raw_matrix=table.raw_matrix,
                merged_ranges=table.merged_ranges,
                parser_name=parser_name,
            )
        )
    return out
