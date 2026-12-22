"""Request-scoped Goal execution results and typed predecessor references."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from app.domain.agent_run.execution_result import ToolPayload
from app.domain.analytics.data_profile import (
    LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE,
    LfPeriodCoverageV1,
    OptionalLfPeriodCoverage,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr

GoalToolStatus = Literal["ok", "empty", "denied", "failed", "timeout", "cancelled", "blocked"]
_TOOL_PAYLOAD_ADAPTER = TypeAdapter(ToolPayload)


class GoalToolResponseV1(OptionalLfPeriodCoverage):
    """The adapter's payload only; server control stamps identity and lineage."""

    status: Literal["ok", "empty", "denied", "failed"]
    typed_payload: ToolPayload | None = None
    source_versions: dict[NonEmptyStr, NonEmptyStr] = Field(default_factory=dict)
    error_code: NonEmptyStr | None = None
    limitation_codes: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> "GoalToolResponseV1":
        if self.period_coverage is not None and (
            self.status != "failed"
            or self.error_code != LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE
        ):
            raise ValueError("coverage diagnostic requires an out-of-coverage refusal")
        if (self.status == "ok") != (self.typed_payload is not None):
            raise ValueError("only an ok Goal tool response may contain a typed payload")
        if self.status in {"denied", "failed"} and self.error_code is None:
            raise ValueError("denied and failed Goal tool responses require an error code")
        return self


class GoalToolResultV1(OptionalLfPeriodCoverage):
    """An internal ToolResultEnvelope-style outcome with exact Goal provenance."""

    schema_version: Literal["goal-tool-result.v1"] = "goal-tool-result.v1"
    node_id: str
    goal_id: str
    requirement_id: str
    request_id: str
    trace_id: str
    actor_id: str
    release_id: str
    parent_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    node_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    capability_id: str
    tool_name: str
    status: GoalToolStatus
    typed_payload: ToolPayload | None = None
    source_versions: dict[NonEmptyStr, NonEmptyStr] = Field(default_factory=dict)
    error_code: NonEmptyStr | None = None
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    started_at: datetime
    completed_at: datetime
    duration_ms: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalToolResultV1":
        payload = {"schema_version": "goal-tool-result.v1", **values}
        if payload.get("period_coverage") is not None:
            payload["period_coverage"] = LfPeriodCoverageV1.model_validate(
                payload["period_coverage"]
            )
        if payload.get("typed_payload") is not None:
            payload["typed_payload"] = _TOOL_PAYLOAD_ADAPTER.validate_python(
                payload["typed_payload"]
            )
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _verify(self) -> "GoalToolResultV1":
        if self.period_coverage is not None and (
            self.status != "failed"
            or self.error_code != LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE
            or self.capability_id != "descriptive_analytics"
            or self.tool_name != "descriptive_analytics"
        ):
            raise ValueError("only a governed analytics coverage refusal may disclose its months")
        if (self.status == "ok") != (self.typed_payload is not None):
            raise ValueError("only successful Goal results may contain a typed payload")
        if (
            self.status in {"denied", "failed", "timeout", "cancelled", "blocked"}
            and not self.error_code
        ):
            raise ValueError("non-success Goal result requires an error code")
        if (
            any(
                value.tzinfo is None or value.utcoffset() is None
                for value in (self.started_at, self.completed_at)
            )
            or self.completed_at < self.started_at
        ):
            raise ValueError("Goal result timestamps are invalid")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal tool result content hash mismatch")
        return self


class GoalResultRefV1(ContractModel):
    """Same-request handle; never a free-text path or cross-request ArtifactRef."""

    schema_version: Literal["goal-result-ref.v1"] = "goal-result-ref.v1"
    source_node_id: str
    source_goal_id: str
    request_id: str
    actor_id: str
    release_id: str
    parent_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    node_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_type: NonEmptyStr
    output_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_result(
        cls,
        result: GoalToolResultV1,
        *,
        expires_at: datetime,
    ) -> "GoalResultRefV1":
        if result.status != "ok" or result.typed_payload is None:
            raise ValueError("only successful typed Goal results have a reference")
        payload = {
            "schema_version": "goal-result-ref.v1",
            "source_node_id": result.node_id,
            "source_goal_id": result.goal_id,
            "request_id": result.request_id,
            "actor_id": result.actor_id,
            "release_id": result.release_id,
            "parent_grant_hash": result.parent_grant_hash,
            "node_scope_hash": result.node_scope_hash,
            "output_type": result.typed_payload.payload_kind,
            "output_hash": canonical_sha256(result.typed_payload),
            "result_hash": result.content_hash,
            "expires_at": expires_at,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _verify(self) -> "GoalResultRefV1":
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Goal result reference expiry must be timezone-aware")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal result reference content hash mismatch")
        return self


class GoalExecutionBatchV1(ContractModel):
    schema_version: Literal["goal-execution-batch.v1"] = "goal-execution-batch.v1"
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: str
    trace_id: str
    actor_id: str
    release_id: str
    parent_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    disposition: Literal["ok", "partial", "failed", "denied"]
    results: tuple[GoalToolResultV1, ...] = Field(min_length=1, max_length=64)
    max_calls: int = Field(ge=1)
    used_calls: int = Field(ge=0)
    max_elapsed_ms: int = Field(ge=1)
    elapsed_ms: int = Field(ge=0)
    max_parallel_nodes: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalExecutionBatchV1":
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        payload["disposition"] = _batch_disposition(payload["results"])
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _verify(self) -> "GoalExecutionBatchV1":
        if self.used_calls > self.max_calls or self.elapsed_ms > self.max_elapsed_ms:
            raise ValueError("Goal execution exceeded its request budget")
        if len({item.node_id for item in self.results}) != len(self.results):
            raise ValueError("Goal batch contains duplicate node results")
        if self.disposition != _batch_disposition(self.results):
            raise ValueError("Goal batch disposition is inconsistent with node results")
        if any(
            item.request_id != self.request_id
            or item.trace_id != self.trace_id
            or item.actor_id != self.actor_id
            or item.release_id != self.release_id
            or item.parent_grant_hash != self.parent_grant_hash
            for item in self.results
        ):
            raise ValueError("Goal batch result lineage mismatch")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal execution batch content hash mismatch")
        return self


def _batch_disposition(results: tuple[GoalToolResultV1, ...]) -> str:
    statuses = {item.status for item in results}
    if statuses <= {"ok", "empty"}:
        return "ok"
    if statuses & {"ok", "empty"}:
        return "partial"
    if "denied" in statuses:
        return "denied"
    return "failed"
