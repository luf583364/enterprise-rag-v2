"""Per-order Evidence retains only policy-protected records and exact provenance."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator, model_serializer
from app.domain.entity_registry.relations import ResultRelationProofV1, verify_relation_result

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    OrderRangeRecordsPayloadV1,
)
from app.domain.evidence.citation_mapper import (
    CitationProjection,
    canonical_citations_from_aggregate_metrics,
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
    payload: BusinessRecordsPayload | AggregateMetricsPayload | None = None
    evidence_ids: tuple[ContractId, ...] = ()
    citations: tuple[CitationProjection, ...] = ()
    limitation_codes: tuple[ContractId, ...] = ()
    relation_proofs: tuple[ResultRelationProofV1, ...] = ()

    @model_serializer(mode="wrap")
    def _compatible_dump(self, handler):
        data = handler(self)
        if not self.relation_proofs:
            data.pop("relation_proofs", None)
        return data

    @model_validator(mode="after")
    def _closed(self):
        if (self.outcome == "ready") != (self.payload is not None):
            raise ValueError("business Evidence outcome mismatch")
        if isinstance(self.payload, AggregateMetricsPayload):
            expected_ids = tuple(
                "analytics-evidence:"
                + canonical_sha256(
                    {
                        "goal": self.goal_id,
                        "result": self.result_hash,
                        "metric": metric.model_dump(mode="json"),
                    }
                )[:32]
                for metric in self.payload.metrics
            )
            expected_citations = tuple(
                canonical_citations_from_aggregate_metrics(
                    self.payload,
                    citation_namespace="goal:" + canonical_sha256(self.goal_id)[:16],
                )
            )
            if (
                not self.payload.metrics
                or self.evidence_ids != expected_ids
                or self.citations != expected_citations
            ):
                raise ValueError("business Evidence record correspondence mismatch")
        elif self.payload is not None:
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
        by_goal = {entry.goal_id: entry for entry in self.entries}
        for entry in self.entries:
            if len({proof.source_goal_id for proof in entry.relation_proofs}) != len(
                entry.relation_proofs
            ):
                raise ValueError("RELATION_PROOF_DUPLICATE")
            for proof in entry.relation_proofs:
                parent = by_goal.get(proof.source_goal_id)
                if (
                    parent is None
                    or parent.ordinal >= entry.ordinal
                    or parent.payload is None
                    or parent.result_hash != proof.source_result_hash
                    or parent.query_id != proof.relation.source_capability
                    or entry.query_id != proof.relation.target_capability
                ):
                    raise ValueError("RELATION_PROOF_LINEAGE_MISMATCH")
                expected = (
                    verify_relation_result(proof.relation, parent.payload, entry.payload)
                    if entry.payload is not None
                    else tuple((row.record_id, ()) for row in parent.payload.records)
                )
                if proof.relation.status != "approved" or proof.record_links != expected:
                    raise ValueError("RELATION_PROOF_LINKS_MISMATCH")
        return self


class GoalBusinessEvidenceEntryV2(GoalBusinessEvidenceEntryV1):
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1 | None = None


class GoalBusinessEvidenceBatchV2(GoalBusinessEvidenceBatchV1):
    schema_version: Literal["goal-business-evidence-batch.v2"] = "goal-business-evidence-batch.v2"
    entries: tuple[GoalBusinessEvidenceEntryV2, ...] = Field(min_length=1, max_length=32)
