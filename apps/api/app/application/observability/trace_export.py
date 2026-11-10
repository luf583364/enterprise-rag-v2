"""P11-1: trace export projector (skeleton — Codex implements; the HMAC
helper below is WORKING and is the only permitted hashing primitive here).

Pipeline per record (order matters):
1. classify_record(kind): restricted kind → return None (never exported).
2. Per field, field_policy(kind, field): allowed → keep; redact → value
   becomes "[redacted]"; hash → hmac_token(key, str(value)); forbidden →
   field removed entirely.
3. Deterministic sampling: exported iff
   int(sha256(request_id/trace_id) hex, 16) % 100 < sample_pct.
   Deterministic so re-runs and multi-record traces sample consistently.

Key law (iron law #8): the HMAC key comes from
secret_provider.get("TRACE_EXPORT_HMAC_KEY"). Key absent → the projector is
DISABLED (project() returns None for every record, export-health reports
degraded). It never falls back to a bare hash and never exports hash-policy
fields unhashed — a missing key silently weakening the redaction is the exact
failure mode this law exists to prevent.

QR-04 boundary: typed lineage is validated by ``SpanRecord`` and
``LineageProjection`` before it reaches a sink. This P11 export seam must consume
that validated span representation later; it must never accept a second raw
query/history payload or recreate lineage from query-log free text.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from app.domain.governance.classification import (  # noqa: F401  (spec: use these)
    ExportPolicy,
    classify_record,
    field_policy,
)


def hmac_token(key: str, value: str) -> str:
    """Keyed pseudonymization for exported identifiers. Stable for the same
    (key, value); NOT equal to sha256(value) — the P11 gate pins both."""
    digest = hmac.new(key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"hmac:{digest}"


class TraceExportProjector:
    def __init__(self, secret_provider: Any, *, sample_pct: int = 0) -> None:
        self._secrets = secret_provider
        self._sample_pct = max(0, min(100, sample_pct))

    def enabled(self) -> bool:
        """True iff the HMAC key is present AND sample_pct > 0."""
        raise NotImplementedError("P11-1 Codex")

    def project(self, kind: str, record: dict[str, Any]) -> dict[str, Any] | None:
        """Apply the module-docstring pipeline. Returns the export-safe dict,
        or None (restricted kind / sampled out / projector disabled). Output
        additionally carries {"_kind": kind} so adapters can route."""
        raise NotImplementedError("P11-1 Codex")
