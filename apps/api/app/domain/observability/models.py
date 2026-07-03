"""Structured observability records.

These models are intentionally small and do not carry raw user queries,
evidence payloads, local paths, secrets, or DB slot values.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = 1
ANSWER_PREVIEW_CHARS = 240

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_WINDOWS_ABS_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s\"']+")
_POSIX_ABS_PATH_RE = re.compile(r"(?<!\w)/(?:home|Users|var|tmp|mnt|data)/[^\s\"']+")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_answer_preview(text: str, *, max_chars: int = ANSWER_PREVIEW_CHARS) -> str:
    preview = text[:max_chars]
    preview = _PHONE_RE.sub("[phone]", preview)
    preview = _WINDOWS_ABS_PATH_RE.sub("[path]", preview)
    return _POSIX_ABS_PATH_RE.sub("[path]", preview)


class QueryLogRecord(BaseModel):
    request_id: str
    ts: str = Field(default_factory=utc_now_iso)
    route: str
    query_type: str
    kb_id: str | None = None
    db_query_id: str | None = None
    # P6 reproducibility spine: the pipeline release this request ran under
    # (None when no release snapshot exists — e.g. fresh dev environments).
    # Additive; schema_version stays 1 for optional-field additions.
    release_id: str | None = None
    latency_ms: int
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0
    refused: bool = False
    reason_codes: list[str] = Field(default_factory=list)
    answer_preview: str = ""
    schema_version: int = SCHEMA_VERSION

    @field_validator("answer_preview")
    @classmethod
    def _sanitize_preview(cls, value: str) -> str:
        return sanitize_answer_preview(value)


class AuditRecord(BaseModel):
    request_id: str
    ts: str = Field(default_factory=utc_now_iso)
    db_slot: str
    query_id: str
    release_id: str | None = None  # P6: see QueryLogRecord.release_id
    query_type: str
    slot_keys: list[str] = Field(default_factory=list)
    row_count: int = 0
    outcome: Literal["ok", "denied", "error"]
    reason: str
    latency_ms: int
    schema_version: int = SCHEMA_VERSION
