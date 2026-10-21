"""Per-order Evidence retains only policy-protected records and exact provenance."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import BusinessRecordsPayload, OrderRangeRecordsPayloadV1
from app.domain.evidence.citation_mapper import (
    CitationProjection,
    canonical_citations_from_business_records,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class GoalBusinessEvidenceEntryV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    node_id: ContractId
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    node_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    query_id: ContractId
    db_slot: ContractId
    catalog_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["ready", "empty"]
    payload: BusinessRecordsPayload | None = None
    evidence_ids: tuple[ContractId, ...] = ()
    citations: tuple[CitationProjection, ...] = ()
    limitation_codes: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _closed(self):
        if (self.outcome == "ready") != (self.payload is not None):
            raise ValueError("business Evidence outcome mismatch")
        if self.payload is not None:
            expected_ids = tuple(
                "order-evidence:"
                + canonical_sha256(
                    {
                        "goal": self.goal_id,
                        "result": self.result_hash,
                        "record": row.model_dump(mode="json"),
                    }
                )[:32]
                for row in self.payload.records
            )
            expected_citations = tuple(
                canonical_citations_from_business_records(
                    self.payload,
                    citation_namespace="goal:" + canonical_sha256(self.goal_id)[:16],
                )
            )
            if (
                (
                    not self.payload.records
                    and not isinstance(self.payload, OrderRangeRecordsPayloadV1)
                )
                or self.evidence_ids != expected_ids
                or self.citations != expected_citations
            ):
                raise ValueError("business Evidence record correspondence mismatch")
        elif self.evidence_ids or self.citations:
            raise ValueError("empty business Evidence cannot contain records")
        return self


class GoalBusinessEvidenceBatchV1(ContractModel):
    schema_version: Literal["goal-business-evidence-batch.v1"] = "goal-business-evidence-batch.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalBusinessEvidenceEntryV1, ...] = Field(min_length=1, max_length=32)
    assessed_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        if (
            self.assessed_at.tzinfo is None
            or self.assessed_at.utcoffset() is None
            or len({entry.goal_id for entry in self.entries}) != len(self.entries)
            or len({entry.node_id for entry in self.entries}) != len(self.entries)
            or tuple(entry.ordinal for entry in self.entries)
            != tuple(sorted(entry.ordinal for entry in self.entries))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("business Evidence batch seal mismatch")
        return self


class GoalBusinessEvidenceEntryV2(GoalBusinessEvidenceEntryV1):
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1 | None = None


class GoalBusinessEvidenceBatchV2(GoalBusinessEvidenceBatchV1):
    schema_version: Literal["goal-business-evidence-batch.v2"] = "goal-business-evidence-batch.v2"
    entries: tuple[GoalBusinessEvidenceEntryV2, ...] = Field(min_length=1, max_length=32)
