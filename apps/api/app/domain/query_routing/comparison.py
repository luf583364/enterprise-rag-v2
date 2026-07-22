"""Safe QR-10 comparison contract; never stores query or candidate payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, field_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ROUTE_COMPARISON_SCHEMA_VERSION = "route-comparison.v1"


class RoutePlanComparisonRecord(ContractModel):
    schema_version: Literal[ROUTE_COMPARISON_SCHEMA_VERSION] = ROUTE_COMPARISON_SCHEMA_VERSION
    comparison_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    release_id: NonEmptyStr
    legacy_route_label: NonEmptyStr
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

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)


class RouteComparisonStore(Protocol):
    def append(self, record: RoutePlanComparisonRecord) -> None: ...
