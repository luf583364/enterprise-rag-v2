"""Upload validation for raw document ingestion.

The defaults here are reasonable P2 safety defaults and still need owner
confirmation before production rollout: accepted suffixes are limited to the
formats the current text-first ingestion path can parse, and the size cap is
50 MiB. This module is intentionally pure: no file I/O, no FastAPI dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.domain.ingestion.parsers.text_parser import RTF_AS_TEXT_MESSAGE, is_rtf_document

# Owner pending confirmation: current text-first/OCR parsers support these formats.
ALLOWED_UPLOAD_SUFFIXES = frozenset(
    {".xlsx", ".docx", ".pdf", ".txt", ".md", ".png", ".jpg", ".jpeg"}
)

# Owner pending confirmation: 50 MiB is a conservative default API upload cap.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

_GENERIC_BINARY_MIME = "application/octet-stream"
_ALLOWED_MIME_BY_SUFFIX = {
    ".xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            _GENERIC_BINARY_MIME,
        }
    ),
    ".docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            _GENERIC_BINARY_MIME,
        }
    ),
    ".pdf": frozenset({"application/pdf", _GENERIC_BINARY_MIME}),
    ".txt": frozenset({"text/plain", _GENERIC_BINARY_MIME}),
    ".md": frozenset(
        {
            "text/markdown",
            "text/plain",
            "text/x-markdown",
            "application/x-markdown",
            _GENERIC_BINARY_MIME,
        }
    ),
    ".png": frozenset({"image/png"}),
    ".jpg": frozenset({"image/jpeg"}),
    ".jpeg": frozenset({"image/jpeg"}),
}

_WINDOWS_RESERVED_CHARS = frozenset('<>:"|?*')


@dataclass(frozen=True)
class UploadValidation:
    file_name: str
    suffix: str
    content_type: str
    size: int


@dataclass(frozen=True)
class UploadRejected(Exception):
    code: str
    message: str
    status_code: int


def validate_upload(
    file_name: str | None, content_type: str | None, data: bytes
) -> UploadValidation:
    safe_name = _validate_file_name(file_name)
    suffix = Path(safe_name).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise UploadRejected(
            code="UNSUPPORTED_FILE_TYPE",
            message=f"unsupported file suffix: {suffix or '<none>'}",
            status_code=415,
        )

    if len(data) == 0:
        raise UploadRejected(
            code="EMPTY_UPLOAD",
            message="uploaded file is empty",
            status_code=400,
        )
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadRejected(
            code="UPLOAD_TOO_LARGE",
            message=f"uploaded file exceeds {MAX_UPLOAD_BYTES} bytes",
            status_code=413,
        )

    normalized_type = _normalize_content_type(content_type)
    if normalized_type not in _ALLOWED_MIME_BY_SUFFIX[suffix]:
        raise UploadRejected(
            code="UNSUPPORTED_MEDIA_TYPE",
            message=f"unsupported content type {normalized_type!r} for {suffix}",
            status_code=415,
        )
    if suffix in {".txt", ".md"} and is_rtf_document(data):
        raise UploadRejected(
            code="FILE_SIGNATURE_MISMATCH",
            message=RTF_AS_TEXT_MESSAGE,
            status_code=415,
        )

    return UploadValidation(
        file_name=safe_name,
        suffix=suffix,
        content_type=normalized_type,
        size=len(data),
    )


def _validate_file_name(file_name: str | None) -> str:
    name = (file_name or "").strip()
    if not name or name in {".", ".."}:
        raise UploadRejected(
            code="INVALID_FILENAME",
            message="uploaded file name is empty or invalid",
            status_code=400,
        )
    if PurePosixPath(name).name != name or PureWindowsPath(name).name != name:
        raise UploadRejected(
            code="INVALID_FILENAME",
            message="uploaded file name must not contain a path",
            status_code=400,
        )
    if any(ch in _WINDOWS_RESERVED_CHARS or ord(ch) < 32 for ch in name):
        raise UploadRejected(
            code="INVALID_FILENAME",
            message="uploaded file name contains unsafe characters",
            status_code=400,
        )
    return name


def _normalize_content_type(content_type: str | None) -> str:
    return (content_type or _GENERIC_BINARY_MIME).split(";", 1)[0].strip().lower()
