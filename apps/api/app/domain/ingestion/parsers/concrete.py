"""Future structured PDF parser stubs.

The default PDF path is text-first (`PdfTextParser`). These classes are kept as
explicit future extension points for table-structured PDF/OCR work; they must
not sit on the default PDF route while `parse()` is unimplemented.
"""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedDocument

_PDF_TYPES = {"application/pdf"}

# PDFs that a future default parser handles badly can go through a hi_res parser.
_HI_RES_WHITELIST: set[str] = set()


class DoclingPdfParser:
    """Future text-PDF table-structure parser (Docling TableFormer)."""

    def supports(self, content_type: str, file_name: str) -> bool:
        if file_name in _HI_RES_WHITELIST:
            return False
        return content_type in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        raise NotImplementedError(
            "DoclingPdfParser.parse is intentionally not on the default route. "
            "PDF table structuring lands after text-first ingestion."
        )


class UnstructuredHiResPdfParser:
    """Future whitelist-only fallback for hard PDF/OCR cases."""

    def supports(self, content_type: str, file_name: str) -> bool:
        return file_name in _HI_RES_WHITELIST

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        raise NotImplementedError(
            "UnstructuredHiResPdfParser.parse is reserved for later OCR/hi_res work."
        )
