"""Text-first PDF parser backed by PyMuPDF (P2.5).

This parser extracts embedded text only. It does not detect PDF table structure,
run OCR, or infer business fields. Scanned/image PDFs with no usable text raise
``NeedsOcrError`` so ingestion can land in an explicit controlled state instead
of creating an empty ready index.
"""

from __future__ import annotations

from collections import defaultdict
import logging
from pathlib import Path
import unicodedata
from typing import Any

import fitz

from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.pdf_layout_noise import PdfLayoutNoiseFilter, PdfTextLine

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

logger = logging.getLogger(__name__)


class PdfTextParser:
    def __init__(self, *, layout_noise_filter: PdfLayoutNoiseFilter | None = None) -> None:
        self._layout_noise_filter = layout_noise_filter

    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type.lower() in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        with fitz.open(path) as document:
            extracted_pages = [
                _extract_page(page, page_number=index)
                for index, page in enumerate(document, start=1)
            ]

        raw_pages = [lines for lines, _ in extracted_pages]
        filtered_pages = (
            self._layout_noise_filter.filter_pages(raw_pages)
            if self._layout_noise_filter is not None
            else raw_pages
        )
        removed_line_count = sum(map(len, raw_pages)) - sum(map(len, filtered_pages))
        if removed_line_count:
            logger.info(
                "pdf layout-noise filter removed %s margin lines across %s pages for file_id=%s",
                removed_line_count,
                len(raw_pages),
                file_id,
            )
        if any(raw_pages) and not any(filtered_pages):
            logger.warning(
                "pdf layout-noise filter removed all text; preserving raw text for file_id=%s",
                file_id,
            )
            filtered_pages = raw_pages

        blocks: list[ParsedBlock] = []
        total_text = ""
        usable_text = ""
        for index, (page_lines, is_low_quality) in enumerate(extracted_pages, start=1):
            raw_text = _join_page_lines(page_lines)
            text = _join_page_lines(filtered_pages[index - 1])
            total_text += raw_text
            if not is_low_quality:
                usable_text += raw_text
            if not text:
                continue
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
    lines, is_low_quality = _extract_page(page, page_number=1)
    return _join_page_lines(lines), is_low_quality


def _extract_page(page: Any, *, page_number: int) -> tuple[list[PdfTextLine], bool]:
    traces = page.get_texttrace()
    return (
        _extract_page_lines(page, page_number=page_number, traces=traces),
        _has_unmapped_glyphs(traces),
    )


def _extract_page_lines(
    page: Any,
    *,
    page_number: int,
    traces: list[dict[str, Any]] | None = None,
) -> list[PdfTextLine]:
    traces = page.get_texttrace() if traces is None else traces
    repairs = _font_ascii_repairs(traces)
    text_dict = page.get_text("dict", sort=True)
    page_width, page_height = _page_size(page, text_dict)
    lines: list[PdfTextLine] = []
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
                lines.append(
                    PdfTextLine(
                        text=_normalize_page_text(line_text),
                        page=page_number,
                        bbox=_line_bbox(line, spans),
                        page_width=page_width,
                        page_height=page_height,
                    )
                )
    return lines


def _join_page_lines(lines: list[PdfTextLine]) -> str:
    return _normalize_page_text("\n".join(line.text for line in lines))


def _page_size(page: Any, text_dict: dict[str, Any]) -> tuple[float, float]:
    rect = getattr(page, "rect", None)
    if rect is not None:
        return float(rect.width), float(rect.height)
    width = float(text_dict.get("width") or 1.0)
    height = float(text_dict.get("height") or 1.0)
    return width, height


def _line_bbox(
    line: dict[str, Any], spans: list[dict[str, Any]]
) -> tuple[float, float, float, float]:
    raw_bbox = line.get("bbox")
    if raw_bbox is None:
        span_boxes = [span.get("bbox") for span in spans if span.get("bbox") is not None]
        if span_boxes:
            raw_bbox = (
                min(box[0] for box in span_boxes),
                min(box[1] for box in span_boxes),
                max(box[2] for box in span_boxes),
                max(box[3] for box in span_boxes),
            )
    if raw_bbox is None:
        return (0.0, 0.0, 0.0, 0.0)
    return tuple(float(value) for value in raw_bbox)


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
