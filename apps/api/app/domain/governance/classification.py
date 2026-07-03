"""Data classification taxonomy (P7-4 cross-cut, consumed by P11's exporter).

WORKING implementation, not a skeleton — this is a data table with two lookup
functions, and the defaults below are deliberately conservative. The concrete
assignments are owner-ratifiable business truths (platform_vision_p6plus.md
§6.5): change the tables, not the mechanism.

Model:
- Record kinds have a class. A `restricted` KIND is never exported at all
  (the P11 projector drops the whole record — evidence packs carry user
  queries and answer content, so they stay inside the platform, full stop).
- Fields within exportable kinds have (class, export policy):
  allowed → exported as-is; redact → value replaced with "[redacted]";
  hash → HMAC-SHA256 with a keyed secret (iron law #8 — NEVER a bare hash:
  order/phone-style identifiers are fixed-format and brute-forceable);
  forbidden → field stripped entirely.
- Unknown kind → restricted (drop). Unknown field → (confidential, redact).
  Safe-by-default: new fields leak nothing until someone classifies them.
"""

from __future__ import annotations

from enum import Enum


class DataClass(str, Enum):
    public = "public"
    internal = "internal"
    confidential = "confidential"
    restricted = "restricted"


class ExportPolicy(str, Enum):
    allowed = "allowed"
    redact = "redact"
    hash = "hash"
    forbidden = "forbidden"


# Record-kind classification. `evidence` is restricted by design: packs carry
# the standalone query and answer-adjacent preview text (source doc §2.6:
# order/customer/logistics content defaults to external_export_forbidden).
RECORD_CLASSIFICATION: dict[str, DataClass] = {
    "query_log": DataClass.internal,
    "audit": DataClass.internal,
    "span": DataClass.internal,
    "evidence": DataClass.restricted,
}

# Field rules for exportable kinds. Anything not listed → (confidential, redact).
FIELD_RULES: dict[str, dict[str, tuple[DataClass, ExportPolicy]]] = {
    "query_log": {
        "request_id": (DataClass.internal, ExportPolicy.allowed),
        "ts": (DataClass.public, ExportPolicy.allowed),
        "route": (DataClass.public, ExportPolicy.allowed),
        "query_type": (DataClass.public, ExportPolicy.allowed),
        # internal resource names are pseudonymized on the way out (exercises
        # the HMAC path on a real field; owner may relax to `allowed`)
        "kb_id": (DataClass.internal, ExportPolicy.hash),
        "db_query_id": (DataClass.internal, ExportPolicy.allowed),
        "release_id": (DataClass.internal, ExportPolicy.allowed),
        "latency_ms": (DataClass.public, ExportPolicy.allowed),
        "table_fact_hits": (DataClass.public, ExportPolicy.allowed),
        "vector_hits": (DataClass.public, ExportPolicy.allowed),
        "rerank_hits": (DataClass.public, ExportPolicy.allowed),
        "refused": (DataClass.public, ExportPolicy.allowed),
        "reason_codes": (DataClass.internal, ExportPolicy.allowed),
        # free text that can quote user input / answer content: never exported
        "answer_preview": (DataClass.restricted, ExportPolicy.forbidden),
        "schema_version": (DataClass.public, ExportPolicy.allowed),
    },
    "audit": {
        "request_id": (DataClass.internal, ExportPolicy.allowed),
        "ts": (DataClass.public, ExportPolicy.allowed),
        "db_slot": (DataClass.internal, ExportPolicy.hash),
        "query_id": (DataClass.internal, ExportPolicy.allowed),
        "query_type": (DataClass.public, ExportPolicy.allowed),
        "slot_keys": (DataClass.internal, ExportPolicy.allowed),  # names, never values
        "row_count": (DataClass.public, ExportPolicy.allowed),
        "outcome": (DataClass.public, ExportPolicy.allowed),
        "reason": (DataClass.internal, ExportPolicy.allowed),
        "latency_ms": (DataClass.public, ExportPolicy.allowed),
        "release_id": (DataClass.internal, ExportPolicy.allowed),
        "schema_version": (DataClass.public, ExportPolicy.allowed),
    },
    "span": {
        "trace_id": (DataClass.internal, ExportPolicy.allowed),
        "span_id": (DataClass.internal, ExportPolicy.allowed),
        "parent_span_id": (DataClass.internal, ExportPolicy.allowed),
        "name": (DataClass.public, ExportPolicy.allowed),
        "start_ts": (DataClass.public, ExportPolicy.allowed),
        "end_ts": (DataClass.public, ExportPolicy.allowed),
        "duration_ms": (DataClass.public, ExportPolicy.allowed),
        "status": (DataClass.public, ExportPolicy.allowed),
        # sanitized-aggregates-only by the Span contract; still hash-gated
        # names inside would be a contract breach, so redact-by-default holds
        "attributes": (DataClass.internal, ExportPolicy.allowed),
        "release_id": (DataClass.internal, ExportPolicy.allowed),
        "schema_version": (DataClass.public, ExportPolicy.allowed),
    },
}

_UNKNOWN_FIELD_RULE = (DataClass.confidential, ExportPolicy.redact)


def classify_record(kind: str) -> DataClass:
    return RECORD_CLASSIFICATION.get(kind, DataClass.restricted)


def field_policy(kind: str, field: str) -> tuple[DataClass, ExportPolicy]:
    return FIELD_RULES.get(kind, {}).get(field, _UNKNOWN_FIELD_RULE)
