"""GLM-OCR adapter for demand-driven document enrichment.

The domain parser decides *whether* OCR is required.  This adapter only turns
the already-authorized file (or selected PDF pages) into the normalized
``OcrResult`` contract.  It never logs the API key or document payload.
"""

from __future__ import annotations

from app.infrastructure.llm.model_runtime_scope import require_legacy_model_access

import base64
import json
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.domain.ingestion.parsers.advanced import OcrPage, OcrResult, RawTable
from app.domain.ingestion.parsers.base import MergedRange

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
            recognized.extend(_normalize_response(response, requested_start_page=page_number))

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
    response: dict[str, Any], *, requested_start_page: int | None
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
        for element in elements:
            label = str(element.get("label") or element.get("type") or "").strip().lower()
            content = str(
                element.get("content") or element.get("text") or element.get("markdown") or ""
            ).strip()
            if not content:
                continue
            if label in _TABLE_LABELS or "<table" in content.lower():
                matrix, merged = _html_table_to_matrix(content)
                if matrix:
                    tables.append(
                        RawTable(
                            page=base_page + offset,
                            raw_matrix=matrix,
                            merged_ranges=merged,
                        )
                    )
                continue
            if label in _TEXT_LABELS or not label:
                text_parts.append(content)

        if not text_parts and offset < len(markdown_pages):
            text_parts.append(markdown_pages[offset])
        pages.append(
            OcrPage(
                page=base_page + offset,
                text="\n".join(part for part in text_parts if part).strip(),
                tables=tables,
            )
        )
    return pages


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

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            values = {key.lower(): value for key, value in attrs}
            self._cell_parts = []
            self._rowspan = _positive_int(values.get("rowspan"))
            self._colspan = _positive_int(values.get("colspan"))
        elif tag == "br" and self._cell_parts is not None:
            self._cell_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"td", "th"} and self._row is not None and self._cell_parts is not None:
            text = " ".join("".join(self._cell_parts).split())
            self._row.append((text, self._rowspan, self._colspan))
            self._cell_parts = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def _positive_int(value: str | None) -> int:
    try:
        return max(1, int(value or "1"))
    except ValueError:
        return 1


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
    matrix = [
        [occupied.get((row, column), "") for column in range(max_col + 1)]
        for row in range(len(grid))
    ]
    return matrix, merged
