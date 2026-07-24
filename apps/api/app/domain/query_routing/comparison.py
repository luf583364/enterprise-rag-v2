"""Safe QR-10 comparison contract; never stores query or candidate payloads."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ROUTE_COMPARISON_SCHEMA_VERSION = "route-comparison.v1"
_SAFE_METADATA_TOKEN = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")


class RoutePlanComparisonRecord(ContractModel):
    schema_version: Literal[ROUTE_COMPARISON_SCHEMA_VERSION] = ROUTE_COMPARISON_SCHEMA_VERSION
    comparison_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    release_id: NonEmptyStr
    legacy_route_label: Literal["doc", "db", "hybrid", "chat", "business", "clarify"]
    new_disposition: Literal["proceed", "clarify", "reject", "error"]
    goal_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    goal_count: int = Field(ge=0, le=32)
    dependency_count: int = Field(ge=0, le=128)
    missing_requirements: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    scope_outcome: Literal["full", "partial", "denied", "unknown"]
    deterministic_conflict_codes: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    model_source: Literal["model", "deterministic_fallback", "unavailable"]
    legacy_latency_ms: int = Field(ge=0)
    new_latency_ms: int = Field(ge=0)
    outcome: Literal["match", "mismatch", "degraded"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("comparison timestamp must be timezone-aware")
        return value

    @field_validator(
        "goal_types",
        "missing_requirements",
        "deterministic_conflict_codes",
        "reason_codes",
    )
    @classmethod
    def _metadata_is_bounded_identifier_only(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(_SAFE_METADATA_TOKEN.fullmatch(item) is None for item in value):
            raise ValueError("comparison metadata must contain bounded identifiers only")
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> "RoutePlanComparisonRecord":
        if self.request_id != self.trace_id:
            raise ValueError("comparison request_id must equal trace_id")
        if self.goal_count != len(self.goal_types):
            raise ValueError("goal_count must equal the number of goal_types")
        if not self.reason_codes:
            raise ValueError("comparison requires at least one reason code")
        if self.new_disposition == "error":
            if (
                self.goal_count != 0
                or self.dependency_count != 0
                or self.scope_outcome != "unknown"
                or self.model_source != "unavailable"
                or self.outcome != "degraded"
            ):
                raise ValueError("error comparison must use the degraded empty projection")
        elif self.model_source == "unavailable" or self.outcome == "degraded":
            raise ValueError("a planned comparison cannot use unavailable/degraded markers")
        return self

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)


class RouteComparisonStore(Protocol):
    def append(self, record: RoutePlanComparisonRecord) -> None: ...
