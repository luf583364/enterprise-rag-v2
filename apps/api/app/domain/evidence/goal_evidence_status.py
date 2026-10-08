"""Payload-free, ordered Evidence status for every Goal requirement."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class GoalEvidenceStatusV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    requirement_id: ContractId
    goal_id: ContractId | None = None
    execution_disposition: Literal[
        "scheduled",
        "needs_clarification",
        "blocked",
        "unavailable",
        "analysis_only",
        "delivery_only",
        "unmapped",
    ]
    outcome: Literal[
        "ready",
        "covered_not_ready",
        "not_ready",
        "insufficient",
        "needs_clarification",
        "unsupported",
        "failed",
        "blocked",
    ]
    reason_code: NonEmptyStr
    result_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    evidence_ids: tuple[ContractId, ...] = ()
    citation_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _closed(self):
        if (self.goal_id is None) != (self.execution_disposition == "unmapped"):
            raise ValueError("unmapped Evidence status requires no Goal")
        if self.outcome == "ready":
            if (
                not self.result_hash
                or not self.evidence_ids
                or len(self.evidence_ids) != len(self.citation_ids)
            ):
                raise ValueError("ready Evidence status requires matched citations")
        elif self.evidence_ids or self.citation_ids:
            raise ValueError("non-ready Evidence status cannot expose citations")
        if (self.execution_disposition == "scheduled") != (self.result_hash is not None):
            raise ValueError("only scheduled Goal status may bind a tool result")
        if len(set(self.evidence_ids)) != len(self.evidence_ids) or len(
            set(self.citation_ids)
        ) != len(self.citation_ids):
            raise ValueError("Goal Evidence status IDs must be unique")
        return self


class GoalEvidenceStatusBatchV1(ContractModel):
    schema_version: Literal["goal-evidence-status-batch.v1"] = "goal-evidence-status-batch.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    execution_batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    governance_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    evidence_view_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["ready", "refused", "not_ready"]
    entries: tuple[GoalEvidenceStatusV1, ...] = Field(min_length=1, max_length=32)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalEvidenceStatusBatchV1":
        payload = {"schema_version": "goal-evidence-status-batch.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        outcomes = {item.outcome for item in self.entries}
        expected = (
            "refused"
            if "insufficient" in outcomes
            else "ready"
            if outcomes == {"ready"}
            else "not_ready"
        )
        if (
            self.request_id != self.trace_id
            or tuple(item.ordinal for item in self.entries)
            != tuple(range(1, len(self.entries) + 1))
            or len({item.requirement_id for item in self.entries}) != len(self.entries)
            or len({item.goal_id for item in self.entries if item.goal_id is not None})
            != sum(item.goal_id is not None for item in self.entries)
            or self.outcome != expected
            or (self.evidence_view_hash is None and "ready" in outcomes)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Evidence status batch is not closed")
        return self
