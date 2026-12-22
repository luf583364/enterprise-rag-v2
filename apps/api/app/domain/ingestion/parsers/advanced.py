"""TM-3 advanced PDF: table extraction + scanned-PDF/image OCR (seam).

Heavy deps (Docling/pdfplumber/RapidOCR) live behind two Protocols so the domain
stays import-light and testable. `AdvancedPdfParser` composes the existing
text-first `PdfTextParser` with an optional table extractor and an optional OCR
engine, choosing internally:

  usable embedded text → text blocks (+ extractor tables)
  scanned or unreadable pages → targeted OCR blocks/tables
  unresolved OCR pages → NeedsOcrError with source page numbers

Tables it emits use the same `ParsedTable.raw_matrix` shape as the openpyxl path,
so the TM-1 mapping/preprocess pipeline maps columns→fields with no new branch.
"""

from __future__ import annotations

import re
from html import unescape
from typing import Protocol, runtime_checkable
import unicodedata

from pydantic import BaseModel, Field

from app.domain.ingestion.parsers.base import (
    MergedRange,
    NeedsOcrError,
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
)
from app.domain.ingestion.parsers.pdf_parser import PdfMixedPageText, PdfTextParser
from app.domain.network_policy.errors import EgressPolicyDenied

_PDF_TYPES = {"application/pdf"}
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
_MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+")
_MARKDOWN_BOLD_LINE = re.compile(r"^(\*\*|__)(.+)\1$")
_LAYOUT_HTML_TAG = re.compile(r"</?(?:div|p|span|b|i|em|strong)\b[^>]*>", re.IGNORECASE)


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
        text_parser: PdfTextParser | None = None,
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
            doc, ocr_pages, mixed_pages = self._text.read_pages(
                path,
                file_id=file_id,
                file_name=file_name,
                content_type=content_type,
            )
            if ocr_pages:
                ocr_doc = self._ocr_parse(
                    path,
                    file_id,
                    file_name,
                    content_type,
                    pages=ocr_pages,
                    mixed_pages=mixed_pages,
                )
                doc.blocks = sorted(
                    [block for block in doc.blocks if block.page not in ocr_pages] + ocr_doc.blocks,
                    key=lambda block: block.page or 0,
                )
                doc.tables.extend(ocr_doc.tables)
                doc.pdf_ocr_pages = frozenset(ocr_pages)
            if self._tables is not None:
                raw_tables = [
                    table for table in self._tables.extract(path) if table.page not in ocr_pages
                ]
                doc.tables.extend(_to_parsed_tables(raw_tables, self._tables.name))
            return doc

        # image route (only reachable when an OCR engine is configured)
        if self._ocr is None:
            raise NeedsOcrError()
        return self._ocr_parse(path, file_id, file_name, content_type)

    def _ocr_parse(
        self,
        path: str,
        file_id: str,
        file_name: str,
        content_type: str,
        *,
        pages: set[int] | None = None,
        mixed_pages: dict[int, PdfMixedPageText] | None = None,
    ) -> ParsedDocument:
        if self._ocr is None:
            raise NeedsOcrError(
                "NEEDS_OCR: PDF 页面需要文字识别，当前没有可用的 OCR", pages=pages or set()
            )
        try:
            result = self._ocr.recognize(
                path, content_type=content_type, lang=self._lang, pages=pages
            )
        except (EgressPolicyDenied, NeedsOcrError):
            raise
        except Exception as exc:
            if pages is None:
                raise
            raise NeedsOcrError("NEEDS_OCR: OCR 请求中断，以下页识别未确认", pages=pages) from exc

        blocks: list[ParsedBlock] = []
        tables: list[ParsedTable] = []
        recognized: set[int] = set()
        seen: set[int] = set()
        for page in result.pages:
            if pages is not None and (page.page not in pages or page.page in seen):
                raise NeedsOcrError("NEEDS_OCR: OCR 返回页码不匹配，以下页识别未确认", pages=pages)
            seen.add(page.page)
            if pages is not None and any(
                table.page not in {None, page.page} for table in page.tables
            ):
                raise NeedsOcrError("NEEDS_OCR: OCR 表格页码与返回页面不一致", pages={page.page})
            usable_tables = [
                table
                for table in page.tables
                if any(cell.strip() for row in table.raw_matrix for cell in row)
            ]
            scan_text = page.text.strip()
            native = mixed_pages.get(page.page) if mixed_pages else None
            if native is not None:
                scan_text = _remove_native_line_echoes(scan_text, native.raw)
            if scan_text or usable_tables:
                recognized.add(page.page)
            text = scan_text
            if native is not None:
                text = "\n".join(
                    part for part in (native.before_image, scan_text, native.after_image) if part
                )
            if text:
                blocks.append(
                    ParsedBlock(
                        block_id=f"{file_id}-ocr-p{page.page}",
                        kind="ocr_text" if scan_text else "paragraph",
                        text=text,
                        page=page.page,
                        source_span=f"page:{page.page}"
                        if pages is not None
                        else f"page={page.page}",
                    )
                )
            tables.extend(_to_parsed_tables(usable_tables, self._ocr.name, page=page.page))
        if pages is not None and (missing_pages := pages - recognized):
            raise NeedsOcrError("NEEDS_OCR: OCR 未返回可用文字或表格", pages=missing_pages)
        if not blocks and not tables:
            raise NeedsOcrError("NEEDS_OCR: OCR produced no usable text or tables")
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=tables,
        )


def _remove_native_line_echoes(ocr_text: str, native_text: str) -> str:
    def line_key(line: str) -> str:
        normalized = unicodedata.normalize("NFKC", unescape(_LAYOUT_HTML_TAG.sub("", line))).strip()
        normalized = _MARKDOWN_HEADING.sub("", normalized)
        # OCR presentation wrappers and CJK spacing do not constitute newly read evidence.
        return "".join(_MARKDOWN_BOLD_LINE.sub(r"\2", normalized).split())

    native_keys = {line_key(line) for line in native_text.splitlines()}
    return "\n".join(
        line for line in ocr_text.splitlines() if (key := line_key(line)) and key not in native_keys
    ).strip()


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
