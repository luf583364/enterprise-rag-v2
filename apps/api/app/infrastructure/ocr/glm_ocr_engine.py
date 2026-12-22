"""GLM-OCR adapter for demand-driven document enrichment.

The domain parser decides *whether* OCR is required.  This adapter only turns
the already-authorized file (or selected PDF pages) into the normalized
``OcrResult`` contract.  It never logs the API key or document payload.
"""

from __future__ import annotations

from app.infrastructure.llm.model_runtime_scope import require_legacy_model_access

import base64
import binascii
import json
import logging
import math
import re
from collections.abc import Callable, Iterator
from html import escape, unescape
from html.parser import HTMLParser
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.domain.ingestion.parsers.advanced import OcrPage, OcrResult, RawTable
from app.domain.ingestion.parsers.base import MergedRange, NeedsOcrError

_PDF_TYPES = {"application/pdf"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
_IMAGE_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_MAX_PROVIDER_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_PROVIDER_PAGES = 100
_PDF_RENDER_SCALE = 2.0
_PDF_RENDER_FALLBACK_SCALE = 1.0
_TABLE_LABELS = {"table"}
_IMAGE_PLACEHOLDER = re.compile(r"!\[\]\(page=\d+,\s*bbox=\[\s*\d+(?:\s*,\s*\d+){3}\s*\]\)")
_TEXT_LABELS = {
    "text",
    "title",
    "header",
    "footer",
    "formula",
    "figure_caption",
    "table_caption",
    # GLM-OCR's layout text/formula labels also carry recognized content.
    # Keeping only generic "text" silently drops fields on mixed-layout pages.
    "abstract",
    "algorithm",
    "content",
    "doc_title",
    "figure_title",
    "paragraph_title",
    "reference_content",
    "vertical_text",
    "vision_footnote",
    "seal",
    "formula_number",
    "display_formula",
    "inline_formula",
}

JsonTransport = Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]]
_logger = logging.getLogger(__name__)


class GlmOcrError(RuntimeError):
    """Safe OCR provider failure that never contains credentials or payloads."""


class GlmOcrEngine:
    name = "glm_ocr"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "glm-ocr",
        base_url: str = "https://open.bigmodel.cn/api/paas/v4/layout_parsing",
        timeout_seconds: float = 120,
        max_file_size_bytes: int = 50 * 1024 * 1024,
        transport: JsonTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("OCR_API_KEY is required for glm_ocr")
        self._api_key = api_key.strip()
        self._model = model.strip() or "glm-ocr"
        self._base_url = base_url.strip()
        self._timeout_seconds = timeout_seconds
        self._max_file_size_bytes = max_file_size_bytes
        self._transport = transport or _post_json

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        del lang  # GLM-OCR performs multilingual recognition automatically.
        file_path = Path(path)
        _validate_input(
            file_path,
            content_type=content_type,
            max_file_size_bytes=self._max_file_size_bytes,
        )

        recognized: list[OcrPage] = []
        for page_number, provider_input in _provider_inputs(
            file_path,
            content_type=content_type,
            pages=pages,
        ):
            payload: dict[str, Any] = {
                "model": self._model,
                "file": provider_input,
                "return_crop_images": False,
                "need_layout_visualization": False,
            }
            response = self._transport(
                self._base_url,
                {
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                payload,
                self._timeout_seconds,
            )
            recognized.extend(
                _normalize_response(
                    response,
                    requested_start_page=page_number,
                    source_image=provider_input,
                )
            )

        by_page: dict[int, OcrPage] = {}
        for page in recognized:
            existing = by_page.get(page.page)
            if existing is None:
                by_page[page.page] = page
                continue
            combined_text = "\n".join(
                text for text in (existing.text.strip(), page.text.strip()) if text
            )
            by_page[page.page] = OcrPage(
                page=page.page,
                text=combined_text,
                tables=[*existing.tables, *page.tables],
            )
        return OcrResult(pages=[by_page[key] for key in sorted(by_page)])


def _validate_input(path: Path, *, content_type: str, max_file_size_bytes: int) -> None:
    if not path.is_file():
        raise GlmOcrError("OCR input file does not exist")
    suffix = path.suffix.lower()
    is_supported = content_type.lower() in _PDF_TYPES or suffix == ".pdf"
    is_supported = is_supported or content_type.lower().startswith("image/")
    is_supported = is_supported or suffix in _IMAGE_EXTS
    if not is_supported:
        raise GlmOcrError("GLM-OCR supports PDF, JPG and PNG inputs only")
    if path.stat().st_size > max_file_size_bytes:
        raise GlmOcrError("OCR input exceeds the configured file-size limit")


def _is_pdf(path: Path, content_type: str) -> bool:
    return content_type.lower() in _PDF_TYPES or path.suffix.lower() == ".pdf"


def _provider_inputs(
    path: Path,
    *,
    content_type: str,
    pages: set[int] | None,
) -> Iterator[tuple[int, str]]:
    """Yield provider-recognizable data URIs while preserving source page IDs.

    The GLM-OCR MaaS endpoint accepts remote URLs and image data URIs.  Its
    direct local PDF/base64 form is rejected with provider error 1214, so PDF
    files are deliberately rendered page-by-page.  This also keeps mixed PDFs
    demand-driven: only pages selected by the text-first quality gate leave the
    process.
    """

    if not _is_pdf(path, content_type):
        image_bytes = path.read_bytes()
        if len(image_bytes) > _MAX_PROVIDER_IMAGE_BYTES:
            raise GlmOcrError("OCR image exceeds the provider 10 MB limit")
        mime_type = _IMAGE_MIME_BY_EXT.get(path.suffix.lower())
        if mime_type is None:
            raise GlmOcrError("GLM-OCR supports JPG and PNG image inputs only")
        yield 1, _data_uri(image_bytes, mime_type=mime_type)
        return

    fitz = import_module("fitz")
    try:
        with fitz.open(path) as document:
            requested_pages = _validated_pdf_pages(
                page_count=document.page_count,
                pages=pages,
            )
            for page_number in requested_pages:
                page = document.load_page(page_number - 1)
                png_bytes = _render_page_png(
                    page,
                    fitz=fitz,
                    scale=_PDF_RENDER_SCALE,
                )
                if len(png_bytes) > _MAX_PROVIDER_IMAGE_BYTES:
                    png_bytes = _render_page_png(
                        page,
                        fitz=fitz,
                        scale=_PDF_RENDER_FALLBACK_SCALE,
                    )
                if len(png_bytes) > _MAX_PROVIDER_IMAGE_BYTES:
                    raise GlmOcrError(
                        f"OCR-rendered page {page_number} exceeds the provider 10 MB limit"
                    )
                yield page_number, _data_uri(png_bytes, mime_type="image/png")
    except GlmOcrError:
        raise
    except Exception as exc:
        raise GlmOcrError("OCR could not render the PDF safely") from exc


def _validated_pdf_pages(
    *,
    page_count: int,
    pages: set[int] | None,
) -> list[int]:
    requested = list(range(1, page_count + 1)) if pages is None else sorted(pages)
    if not requested:
        return []
    if len(requested) > _MAX_PROVIDER_PAGES:
        raise GlmOcrError("OCR request exceeds the provider 100-page limit")
    if requested[0] < 1 or requested[-1] > page_count:
        raise GlmOcrError("OCR requested a PDF page outside the document")
    return requested


def _render_page_png(page: Any, *, fitz: Any, scale: float) -> bytes:
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return bytes(pixmap.tobytes("png"))


def _data_uri(data: bytes, *, mime_type: str) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    require_legacy_model_access()
    try:
        with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
            parsed = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = _safe_http_error_detail(exc)
        suffix = f": {detail}" if detail else ""
        raise GlmOcrError(f"GLM-OCR request failed with HTTP {exc.code}{suffix}") from exc
    except (URLError, TimeoutError) as exc:
        raise GlmOcrError("GLM-OCR request failed or timed out") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GlmOcrError("GLM-OCR returned an invalid JSON response") from exc
    if not isinstance(parsed, dict):
        raise GlmOcrError("GLM-OCR returned an unexpected response shape")
    return parsed


def _safe_http_error_detail(exc: HTTPError) -> str:
    """Return a short provider code/message without leaking request material."""

    try:
        raw_body = exc.read(4096)
        parsed = json.loads(raw_body.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ""
    error = parsed.get("error") if isinstance(parsed, dict) else None
    if not isinstance(error, dict):
        return ""
    code = " ".join(str(error.get("code") or "").split())[:32]
    message = " ".join(str(error.get("message") or "").split())[:240]
    if code and message:
        return f"provider code {code} - {message}"
    if code:
        return f"provider code {code}"
    return message


def _normalize_response(
    response: dict[str, Any], *, requested_start_page: int | None, source_image: str | None = None
) -> list[OcrPage]:
    layouts = response.get("layout_details")
    markdown = response.get("md_results")
    markdown_pages = _as_string_list(markdown)
    page_layouts = _as_page_layouts(layouts)
    page_count = max(len(page_layouts), len(markdown_pages), 1)
    base_page = requested_start_page or 1
    pages: list[OcrPage] = []

    for offset in range(page_count):
        elements = page_layouts[offset] if offset < len(page_layouts) else []
        text_parts: list[str] = []
        tables: list[RawTable] = []
        structured_html: list[str] = []
        for element_index, element in enumerate(elements):
            label = str(element.get("label") or element.get("type") or "").strip().lower()
            content = str(
                element.get("content") or element.get("text") or element.get("markdown") or ""
            ).strip()
            if not content:
                continue
            if label in _TABLE_LABELS or "<table" in content.lower():
                try:
                    matrix, merged = _html_table_to_matrix(content)
                except GlmOcrError as exc:
                    recovered = _recover_extra_empty_cells(
                        content,
                        element,
                        source_image if page_count == 1 else None,
                    )
                    if recovered is None:
                        _logger.warning(
                            "OCR_TABLE_GRID_INCONSISTENT page=%s table_index=%s",
                            base_page + offset,
                            element_index,
                        )
                        raise NeedsOcrError(
                            "NEEDS_OCR: OCR_TABLE_GRID_INCONSISTENT，表格列结构未确认，请核对原页",
                            pages={base_page + offset},
                        ) from exc
                    matrix, merged, repaired_rows = recovered
                    _logger.info(
                        "ocr_table_empty_cells_realigned",
                        extra={
                            "page": base_page + offset,
                            "table_index": element_index,
                            "repaired_rows": repaired_rows,
                            "method": "source_ruled_grid",
                        },
                    )
                if matrix:
                    structured_html.append(content)
                    tables.append(
                        RawTable(
                            page=base_page + offset,
                            caption=_adjacent_table_caption(elements, element_index),
                            raw_matrix=matrix,
                            merged_ranges=merged,
                        )
                    )
                continue
            if label in _TEXT_LABELS or not label:
                text_parts.append(content)

        if not text_parts and offset < len(markdown_pages):
            # Provider image coordinates are not recognized document text.
            fallback = _IMAGE_PLACEHOLDER.sub("", markdown_pages[offset])
            for table_html in structured_html:
                fallback = fallback.replace(table_html, "")
            text_parts.append(fallback.strip())
        pages.append(
            OcrPage(
                page=base_page + offset,
                text="\n".join(part for part in text_parts if part).strip(),
                tables=tables,
            )
        )
    return pages


def _adjacent_table_caption(elements: list[dict[str, Any]], index: int) -> str | None:
    if index == 0:
        return None
    previous, table = elements[index - 1], elements[index]
    label = str(
        previous.get("native_label") or previous.get("label") or previous.get("type") or ""
    ).lower()
    text = unescape(
        re.sub(r"<[^>]*>", " ", str(previous.get("content") or previous.get("text") or ""))
    )
    text = " ".join(text.split()).strip("#* ")
    if not text or label not in {"table_caption", "table_title", "figure_title", "figure_caption"}:
        return None
    explicit = label in {"table_caption", "table_title"}
    if not explicit and not re.match(r"^(?:表\s*\d|Table\s+\d)", text, re.IGNORECASE):
        return None
    # A figure title alone is ambiguous; require adjacent, vertically stacked boxes.
    boxes = [previous.get("bbox_2d"), table.get("bbox_2d")]
    if boxes == [None, None]:
        return text if explicit else None
    if not all(
        isinstance(box, list)
        and len(box) == 4
        and all(isinstance(v, (int, float)) and math.isfinite(v) for v in box)
        for box in boxes
    ):
        return None
    a, b = boxes
    if a[2] <= a[0] or a[3] <= a[1] or b[2] <= b[0] or b[3] <= b[1]:
        return None
    overlap = min(a[2], b[2]) - max(a[0], b[0])
    if overlap < min(a[2] - a[0], b[2] - b[0]) / 2 or not 0 <= b[1] - a[3] <= 2 * (a[3] - a[1]):
        return None
    return text


def _as_string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item or "") for item in value]
    return []


def _as_page_layouts(value: Any) -> list[list[dict[str, Any]]]:
    if not isinstance(value, list) or not value:
        return []
    if all(isinstance(item, dict) for item in value):
        return [[item for item in value if isinstance(item, dict)]]
    pages: list[list[dict[str, Any]]] = []
    for item in value:
        if isinstance(item, list):
            pages.append([element for element in item if isinstance(element, dict)])
        elif isinstance(item, dict):
            elements = item.get("layout_details") or item.get("elements") or []
            pages.append(
                [element for element in elements if isinstance(element, dict)]
                if isinstance(elements, list)
                else []
            )
        else:
            pages.append([])
    return pages


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[tuple[str, int, int]]] = []
        self._row: list[tuple[str, int, int]] | None = None
        self._cell_parts: list[str] | None = None
        self._rowspan = 1
        self._colspan = 1
        self._scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            values = {key.lower(): value for key, value in attrs}
            self._cell_parts = []
            self._scripts = []
            self._rowspan = _positive_int(values.get("rowspan"))
            self._colspan = _positive_int(values.get("colspan"))
        elif tag == "br" and self._cell_parts is not None:
            self._cell_parts.append("\n")
        elif tag in {"sub", "sup"} and self._cell_parts is not None:
            self._scripts.append(tag)
            self._cell_parts.append("_{" if tag == "sub" else "^{")

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self._row is not None and self._cell_parts is not None:
            if self._scripts:
                raise GlmOcrError("OCR_TABLE_GRID_INCONSISTENT")
            text = " ".join("".join(self._cell_parts).split())
            self._row.append((text, self._rowspan, self._colspan))
            self._cell_parts = None
        elif tag in {"sub", "sup"} and self._cell_parts is not None:
            if not self._scripts or self._scripts.pop() != tag:
                raise GlmOcrError("OCR_TABLE_GRID_INCONSISTENT")
            self._cell_parts.append("}")
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def _positive_int(value: str | None) -> int:
    try:
        return max(1, int(value or "1"))
    except ValueError:
        return 1


def _recover_extra_empty_cells(
    html: str,
    element: dict[str, Any],
    source_image: str | None,
) -> tuple[list[list[str]], list[MergedRange], list[int]] | None:
    if not isinstance(source_image, str) or not source_image.startswith(
        ("data:image/png;base64,", "data:image/jpeg;base64,")
    ):
        return None
    parser = _TableParser()
    parser.feed(html)
    if not parser.rows or not parser.rows[0]:
        return None
    columns = sum(span for _, _, span in parser.rows[0])
    header_count = max(span for _, span, _ in parser.rows[0])
    body = parser.rows[header_count:]
    # Only surplus empty cells are recoverable; missing text and body merges are not.
    if (
        not body
        or any(len(row) < columns for row in body)
        or sum(len(row) == columns for row in body) < 2
        or not any(len(row) > columns for row in body)
        or any(rs != 1 or cs != 1 for row in body for _, rs, cs in row)
    ):
        return None
    size = (element.get("width"), element.get("height"))
    if not all(type(v) is int and v > 0 for v in size):
        return None
    box = element.get("bbox_2d")
    if not isinstance(box, list):
        return None
    try:
        image = base64.b64decode(source_image.split(",", 1)[1], validate=True)
    except (ValueError, binascii.Error):
        return None
    from app.infrastructure.ocr.ruled_table_alignment import ruled_body_occupancy

    occupied = ruled_body_occupancy(
        image,
        image_size=size,
        box=box,
        columns=columns,
        body_rows=len(body),
    )
    if occupied is None:
        return None
    repaired_rows = []
    repaired = parser.rows[:header_count]
    for row_index, (row, flags) in enumerate(zip(body, occupied), start=header_count):
        before = [bool(text.strip()) for text, _, _ in row]
        if len(row) == columns:
            if before != flags:
                return None
            repaired.append(row)
            continue
        # Prove the new positions can be obtained solely by deleting empty cells.
        remaining = iter(before)
        for flag in flags:
            for original in remaining:
                if original == flag:
                    break
                if original:
                    return None
            else:
                return None
        if any(remaining):
            return None
        values = iter(text for text, _, _ in row if text.strip())
        repaired.append([(next(values) if flag else "", 1, 1) for flag in flags])
        repaired_rows.append(row_index)
    rebuilt = (
        "<table>"
        + "".join(
            "<tr>"
            + "".join(
                f'<td rowspan="{rs}" colspan="{cs}">{escape(text)}</td>' for text, rs, cs in row
            )
            + "</tr>"
            for row in repaired
        )
        + "</table>"
    )
    try:
        matrix, merged = _html_table_to_matrix(rebuilt)
    except GlmOcrError:
        return None
    return matrix, merged, repaired_rows


def _html_table_to_matrix(html: str) -> tuple[list[list[str]], list[MergedRange]]:
    parser = _TableParser()
    parser.feed(html)
    if not parser.rows:
        return [], []

    grid: list[list[str | None]] = []
    merged: list[MergedRange] = []
    occupied: dict[tuple[int, int], str] = {}
    for row_index, row in enumerate(parser.rows):
        while len(grid) <= row_index:
            grid.append([])
        col_index = 0
        for text, rowspan, colspan in row:
            while (row_index, col_index) in occupied:
                col_index += 1
            for row_offset in range(rowspan):
                target_row = row_index + row_offset
                while len(grid) <= target_row:
                    grid.append([])
                for col_offset in range(colspan):
                    target_col = col_index + col_offset
                    if (target_row, target_col) in occupied:
                        raise GlmOcrError("OCR_TABLE_GRID_INCONSISTENT")
                    occupied[(target_row, target_col)] = text
            if rowspan > 1 or colspan > 1:
                merged.append(
                    MergedRange(
                        row_start=row_index,
                        row_end=row_index + rowspan - 1,
                        col_start=col_index,
                        col_end=col_index + colspan - 1,
                    )
                )
            col_index += colspan

    max_col = max((column for _, column in occupied), default=-1)
    # Missing cells are not empty cells. Padding a ragged OCR row invents alignment.
    if len(grid) != len(parser.rows) or any(
        (row, column) not in occupied for row in range(len(grid)) for column in range(max_col + 1)
    ):
        raise GlmOcrError("OCR_TABLE_GRID_INCONSISTENT")
    matrix = [
        [occupied.get((row, column), "") for column in range(max_col + 1)]
        for row in range(len(grid))
    ]
    return matrix, merged
