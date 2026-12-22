"""Text-first PDF parser backed by PyMuPDF (P2.5).

This parser extracts embedded text only. It does not detect PDF table structure,
run OCR, or infer business fields. Scanned/image PDFs with no usable text raise
``NeedsOcrError`` so ingestion can land in an explicit controlled state instead
of creating an empty ready index.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import logging
from pathlib import Path
import re
import unicodedata
from typing import Any

import fitz

from app.domain.ingestion.parsers.base import NeedsOcrError, ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.pdf_layout_noise import (
    DeterministicPdfLayoutNoiseFilter,
    PdfLayoutNoiseFilter,
    PdfTextLine,
)

_PDF_TYPES = {"application/pdf"}
PDF_LOW_QUALITY_BLOCK_KIND = "pdf_text_low_quality"
_MIN_FONT_REPAIR_MAPPINGS = 2
_MIN_UNMAPPED_GLYPHS = 3
_MAX_UNMAPPED_GLYPH_RATIO = 0.05
_BODY_MARGIN_RATIO = 0.10
_MIN_BODY_RASTER_COVERAGE = 0.40
# Fangzheng/BookMaker Identity-H PDFs have been observed mapping Latin glyphs
# into this rare CJK animal-character band while retaining ASCII+1 glyph IDs.
_BROKEN_LATIN_CJK_START = 0x7280
_BROKEN_LATIN_CJK_END = 0x72FF
_SENTENCE_END = re.compile(r"[。！？!?]|(?<!\d)\.(?=\s|$)")
_NEW_SECTION = re.compile(
    r"^(?:\d+(?:[.、)）]|\s)|[（(][\d一二三四五六七八九十]+[）)]|第.{1,8}[章节条]|[A-Z])"
)
_CJK = re.compile(r"[\u3400-\u9fff]")

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PdfMixedPageText:
    """Native lines retained around the raster, with raw lines for OCR comparison."""

    raw: str
    before_image: str
    after_image: str


class PdfTextParser:
    def __init__(self, *, layout_noise_filter: PdfLayoutNoiseFilter | None = None) -> None:
        self._layout_noise_filter = layout_noise_filter

    def supports(self, content_type: str, file_name: str) -> bool:
        return content_type.lower() in _PDF_TYPES or file_name.lower().endswith(".pdf")

    def parse(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> ParsedDocument:
        parsed, ocr_pages, _ = self.read_pages(
            path,
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
        )
        if ocr_pages:
            raise NeedsOcrError("NEEDS_OCR: PDF 页面需要文字识别", pages=ocr_pages)
        return parsed

    def read_pages(
        self, path: str, *, file_id: str, file_name: str, content_type: str
    ) -> tuple[ParsedDocument, set[int], dict[int, PdfMixedPageText]]:
        ocr_pages: set[int] = set()
        mixed_image_tops: dict[int, float] = {}
        extracted_pages: list[tuple[list[PdfTextLine], bool]] = []
        with fitz.open(path) as document:
            for index, page in enumerate(document, start=1):
                lines, is_low_quality = _extract_page(page, page_number=index)
                # get_bboxlog uses unrotated page coordinates.
                page_rect = page.rect * page.derotation_matrix
                if is_low_quality:
                    ocr_pages.add(index)
                else:
                    paint = page.get_bboxlog()
                    if not lines and any(
                        kind != "ignore-text" and fitz.Rect(bounds).intersects(page_rect)
                        for kind, bounds in paint
                    ):
                        ocr_pages.add(index)
                    elif (
                        lines
                        and (image_top := _uncovered_body_image_top(page_rect, lines, paint))
                        is not None
                    ):
                        ocr_pages.add(index)
                        mixed_image_tops[index] = image_top
                extracted_pages.append((lines, is_low_quality))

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

        continuation_pages = (
            filtered_pages
            if isinstance(self._layout_noise_filter, DeterministicPdfLayoutNoiseFilter)
            else DeterministicPdfLayoutNoiseFilter().filter_pages(filtered_pages)
        )
        blocks: list[ParsedBlock] = []
        for index, (_, is_low_quality) in enumerate(extracted_pages, start=1):
            text = _join_page_lines(filtered_pages[index - 1])
            if not text:
                continue
            continuation = None
            if (
                not is_low_quality
                and index < len(extracted_pages)
                and not extracted_pages[index][1]
            ):
                continuation = _continuation_sentence(
                    continuation_pages[index - 1], continuation_pages[index]
                )
            blocks.append(
                ParsedBlock(
                    block_id=f"p{index}",
                    kind=(PDF_LOW_QUALITY_BLOCK_KIND if is_low_quality else "paragraph"),
                    text=text,
                    page=index,
                    source_span=f"page:{index}",
                    page_continuation=continuation,
                )
            )

        mixed_pages = {
            page: PdfMixedPageText(
                raw=_join_page_lines(raw_pages[page - 1]),
                before_image=_join_page_lines(
                    [line for line in filtered_pages[page - 1] if line.bbox[3] <= image_top]
                ),
                after_image=_join_page_lines(
                    [line for line in filtered_pages[page - 1] if line.bbox[3] > image_top]
                ),
            )
            for page, image_top in mixed_image_tops.items()
        }
        return (
            ParsedDocument(
                file_id=file_id,
                file_name=file_name or Path(path).name,
                content_type=content_type,
                blocks=blocks,
                tables=[],
            ),
            ocr_pages,
            mixed_pages,
        )


def _uncovered_body_image_top(
    page_rect: fitz.Rect,
    lines: list[PdfTextLine],
    paint: list[tuple[str, tuple[float, ...]]],
) -> float | None:
    margin = page_rect.height * _BODY_MARGIN_RATIO
    body = fitz.Rect(page_rect.x0, page_rect.y0 + margin, page_rect.x1, page_rect.y1 - margin)
    minimum_area = body.get_area() * _MIN_BODY_RASTER_COVERAGE
    line_centers = []
    for line in lines:
        x0, y0, x1, y1 = line.bbox
        line_centers.append(fitz.Point((x0 + x1) / 2, (y0 + y1) / 2))
    tops: list[float] = []
    for kind, bounds in paint:
        if kind != "fill-image":
            continue
        raster = fitz.Rect(bounds) & body
        if raster.is_empty or raster.get_area() < minimum_area:
            continue
        # A readable layer over the raster body already supplies evidence.
        if not any(center in raster for center in line_centers):
            tops.append(raster.y0)
    return min(tops, default=None)


def _continuation_sentence(previous: list[PdfTextLine], following: list[PdfTextLine]) -> str | None:
    if not previous or not following:
        return None
    tail, head = previous[-1], following[0]
    tail_text, head_text = tail.text.strip(), head.text.strip()
    if not tail_text or not head_text or _NEW_SECTION.match(head_text):
        return None
    # A filled line at the page foot and a wide, aligned line at the next head
    # support continuation without treating adjacent columns as one paragraph.
    if (
        min(tail.page_height, head.page_height, tail.page_width, head.page_width) <= 0
        or tail.bbox[3] < 0.82 * tail.page_height
        or head.bbox[1] > 0.18 * head.page_height
        or abs(tail.bbox[0] - head.bbox[0]) > 0.025 * tail.page_width
        or any(line.bbox[2] - line.bbox[0] < 0.43 * line.page_width for line in (tail, head))
        or _has_parallel_line(tail, previous)
        or _has_parallel_line(head, following)
    ):
        return None
    if tail_text.endswith(("。", "！", "？", "!", "?", ".")):
        return None
    leading = _join_page_lines(previous)
    sentence_ends = [match.end() for match in _SENTENCE_END.finditer(leading)]
    trailing = _join_page_lines(following)
    next_end = _SENTENCE_END.search(trailing)
    if next_end is None:
        return None
    last_end = sentence_ends[-1] if sentence_ends else 0
    left, right = leading[last_end:].strip(), trailing[: next_end.end()].strip()
    if not left or not right:
        return None
    separator = "" if _CJK.fullmatch(left[-1]) and _CJK.fullmatch(right[0]) else " "
    sentence = left + separator + right
    if sentence_ends:
        previous_start = sentence_ends[-2] if len(sentence_ends) > 1 else 0
        context = leading[previous_start:last_end].strip()
        if len(context) <= 160:
            sentence = context + "\n" + sentence
    return sentence


def _has_parallel_line(line: PdfTextLine, lines: list[PdfTextLine]) -> bool:
    x0, y0, x1, y1 = line.bbox
    return any(
        y0 < other.bbox[3] and other.bbox[1] < y1 and (other.bbox[2] < x0 or x1 < other.bbox[0])
        for other in lines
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
