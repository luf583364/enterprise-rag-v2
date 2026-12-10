"""P7-4: Span model — real execution-time stage records, OTel-compatible naming.

These are recorded AT execution time around the chat pipeline's existing stage
boundaries (context / route / retrieval / answer) — never fabricated from
aggregates after the fact (the P2 review explicitly banned synthesizing spans
from latency splits; that ban stands, this is the real thing replacing it).

Naming law (OTel-compatible so a future exporter maps 1:1):
- trace_id == the request_id the SSE contract already emits (one trace per
  request; no separate id space).
- span names are dot-namespaced stage names: chat.context, chat.route,
  chat.retrieval, chat.answer, db.query. New stages follow the same pattern.
- attributes carry ONLY sanitized aggregates (counts, route codes, booleans)
  — never query text, answer text, or slot values. The restricted-class free
  text lives in the query log / evidence store behind the P7-3 key gate;
  spans stay core-class by construction so they can always be exported.

Fire-and-forget like the query log (iron law #9: spans are NOT outbox class).
"""

from __future__ import annotations

import uuid
from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.observability.models import TraceStatus

SPAN_SCHEMA_VERSION = 1


def new_span_id() -> str:
    return uuid.uuid4().hex[:16]


class SpanRecord(BaseModel):
    trace_id: str  # == request_id
    span_id: str = Field(default_factory=new_span_id)
    parent_span_id: str | None = None
    linked_parent_span_ids: tuple[str, ...] = ()
    name: str  # chat.context | chat.route | chat.retrieval | chat.answer | db.query
    start_ts: str  # UTC ISO
    end_ts: str
    duration_ms: int = 0
    status: TraceStatus = "ok"
    attributes: dict[str, str | int | bool] = Field(default_factory=dict)
    release_id: str | None = None
    build_id: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    schema_version: int = SPAN_SCHEMA_VERSION

    @field_validator("linked_parent_span_ids")
    @classmethod
    def _linked_parents_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("linked parent span ids must be unique")
        return value

    @model_validator(mode="after")
    def _validate_lineage_attributes(self) -> "SpanRecord":
        # Legacy spans intentionally retain their existing aggregate contract.
        # New QR-04 lineage spans get an additional fail-closed validator so a
        # caller cannot bypass TraceLineageRecorder and persist arbitrary data.
        from app.domain.observability.lineage import LINEAGE_STAGE_ORDER, LineageProjection

        if self.name not in LINEAGE_STAGE_ORDER:
            from app.domain.observability.execution_evidence_trace import (
                EXECUTION_EVIDENCE_SPAN_NAMES,
                ExecutionEvidenceSpanProjection,
                FIXED_E0_RETRIEVAL_SPAN_NAMES,
                FixedE0RetrievalSpanProjection,
                PUBLISHED_EMBEDDING_SPAN_NAME,
                PublishedEmbeddingSpanProjection,
                FIXED_E0_STAGE_SPAN_NAMES,
                FixedE0StageSpanProjection,
            )

            if self.name in EXECUTION_EVIDENCE_SPAN_NAMES:
                ExecutionEvidenceSpanProjection.model_validate(self.attributes)
            if self.name in FIXED_E0_RETRIEVAL_SPAN_NAMES:
                projection = FixedE0RetrievalSpanProjection.model_validate(self.attributes)
                if self.name != f"retrieval.{projection.stage}":
                    raise ValueError("retrieval span stage/name mismatch")
            if self.name == PUBLISHED_EMBEDDING_SPAN_NAME:
                PublishedEmbeddingSpanProjection.model_validate(self.attributes)
            if self.name in FIXED_E0_STAGE_SPAN_NAMES:
                projection = FixedE0StageSpanProjection.model_validate(self.attributes)
                if self.name != f"fixed_e0.{projection.stage}":
                    raise ValueError("fixed E0 stage/name mismatch")
            return self
        if self.linked_parent_span_ids:
            raise ValueError("linear query lineage cannot carry linked parents")
        LineageProjection.model_validate(
            {
                **self.attributes,
                "status": self.status,
                "duration_ms": self.duration_ms,
            }
        )
        return self
