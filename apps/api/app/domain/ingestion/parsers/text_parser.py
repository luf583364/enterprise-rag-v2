"""Plain text / Markdown parser for the text-first ingestion path."""

from __future__ import annotations

from pathlib import Path

from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument

_TEXT_TYPES = {"text/plain", "text/markdown", "text/x-markdown", "application/x-markdown"}
_TEXT_SUFFIXES = (".txt", ".md")


class TextParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        normalized_type = content_type.lower().split(";", 1)[0]
        return normalized_type in _TEXT_TYPES or file_name.lower().endswith(_TEXT_SUFFIXES)

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace").strip()
        blocks = (
            [ParsedBlock(block_id="b0", kind="paragraph", text=text, source_span="file")]
            if text
            else []
        )
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=blocks,
            tables=[],
        )
