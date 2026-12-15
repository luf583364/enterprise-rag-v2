"""Trace-export HMAC primitive; the P11 projector remains unimplemented.

Required pipeline for a future projector (order matters):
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


def hmac_token(key: str, value: str) -> str:
    """Keyed pseudonymization for exported identifiers. Stable for the same
    (key, value); NOT equal to sha256(value) — the P11 gate pins both."""
    digest = hmac.new(key.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"hmac:{digest}"
