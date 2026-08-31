"""Typed, payload-free lineage for the query ingress and routing backbone."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.observability.models import TraceStatus, utc_now_iso
from app.domain.observability.sink import ObservabilitySink
from app.domain.observability.span import SpanRecord, new_span_id

LineageStage = Literal[
    "request.received",
    "identity.resolved",
    "session.validated",
    "runtime.snapshot.bound",
    "query.envelope.created",
    "context.packet.created",
    "understanding.candidate.created",
    "slots.resolved",
    "scope.authorized",
    "route.shadow.compared",
    "route.plan.created",
    "replay.snapshot.created",
    "legacy.execution.adapted",
    "resource.catalog.snapshot.bound",
]

LINEAGE_STAGE_ORDER: tuple[LineageStage, ...] = (
    "request.received",
    "identity.resolved",
    "session.validated",
    "runtime.snapshot.bound",
    "query.envelope.created",
    "context.packet.created",
    "understanding.candidate.created",
    "slots.resolved",
    "scope.authorized",
    "route.shadow.compared",
    "route.plan.created",
    "resource.catalog.snapshot.bound",
    "replay.snapshot.created",
    "legacy.execution.adapted",
)

LineageSchema = Literal[
    "request",
    "identity",
    "session",
    "runtime_snapshot",
    "query_envelope",
    "context_packet",
    "understanding_candidate",
    "resolved_slots",
    "authorized_scope",
    "route_plan",
    "route_shadow_comparison",
    "replay_snapshot",
    "legacy_execution",
    "authorized_kb_catalog_snapshot",
]
LineageReason = Literal[
    "STARTED",
    "IDENTITY_RESOLVED",
    "SESSION_VALIDATED",
    "RELEASE_BOUND",
    "QUERY_ENVELOPE_CREATED",
    "CONTEXT_BUILT",
    "UNDERSTANDING_RESOLVED",
    "SLOTS_RESOLVED",
    "SCOPE_AUTHORIZED",
    "ROUTE_PLANNED",
    "SHADOW_COMPARED",
    "SHADOW_AUTHORIZATION_ERROR",
    "RESTRICTED_REPLAY_CAPTURED",
    "LEGACY_ADAPTED",
    "AUTHORIZED_KB_SNAPSHOT_BOUND",
    "STAGE_FAILED",
]

_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_REF_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,31}:[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")


class LineageProjection(BaseModel):
    """Only bounded identifiers and aggregates allowed in ordinary Trace."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    schema_name: LineageSchema = Field(alias="schema")
    version: int = Field(default=1, ge=1, le=10_000)
    object_hash: str | None = Field(default=None, alias="hash")
    object_ref: str | None = Field(default=None, alias="ref")
    count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    # Optional aggregate-only authorization comparison attributes.  They are
    # trace/operation-review metadata, never answer-facing resource details.
    authorization_mode: Literal["legacy", "shadow", "enforce"] | None = None
    authorization_revision: int | None = Field(default=None, ge=0)
    v1_resource_count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    v2_resource_count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    same_count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    v2_only_count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    legacy_only_count: int | None = Field(default=None, ge=0, le=1_000_000_000)
    difference_reason_codes: str | None = Field(default=None, max_length=512)
    reason: LineageReason
    status: TraceStatus = "ok"
    duration_ms: int = Field(default=0, ge=0, le=86_400_000)

    @field_validator("object_hash")
    @classmethod
    def _hash_must_be_sha256_token(cls, value: str | None) -> str | None:
        if value is not None and not _HASH_RE.fullmatch(value):
            raise ValueError("lineage hash must be a sha256 token")
        return value

    @field_validator("object_ref")
    @classmethod
    def _ref_must_be_bounded_token(cls, value: str | None) -> str | None:
        if value is not None and not _REF_RE.fullmatch(value):
            raise ValueError("lineage ref must be a bounded namespaced token")
        return value

    def span_attributes(self) -> dict[str, str | int]:
        return self.model_dump(
            mode="json",
            by_alias=True,
            exclude={"status", "duration_ms"},
            exclude_none=True,
        )


class LineageOrderError(ValueError):
    """A caller attempted to rewrite or reverse an already recorded lineage."""


class TraceLineageRecorder:
    """Append real stages as one ordered parent-child chain for a request."""

    def __init__(
        self,
        sink: ObservabilitySink,
        *,
        request_id: str,
        release_id: str | None = None,
        enabled: bool = True,
        clock: Callable[[], str] = utc_now_iso,
        root_span_id: str | None = None,
    ) -> None:
        self._sink = sink
        self._request_id = request_id
        self._release_id = release_id
        self._enabled = enabled
        self._clock = clock
        self._root_span_id = root_span_id
        self._last_span_id: str | None = None
        self._last_stage_index = -1
        self._terminal = False

    @property
    def request_id(self) -> str:
        return self._request_id

    @property
    def last_span_id(self) -> str | None:
        """Safe handoff point for a later Execution graph root."""

        return self._last_span_id

    def record(
        self,
        stage: LineageStage,
        projection: LineageProjection,
    ) -> SpanRecord | None:
        if not self._enabled:
            return None
        if not isinstance(projection, LineageProjection):
            raise TypeError("lineage projection must be a LineageProjection")
        if self._terminal:
            raise LineageOrderError("lineage is terminal after a failed stage")
        stage_index = LINEAGE_STAGE_ORDER.index(stage)
        if stage_index <= self._last_stage_index:
            raise LineageOrderError("lineage stages must be unique and monotonic")

        timestamp = self._clock()
        span_id = new_span_id()
        if self._last_span_id is None and self._root_span_id is not None:
            span_id = self._root_span_id
        record = SpanRecord(
            trace_id=self._request_id,
            span_id=span_id,
            parent_span_id=self._last_span_id,
            name=stage,
            start_ts=timestamp,
            end_ts=timestamp,
            duration_ms=projection.duration_ms,
            status=projection.status,
            attributes=projection.span_attributes(),
            release_id=self._release_id,
        )
        self._last_span_id = record.span_id
        self._last_stage_index = stage_index
        self._terminal = projection.status in {"error", "denied"}
        try:
            self._sink.record_span(record)
        except Exception:
            # Observability remains fire-and-forget and never changes the route.
            pass
        return record
