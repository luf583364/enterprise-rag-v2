"""Text-first PDF parser backed by PyMuPDF (P2.5).

This parser extracts embedded text only. It does not detect PDF table structure,
run OCR, or infer business fields. Scanned/image PDFs with no usable text raise
``NeedsOcrError`` so ingestion can land in an explicit controlled state instead
of creating an empty ready index.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import unicodedata
from typing import Any

import fitz

from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument

_PDF_TYPES = {"application/pdf"}
MIN_USABLE_PDF_TEXT_CHARS = 20
PDF_LOW_QUALITY_BLOCK_KIND = "pdf_text_low_quality"
_MIN_FONT_REPAIR_MAPPINGS = 2
_MIN_UNMAPPED_GLYPHS = 3
_MAX_UNMAPPED_GLYPH_RATIO = 0.05
# Fangzheng/BookMaker Identity-H PDFs have been observed mapping Latin glyphs
# into this rare CJK animal-character band while retaining ASCII+1 glyph IDs.
_BROKEN_LATIN_CJK_START = 0x7280
_BROKEN_LATIN_CJK_END = 0x72FF


class PdfTextParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type.lower() in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        blocks: list[ParsedBlock] = []
        total_text = ""
        usable_text = ""

        with fitz.open(path) as document:
            for index, page in enumerate(document, start=1):
                text, is_low_quality = _extract_page_text(page)
                if not text:
                    continue
                total_text += text
                if not is_low_quality:
                    usable_text += text
                blocks.append(
                    ParsedBlock(
                        block_id=f"p{index}",
                        kind=(PDF_LOW_QUALITY_BLOCK_KIND if is_low_quality else "paragraph"),
                        text=text,
                        page=index,
                        source_span=f"page:{index}",
                    )
                )

        if (
            len(total_text.strip()) < MIN_USABLE_PDF_TEXT_CHARS
            or len(usable_text.strip()) < MIN_USABLE_PDF_TEXT_CHARS
        ):
            raise NeedsOcrError(
                "NEEDS_OCR: no reliable embedded text extracted; "
                "the PDF may be scanned, image-based, or have a broken font map"
            )

        return ParsedDocument(
            file_id=file_id,
            file_name=file_name or Path(path).name,
            content_type=content_type,
            blocks=blocks,
            tables=[],
        )


def _extract_page_text(page: Any) -> tuple[str, bool]:
    """Extract one page and repair Identity-H fonts with broken ToUnicode maps.

    Some Chinese publishing tools embed Latin glyphs under unrelated CJK
    codepoints. PyMuPDF's text trace still exposes the real glyph ID; for these
    fonts the Latin codepoint is deterministically ``glyph_id - 1``. Repairs
    are scoped to a font only after at least two distinct mappings agree, so a
    legitimate CJK glyph cannot trigger a page-wide replacement.
    """
    traces = page.get_texttrace()
    repairs = _font_ascii_repairs(traces)
    text_dict = page.get_text("dict", sort=True)
    lines: list[str] = []
    for block in text_dict.get("blocks", []):
        block_lines = block.get("lines")
        if not block_lines:
            continue
        for line in block_lines:
            spans = line.get("spans", [])
            line_text = "".join(
                _repair_span_text(str(span.get("text", "")), repairs.get(span.get("font"), {}))
                for span in spans
            )
            if line_text.strip():
                lines.append(line_text)

    normalized = _normalize_page_text("\n".join(lines))
    return normalized, _has_unmapped_glyphs(traces)


def _font_ascii_repairs(traces: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    candidates: dict[str, dict[str, str]] = defaultdict(dict)
    for span in traces:
        font = str(span.get("font", ""))
        for char_info in span.get("chars", []):
            codepoint, glyph_id = int(char_info[0]), int(char_info[1])
            replacement_codepoint = glyph_id - 1
            if not _is_misencoded_ascii_letter(codepoint, replacement_codepoint):
                continue
            candidates[font][chr(codepoint)] = chr(replacement_codepoint)
    return {
        font: mapping
        for font, mapping in candidates.items()
        if len(mapping) >= _MIN_FONT_REPAIR_MAPPINGS
    }


def _is_misencoded_ascii_letter(codepoint: int, replacement_codepoint: int) -> bool:
    replacement = chr(replacement_codepoint) if 0 <= replacement_codepoint <= 0x7F else ""
    return (
        _BROKEN_LATIN_CJK_START <= codepoint <= _BROKEN_LATIN_CJK_END
        and replacement.isascii()
        and replacement.isalpha()
    )


def _repair_span_text(text: str, repairs: dict[str, str]) -> str:
    if not repairs:
        return text
    return "".join(repairs.get(char, char) for char in text)


def _has_unmapped_glyphs(traces: list[dict[str, Any]]) -> bool:
    codepoints = [int(char_info[0]) for span in traces for char_info in span.get("chars", [])]
    if not codepoints:
        return False
    unmapped = sum(codepoint == 0xFFFD for codepoint in codepoints)
    return (
        unmapped >= _MIN_UNMAPPED_GLYPHS and unmapped / len(codepoints) >= _MAX_UNMAPPED_GLYPH_RATIO
    )


def _normalize_page_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.replace("\xa0", " "))
    text = "".join(" " if unicodedata.category(char) == "Co" else char for char in text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
