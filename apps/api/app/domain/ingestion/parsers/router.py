"""Parser selection (P2 dispatch item 3).

Deterministic: pick the first registered parser whose `supports()` returns True.
Order matters — the hi_res whitelist parser is checked before the default PDF
parser so a whitelisted file escapes the default path. No content sniffing /
guessing here; selection is purely content-type + filename + the declared
whitelist."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import DocumentParser
from app.domain.ingestion.parsers.docx_parser import DocxParserReal
from app.domain.ingestion.parsers.pdf_parser import PdfTextParser
from app.domain.ingestion.parsers.text_parser import TextParser
from app.domain.ingestion.parsers.xlsx_parser import XlsxParser


class UnsupportedDocument(ValueError):
    """No registered parser handles this content type."""


class ParserRouter:
    def __init__(
        self, parsers: list[DocumentParser] | None = None, *, allow_csv: bool = False
    ) -> None:
        # Text-first default parsers only. Structured/OCR PDF parsers are future
        # opt-in paths until their parse() implementations exist.
        self._parsers = (
            parsers
            if parsers is not None
            else [
                XlsxParser(),
                DocxParserReal(),
                PdfTextParser(),
                TextParser(),
            ]
        )
        if allow_csv:
            from app.domain.ingestion.parsers.csv_parser import CsvParser

            self._parsers = [CsvParser(), *self._parsers]

    def select(self, content_type: str, file_name: str) -> DocumentParser:
        for parser in self._parsers:
            if parser.supports(content_type, file_name):
                return parser
        raise UnsupportedDocument(f"no parser for content_type={content_type!r} file={file_name!r}")
