"""RapidOCR-backed scanned PDF / image OCR (TM-3).

The engine converts OCR tokens into page text and physically supported raw table
matrices. It does not infer business columns; noisy/low-confidence
tables still go through TM-1's alias dictionary and confidence gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from io import BytesIO
from math import ceil, floor
from pathlib import Path
from statistics import median
from typing import Any

from PIL import Image

from app.domain.ingestion.parsers.advanced import OcrPage, OcrResult, RawTable
from app.domain.network_policy.contracts import MAX_OCR_IMAGE_PIXELS
from app.infrastructure.ocr.ruled_table_alignment import _lines, ruled_body_occupancy

_PDF_TYPES = {"application/pdf"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
_MIN_TABLE_ROWS = 2
_MIN_TABLE_COLS = 2


@dataclass(frozen=True)
class _OcrToken:
    text: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    score: float | None = None

    @property
    def y_center(self) -> float:
        return (self.y_min + self.y_max) / 2

    @property
    def height(self) -> float:
        return max(1.0, self.y_max - self.y_min)


class RapidOcrEngine:
    name = "rapidocr"

    def __init__(self, *, lang: str = "ch", dpi: int = 300, ocr: Any | None = None) -> None:
        self._lang = lang
        self._dpi = dpi
        if ocr is None:
            rapidocr = import_module("rapidocr_onnxruntime")
            ocr = rapidocr.RapidOCR()
        self._ocr = ocr

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        effective_lang = lang or self._lang
        del effective_lang  # RapidOCR model language is selected by installed model/config.
        if _is_pdf(path, content_type):
            return OcrResult(pages=self._recognize_pdf(path, pages=pages))
        return OcrResult(pages=[self._recognize_image(path, page_number=1)])

    def _recognize_pdf(self, path: str, *, pages: set[int] | None = None) -> list[OcrPage]:
        fitz = import_module("fitz")
        zoom = self._dpi / 72
        ocr_pages: list[OcrPage] = []
        with fitz.open(path) as document:
            for index, page in enumerate(document, start=1):
                if pages is not None and index not in pages:
                    continue
                pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                ocr_pages.append(self._recognize_image(_pixmap_to_array(pixmap), page_number=index))
        return ocr_pages

    def _recognize_image(self, image: Any, *, page_number: int) -> OcrPage:
        tokens = _normalize_ocr_output(self._ocr(image))
        lines = _group_lines(tokens)
        text = "\n".join(" ".join(token.text for token in line) for line in lines)
        tables = _tables_from_lines(lines, image=image, page_number=page_number)
        return OcrPage(page=page_number, text=text, tables=tables)


def _is_pdf(path: str, content_type: str) -> bool:
    return content_type.lower() in _PDF_TYPES or Path(path).suffix.lower() == ".pdf"


def _pixmap_to_array(pixmap):
    numpy = import_module("numpy")
    channels = pixmap.n
    rgb = numpy.frombuffer(pixmap.samples, dtype=numpy.uint8).reshape(
        pixmap.height, pixmap.width, channels
    )
    # PyMuPDF renders RGB; RapidOCR interprets array inputs as OpenCV BGR.
    return rgb[:, :, ::-1].copy()


def _normalize_ocr_output(raw: Any) -> list[_OcrToken]:
    items = raw[0] if isinstance(raw, tuple) else raw
    if not items:
        return []
    tokens: list[_OcrToken] = []
    for item in items:
        token = _token_from_item(item)
        if token is not None:
            tokens.append(token)
    return tokens


def _token_from_item(item: Any) -> _OcrToken | None:
    if isinstance(item, dict):
        text = str(item.get("text") or item.get("rec_text") or "").strip()
        box = item.get("box") or item.get("dt_boxes") or item.get("points")
        score = item.get("score") or item.get("rec_score")
    elif isinstance(item, (list, tuple)) and len(item) >= 2:
        box = item[0]
        text = str(item[1] or "").strip()
        score = item[2] if len(item) >= 3 else None
    else:
        return None
    if not text or box is None:
        return None
    x_min, y_min, x_max, y_max = _box_bounds(box)
    return _OcrToken(
        text=text,
        x_min=x_min,
        y_min=y_min,
        x_max=x_max,
        y_max=y_max,
        score=float(score) if isinstance(score, int | float) else None,
    )


def _box_bounds(box: Any) -> tuple[float, float, float, float]:
    points = []
    for point in box:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            points.append((float(point[0]), float(point[1])))
    if not points:
        return 0.0, 0.0, 0.0, 0.0
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return min(xs), min(ys), max(xs), max(ys)


def _group_lines(tokens: list[_OcrToken]) -> list[list[_OcrToken]]:
    if not tokens:
        return []
    threshold = max(8.0, median(token.height for token in tokens) * 0.8)
    lines: list[list[_OcrToken]] = []
    for token in sorted(tokens, key=lambda item: (item.y_center, item.x_min)):
        if not lines or abs(_line_y_center(lines[-1]) - token.y_center) > threshold:
            lines.append([token])
        else:
            lines[-1].append(token)
    return [sorted(line, key=lambda item: item.x_min) for line in lines]


def _line_y_center(line: list[_OcrToken]) -> float:
    return sum(token.y_center for token in line) / len(line)


def _tables_from_lines(
    lines: list[list[_OcrToken]], *, image: Any, page_number: int
) -> list[RawTable]:
    tables: list[RawTable] = []
    current: list[list[_OcrToken]] = []
    for line in lines:
        if len(line) >= _MIN_TABLE_COLS:
            current.append(line)
            continue
        _flush_table(tables, current, image, page_number)
        current = []
    _flush_table(tables, current, image, page_number)
    return tables


def _flush_table(
    tables: list[RawTable], rows: list[list[_OcrToken]], image: Any, page_number: int
) -> None:
    if len(rows) < _MIN_TABLE_ROWS or len({len(row) for row in rows}) != 1:
        return
    # shortcut: only fully ruled, unmerged grids are inferred; ambiguous layouts
    # retain OCR text until a calibrated structure recognizer is available.
    if not _has_matching_grid(rows, image):
        return
    tables.append(RawTable(page=page_number, raw_matrix=[[t.text for t in row] for row in rows]))


def _has_matching_grid(rows: list[list[_OcrToken]], image: Any) -> bool:
    tokens = [token for row in rows for token in row]
    x_margin = max(b.x_min - a.x_min for row in rows for a, b in zip(row, row[1:]))
    y_margin = median(_line_y_center(b) - _line_y_center(a) for a, b in zip(rows, rows[1:]))
    try:
        source = (
            Image.open(image)
            if isinstance(image, (str, Path))
            else Image.fromarray(image[:, :, ::-1])
        )
        with source:
            if not 0 < source.width * source.height <= MAX_OCR_IMAGE_PIXELS:
                return False
            left = max(0, floor(min(t.x_min for t in tokens) - x_margin))
            top = max(0, floor(min(t.y_min for t in tokens) - y_margin))
            crop = source.crop(
                (
                    left,
                    top,
                    min(source.width, ceil(max(t.x_max for t in tokens) + x_margin)),
                    min(source.height, ceil(max(t.y_max for t in tokens) + y_margin)),
                )
            )
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    ink = crop.convert("L").point(lambda p: 255 if p < 210 else 0)
    xs = _lines(ink.resize((ink.width, 1), Image.Resampling.BOX), 0.6)
    ys = _lines(ink.resize((1, ink.height), Image.Resampling.BOX), 0.6)
    if len(xs) != len(rows[0]) + 1 or len(ys) != len(rows) + 1:
        return False
    for r, row in enumerate(rows):
        for c, token in enumerate(row):
            if not (
                xs[c] < token.x_min - left < token.x_max - left < xs[c + 1]
                and ys[r] < token.y_min - top < token.y_max - top < ys[r + 1]
            ):
                return False
    encoded = BytesIO()
    crop.save(encoded, format="PNG")
    return (
        ruled_body_occupancy(
            encoded.getvalue(),
            image_size=crop.size,
            box=[xs[0], ys[0], xs[-1] + 1, ys[-1] + 1],
            columns=len(rows[0]),
            body_rows=len(rows) - 1,
        )
        is not None
    )
