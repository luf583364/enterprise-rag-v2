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
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from app.domain.ingestion.parsers.advanced import OcrPage, OcrResult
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
        response, requested_start_page=page_number, source_image=payload.get("file"),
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
        for page_number, data_uri in _provider_inputs(file, content_type=content_type, pages=pages):
            payload = glm_ocr_payload(self._model.model_id, data_uri)
            media_type, image, width, height = _image_details(data_uri)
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

            result.extend(
                send_glm_ocr_image(
                    self._client,
                    self._destination,
                    self._url,
                    payload,
                    secret=self._secret,
                    authorize=authorize,
                    timeout=remaining(),
                    page_number=page_number,
                )
            )
            remaining()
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
