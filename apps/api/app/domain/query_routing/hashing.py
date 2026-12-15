"""Deterministic serialization and hashing for immutable routing contracts."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel


def canonical_json(value: BaseModel | Any) -> str:
    """Serialize a contract with stable key ordering and no lossy omissions."""

    payload = (
        value.model_dump(mode="json", by_alias=True, exclude_none=False, round_trip=True)
        if isinstance(value, BaseModel)
        else value
    )
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_sha256(value: BaseModel | Any) -> str:
    """Return the lowercase SHA-256 digest of the canonical UTF-8 payload."""

    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def resolved_slot_ref(slot_type: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]
    return f"slot:{slot_type}:{digest}"
