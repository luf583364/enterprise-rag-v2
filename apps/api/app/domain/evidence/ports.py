"""The sole contract entry point from Execution into the Evidence layer."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    ExecutionResultBatch,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.evidence.candidates import EvidenceCandidate
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

EVIDENCE_INGRESS_CONTEXT_SCHEMA_VERSION = "evidence-ingress-context.v1"
EVIDENCE_PROCESSING_RESULT_SCHEMA_VERSION = "evidence-processing-result.v1"


class EvidenceIngressContext(ContractModel):
    """Expected immutable refs from AgentRun state; never contains query/history."""

    schema_version: Literal[EVIDENCE_INGRESS_CONTEXT_SCHEMA_VERSION] = (
        EVIDENCE_INGRESS_CONTEXT_SCHEMA_VERSION
    )
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    expected_batch_id: ContractId
    expected_batch_revision: int = Field(ge=1)
    expected_batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class EvidenceProcessingResult(ContractModel):
    """Normalization output only; candidates have not passed the EE-07 gate."""

    schema_version: Literal[EVIDENCE_PROCESSING_RESULT_SCHEMA_VERSION] = (
        EVIDENCE_PROCESSING_RESULT_SCHEMA_VERSION
    )
    batch_ref: ArtifactRef
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    candidates: tuple[EvidenceCandidate, ...]
    normalized_tool_call_ids: tuple[ContractId, ...] = ()
    empty_tool_call_ids: tuple[ContractId, ...] = ()
    non_candidate_tool_call_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _result_refs_are_disjoint_and_bound(self) -> "EvidenceProcessingResult":
        groups = (
            self.normalized_tool_call_ids,
            self.empty_tool_call_ids,
            self.non_candidate_tool_call_ids,
        )
        if any(len(group) != len(set(group)) for group in groups):
            raise ValueError("Evidence processing tool call refs must be unique")
        combined = [item for group in groups for item in group]
        if len(combined) != len(set(combined)):
            raise ValueError("Evidence processing tool call groups must be disjoint")
        if any(
            item.batch_id != self.batch_ref.artifact_id
            or item.batch_revision != self.batch_ref.revision
            or item.batch_hash != self.batch_ref.artifact_hash
            or item.request_ref != self.request_ref
            or item.plan_ref != self.plan_ref
            or item.scope_grant_ref != self.scope_grant_ref
            or item.runtime_ref != self.runtime_ref
            for item in self.candidates
        ):
            raise ValueError("candidate refs must match Evidence processing refs")
        normalized = set(self.normalized_tool_call_ids)
        if any(item.tool_call_id not in normalized for item in self.candidates):
            raise ValueError("candidate tool call must be recorded as normalized")
        return self

    @property
    def result_hash(self) -> str:
        return canonical_sha256(self)


@runtime_checkable
class EvidenceIngressPort(Protocol):
    def ingest(
        self,
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> EvidenceProcessingResult: ...
