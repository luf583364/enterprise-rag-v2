"""Parser selection (P2 dispatch item 3).

Deterministic: pick the first registered parser whose `supports()` returns True.
Order matters — the hi_res whitelist parser is checked before the default PDF
parser so a whitelisted file escapes the default path. No content sniffing /
guessing here; selection is purely content-type + filename + the declared
whitelist."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import DocumentParser
from app.domain.ingestion.parsers.concrete import (
    DoclingPdfParser,
    DocxParser,
    UnstructuredHiResPdfParser,
)


class UnsupportedDocument(ValueError):
    """No registered parser handles this content type."""


class ParserRouter:
    def __init__(self, parsers: list[DocumentParser] | None = None) -> None:
        # hi_res whitelist first, then DOCX-native, then default Docling PDF.
        self._parsers = parsers or [
            UnstructuredHiResPdfParser(),
            DocxParser(),
            DoclingPdfParser(),
        ]

    def select(self, content_type: str, file_name: str) -> DocumentParser:
        for parser in self._parsers:
            if parser.supports(content_type, file_name):
                return parser
        raise UnsupportedDocument(f"no parser for content_type={content_type!r} file={file_name!r}")
