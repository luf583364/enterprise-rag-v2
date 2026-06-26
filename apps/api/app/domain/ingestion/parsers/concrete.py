"""Concrete parser stubs (P2 dispatch item 3).

`supports()` is implemented now (deterministic content-type routing). `parse()`
is intentionally left as a guarded `NotImplementedError`: the real extractors
pull in heavy dependencies (Docling TableFormer, Unstructured hi_res) AND, more
importantly, the table→fact column mapping they feed is a business-semantic
decision that P2 dispatch item 1 (human) must confirm against real table shapes.
Wiring a guessed extractor here would re-create the V1 D5 contamination.

When the human has confirmed the table schema and the deps are added to
pyproject, replace each `parse()` body — the `ParsedDocument` contract in
base.py does not change (iron law #10 applies only to the wire/event contract,
but the parser contract is deliberately stable for the same reason)."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedDocument

_DOCX_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_PDF_TYPES = {"application/pdf"}

# PDFs that the default parser handles badly go through the hi_res whitelist
# parser instead. Kept as data so the routing stays declarative, not hardcoded.
_HI_RES_WHITELIST: set[str] = set()


class DocxParser:
    """DOCX-native structured parsing (preferred path — Word already carries
    table structure, so no ML table reconstruction is needed)."""

    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type in _DOCX_TYPES or file_name.lower().endswith(".docx")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        raise NotImplementedError(
            "DocxParser.parse lands in P2 once the table schema (dispatch item 1) "
            "is confirmed and python-docx is added to pyproject. See "
            "docs/migration/execution_plan.md P2."
        )


class DoclingPdfParser:
    """Default PDF parser — Docling TableFormer emits cell-structured tables."""

    def supports(self, content_type: str, file_name: str) -> bool:
        if file_name in _HI_RES_WHITELIST:
            return False
        return content_type in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        raise NotImplementedError(
            "DoclingPdfParser.parse lands in P2 once Docling is added to pyproject "
            "and the TableFormer→TableFact mapping is confirmed. See "
            "docs/migration/execution_plan.md P2."
        )


class UnstructuredHiResPdfParser:
    """Whitelist-only fallback for PDFs Docling handles poorly (Unstructured
    `hi_res`)."""

    def supports(self, content_type: str, file_name: str) -> bool:
        return file_name in _HI_RES_WHITELIST

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        raise NotImplementedError(
            "UnstructuredHiResPdfParser.parse lands in P2 (hi_res whitelist). See "
            "docs/migration/execution_plan.md P2."
        )
