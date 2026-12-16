"""Published GLM layout parsing over authorized source bytes and selected pages.

Binary input is delivered to an explicit authorization callback. It is never
disguised as prompt text or assigned a made-up text-token count.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BytesIO
from itertools import groupby, islice
from pathlib import Path

from app.domain.ingestion.parsers.advanced import OcrPage, OcrResult
from app.domain.ingestion.parsers.base import NeedsOcrError
from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.network_policy.contracts import (
    MAX_EGRESS_WIRE_BYTES,
    MAX_OCR_SOURCE_BYTES,
    MAX_OCR_IMAGE_PIXELS,
    SourceVersionRefV1,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationPolicy
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.ocr.glm_ocr_engine import (
    GlmOcrError,
    _data_uri,
    _is_pdf,
    _normalize_response,
    _provider_inputs,
    _validate_input,
)


@dataclass(frozen=True)
class OcrImageInput:
    source: SourceVersionRefV1
    source_byte_size: int
    page_number: int
    media_type: str
    image: bytes = field(repr=False)
    image_hash: str
    width: int
    height: int
    wire_bytes: int


def _long_image_parts(image: bytes, width: int, height: int):
    """Cut only at full-width white gutters, preserving every source pixel in order."""
    from PIL import Image, ImageOps

    target = max(width, (height + 7) // 8)
    with Image.open(BytesIO(image)) as original:
        # Use the original colors for the crops; the mask only locates white rows.
        gray = original.convert("L")
        _, ink = ImageOps.invert(gray).getprojection()
        gutters = []
        for marked, indices in groupby(range(height), key=ink.__getitem__):
            if not marked:
                rows = list(indices)
                if rows[0] and rows[-1] < height - 1 and len(rows) >= max(4, width // 100):
                    gutters.append((len(rows), (rows[0] + rows[-1]) // 2))
        cuts = [0, height]
        while len(cuts) < 9:
            # Split the longest remaining region at a wide interior gutter first.
            options = []
            for top, bottom in zip(cuts, cuts[1:]):
                span = bottom - top
                if span > target * 1.5:
                    options.extend(
                        (span, size, -abs(2 * y - top - bottom), y)
                        for size, y in gutters
                        if top + span // 4 < y < bottom - span // 4
                    )
            if not options:
                break
            cuts.append(max(options)[-1])
            cuts.sort()
        if len(cuts) == 2:
            return
        for top, bottom in zip(cuts, cuts[1:]):
            buffer = BytesIO()
            original.crop((0, top, width, bottom)).save(buffer, format="PNG")
            yield _data_uri(buffer.getvalue(), mime_type="image/png")


def _trim_white_margin(image: bytes) -> str | None:
    """Keep every nonwhite pixel and a small border for the layout retry."""
    from PIL import Image, ImageChops

    with Image.open(BytesIO(image)) as part:
        rgba = part.convert("RGBA")
        diff = ImageChops.difference(rgba, Image.new("RGBA", part.size, "white"))
        bounds = diff.getbbox(alpha_only=False)
        if not bounds:
            return None
        left, top, right, bottom = bounds
        pad = max(4, min(part.size) // 100)
        box = (
            max(0, left - pad),
            max(0, top - pad),
            min(part.width, right + pad),
            min(part.height, bottom + pad),
        )
        if box == (0, 0, *part.size):
            return None
        buffer = BytesIO()
        part.crop(box).save(buffer, format="PNG")
        return _data_uri(buffer.getvalue(), mime_type="image/png")


def glm_ocr_payload(model_id: str, data_uri: str) -> dict:
    payload = {
        "model": model_id,
        "file": data_uri,
        "return_crop_images": False,
        "need_layout_visualization": False,
    }
    if (
        len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode())
        > MAX_EGRESS_WIRE_BYTES
    ):
        raise ProviderRequestFailed("MODEL_REQUEST_TOO_LARGE")
    return payload


def send_glm_ocr_image(
    client: GovernedHttpClient,
    destination: DestinationPolicy,
    url: str,
    payload: dict,
    *,
    secret: Callable[[], str | None],
    authorize: Callable[[], None],
    timeout: float,
    page_number: int,
) -> list[OcrPage]:
    """Shared wire protocol for the published adapter and fixed admin probe."""
    started = time.monotonic()
    destination.check_url(url)
    authorize()
    key = secret()
    if not key:
        raise ProviderRequestFailed("MODEL_SECRET_UNAVAILABLE")
    remaining = timeout - (time.monotonic() - started)
    if remaining <= 0:
        raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    response = client.request_json(
        destination,
        url,
        payload=payload,
        headers={"Authorization": f"Bearer {key}"},
        authorize=authorize,
        timeout=remaining,
        max_bytes=MAX_EGRESS_WIRE_BYTES,
    )
    markdown, layout = response.get("md_results"), response.get("layout_details")
    if response.get("error") or not (
        isinstance(markdown, str)
        or isinstance(markdown, list)
        and all(isinstance(item, str) for item in markdown)
        or isinstance(layout, list)
    ):
        raise ProviderRequestFailed()
    return _normalize_response(
        response,
        requested_start_page=page_number,
        source_image=payload.get("file"),
    )


class PublishedGlmOcrEngine:
    name = "published_glm_ocr"

    def __init__(
        self,
        connection: ConnectionDraftV1,
        model: ModelEntryV1,
        binding: PurposeBindingV1,
        destination: DestinationPolicy,
        *,
        source: SourceVersionRefV1,
        secret: Callable[[], str | None],
        authorize: Callable[[OcrImageInput], None],
        client: GovernedHttpClient | None = None,
        max_file_size_bytes: int = MAX_OCR_SOURCE_BYTES,
        deadline: datetime | None = None,
        retry_candidate_page: bool = False,
    ) -> None:
        if (
            connection.provider_key != "glm"
            or connection.adapter_id != "glm"
            or connection.service_kind != "model"
            or connection.state == "disabled"
            or model.model_kind != "ocr"
            or binding.purpose_id != "ocr"
            or model.connection_id != connection.connection_id
            or binding.model_entry_id != model.model_entry_id
            or binding.model_revision != model.revision
            or destination.destination_id != connection.destination_id
            or destination.destination_revision != connection.destination_revision
            or binding.network_mode == "intranet"
            and destination.network_mode != "intranet"
            or source.kind not in {"document", "attachment"}
            or any(
                getattr(model.capabilities, name) is not True
                for name in binding.required_capabilities
            )
            or not 0 < max_file_size_bytes <= MAX_OCR_SOURCE_BYTES
            or deadline is not None
            and (deadline.tzinfo is None or deadline.utcoffset() is None)
        ):
            raise GlmOcrError("MODEL_CONFIG_INVALID")
        destination.check_url(connection.base_url)
        self._url = connection.base_url.rstrip("/") + "/layout_parsing"
        destination.check_url(self._url)
        self._source, self._model, self._binding = source, model, binding
        self._destination, self._secret, self._authorize = destination, secret, authorize
        self._client = client or GovernedHttpClient()
        self._max_file_size_bytes = max_file_size_bytes
        self._task_deadline = deadline
        self._retry_candidate_page = retry_candidate_page

    def recognize(
        self,
        path: str,
        *,
        content_type: str,
        lang: str = "ch",
        pages: set[int] | None = None,
    ) -> OcrResult:
        del lang
        started = time.monotonic()
        budget = self._binding.timeout_seconds
        if self._task_deadline is not None:
            budget = min(budget, (self._task_deadline - datetime.now(UTC)).total_seconds())
        deadline = started + budget

        def remaining() -> float:
            value = deadline - time.monotonic()
            if value <= 0:
                raise ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
            return value

        remaining()  # Expired calls do not inspect files or read credentials.
        file = Path(path)
        _validate_input(
            file, content_type=content_type, max_file_size_bytes=self._max_file_size_bytes
        )
        source_size = self._check_source(file)
        remaining()
        result: list[OcrPage] = []

        def send_part(page_number, data_uri, details):
            payload = glm_ocr_payload(self._model.model_id, data_uri)
            media_type, image, width, height = details
            image_input = OcrImageInput(
                source=self._source,
                source_byte_size=source_size,
                page_number=page_number,
                media_type=media_type,
                image=image,
                image_hash=hashlib.sha256(image).hexdigest(),
                width=width,
                height=height,
                wire_bytes=len(json.dumps(payload, ensure_ascii=False).encode()),
            )

            def authorize():
                remaining()
                self._check_source(file)
                remaining()
                self._authorize(image_input)
                remaining()

            return send_glm_ocr_image(
                self._client,
                self._destination,
                self._url,
                payload,
                secret=self._secret,
                authorize=authorize,
                timeout=remaining(),
                page_number=page_number,
            )

        def recognize_part(page_number, data_uri, details, *, segment=False):
            attempts = 2 if self._retry_candidate_page else 1
            for attempt in range(attempts):
                try:
                    recognized = send_part(page_number, data_uri, details)
                except ProviderRequestFailed as exc:
                    if attempt + 1 == attempts or exc.http_status not in {
                        408,
                        429,
                        500,
                        502,
                        503,
                        504,
                    }:
                        raise
                    continue
                except NeedsOcrError:
                    if attempt + 1 == attempts:
                        raise
                    if segment and (cropped := _trim_white_margin(details[1])):
                        data_uri, details = cropped, _image_details(cropped)
                    continue
                if (
                    any(page.text.strip() or page.tables for page in recognized)
                    or attempt + 1 == attempts
                ):
                    remaining()
                    return recognized

        def read_segments(parts, number):
            def read(part):
                remaining()
                pages_read = recognize_part(number, part, _image_details(part), segment=True)
                if (
                    len(pages_read) != 1
                    or pages_read[0].page != number
                    or not (pages_read[0].text.strip() or pages_read[0].tables)
                ):
                    raise NeedsOcrError("NEEDS_OCR: 长图分段识别未完成", pages={number})
                return pages_read[0]

            if self._source.kind != "document":
                return list(map(read, parts))
            # One shared deadline. Drain each pair in source order before admitting more.
            pieces = []
            with ThreadPoolExecutor(max_workers=2) as pool:
                while pair := list(islice(parts, 2)):
                    jobs = [pool.submit(copy_context().run, read, part) for part in pair]
                    pieces.extend(job.result() for job in jobs)
            return pieces

        for page_number, data_uri in _provider_inputs(file, content_type=content_type, pages=pages):
            details = _image_details(data_uri)
            _, image, width, height = details
            if self._retry_candidate_page and not _is_pdf(file, content_type):
                if hashlib.sha256(image).hexdigest() != self._source.content_hash:
                    raise EgressPolicyDenied("source_version_changed")
                if height > width * 4:
                    parts = _long_image_parts(image, width, height)
                    pieces = read_segments(parts, page_number)
                    if pieces:
                        result.append(
                            OcrPage(
                                page=page_number,
                                text="\n".join(p.text for p in pieces if p.text),
                                tables=[table for p in pieces for table in p.tables],
                            )
                        )
                        continue
            result.extend(recognize_part(page_number, data_uri, details))
        return OcrResult(pages=result)

    def _check_source(self, file: Path) -> int:
        try:
            with file.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            size = file.stat().st_size
        except OSError:
            raise EgressPolicyDenied("source_not_readable") from None
        if digest != self._source.content_hash or size > self._max_file_size_bytes:
            raise EgressPolicyDenied("source_version_changed")
        return size


def _image_details(data_uri: str) -> tuple[str, bytes, int, int]:
    try:
        from PIL import Image
    except ImportError:
        raise GlmOcrError("MODEL_CAPABILITY_MISSING") from None
    try:
        prefix, encoded = data_uri.split(",", 1)
        media_type = {"data:image/png;base64": "image/png", "data:image/jpeg;base64": "image/jpeg"}[
            prefix
        ]
        image = base64.b64decode(encoded, validate=True)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(image)) as parsed:
                if parsed.format != {"image/png": "PNG", "image/jpeg": "JPEG"}[media_type]:
                    raise ValueError()
                width, height = parsed.size
                if width * height > MAX_OCR_IMAGE_PIXELS:
                    raise ValueError()
                parsed.verify()
        return media_type, image, width, height
    except (
        KeyError,
        ValueError,
        OSError,
        Image.DecompressionBombWarning,
        Image.DecompressionBombError,
    ):
        raise GlmOcrError("MODEL_OCR_INPUT_INVALID") from None
