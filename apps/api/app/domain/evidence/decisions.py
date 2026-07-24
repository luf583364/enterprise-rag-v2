"""Versioned Evidence admission policy, decisions and payload-free audit records."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.evidence import GovernedEvidenceItem
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.evidence.freshness import (
    EvidenceFreshnessPolicy,
    default_freshness_policy,
)
from app.domain.evidence.provenance import (
    EvidenceProvenancePolicy,
    default_provenance_policy,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

EVIDENCE_ADMISSION_POLICY_SCHEMA_VERSION = "evidence-admission-policy.v1"
EVIDENCE_ADMISSION_DECISION_SCHEMA_VERSION = "evidence-admission-decision.v1"
EVIDENCE_ADMISSION_AUDIT_SCHEMA_VERSION = "evidence-admission-audit.v1"
EVIDENCE_ADMISSION_RESULT_SCHEMA_VERSION = "evidence-admission-result.v1"

AdmissionOutcome = Literal["accepted", "accepted_with_limitation", "rejected"]


class EvidenceAdmissionPolicy(ContractModel):
    schema_version: Literal[EVIDENCE_ADMISSION_POLICY_SCHEMA_VERSION] = (
        EVIDENCE_ADMISSION_POLICY_SCHEMA_VERSION
    )
    policy_id: ContractId
    policy_version: NonEmptyStr
    required_policy_snapshot_version: NonEmptyStr
    maximum_data_classification: Literal["internal", "confidential"]
    provenance_policy: EvidenceProvenancePolicy
    freshness_policy: EvidenceFreshnessPolicy

    @property
    def policy_hash(self) -> str:
        return canonical_sha256(self)


class EvidenceAdmissionDecision(ContractModel):
    schema_version: Literal[EVIDENCE_ADMISSION_DECISION_SCHEMA_VERSION] = (
        EVIDENCE_ADMISSION_DECISION_SCHEMA_VERSION
    )
    decision_id: ContractId
    candidate_id: ContractId
    candidate_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: AdmissionOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    audit_ref: ContractId
    provenance_assessment_ref: ContractId
    provenance_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    freshness_assessment_ref: ContractId
    freshness_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    data_classification: Literal["internal", "confidential", "restricted"]
    policy_id: ContractId
    policy_version: NonEmptyStr
    policy_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decided_at: datetime

    @field_validator("decided_at")
    @classmethod
    def _decided_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence decision timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _reason_codes_are_unique(self) -> "EvidenceAdmissionDecision":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Evidence decision reason codes must be unique")
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)


class EvidenceAdmissionAuditRecord(ContractModel):
    """Payload-free audit record emitted for every candidate decision."""

    schema_version: Literal[EVIDENCE_ADMISSION_AUDIT_SCHEMA_VERSION] = (
        EVIDENCE_ADMISSION_AUDIT_SCHEMA_VERSION
    )
    audit_id: ContractId
    decision_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    batch_ref: ArtifactRef
    candidate_id: ContractId
    candidate_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    tool_call_id: ContractId
    node_id: ContractId
    grant_id: ContractId
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_snapshot_version: NonEmptyStr
    release_id: NonEmptyStr
    data_profile_id: ContractId
    data_profile_version: NonEmptyStr
    data_classification: Literal["internal", "confidential", "restricted"]
    outcome: AdmissionOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    provenance_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    freshness_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decided_at: datetime

    @field_validator("decided_at")
    @classmethod
    def _decided_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence audit timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _reason_codes_are_unique(self) -> "EvidenceAdmissionAuditRecord":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Evidence audit reason codes must be unique")
        return self

    @property
    def audit_hash(self) -> str:
        return canonical_sha256(self)


class EvidenceAdmissionResult(ContractModel):
    schema_version: Literal[EVIDENCE_ADMISSION_RESULT_SCHEMA_VERSION] = (
        EVIDENCE_ADMISSION_RESULT_SCHEMA_VERSION
    )
    processing_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_ref: ArtifactRef
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    candidate_ids: tuple[ContractId, ...]
    items: tuple[GovernedEvidenceItem, ...]
    decisions: tuple[EvidenceAdmissionDecision, ...]
    audit_records: tuple[EvidenceAdmissionAuditRecord, ...]
    empty_tool_call_ids: tuple[ContractId, ...] = ()
    non_candidate_tool_call_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _all_candidates_have_one_decision_and_audit(self) -> "EvidenceAdmissionResult":
        if len(self.candidate_ids) != len(set(self.candidate_ids)):
            raise ValueError("Evidence admission candidate IDs must be unique")
        decision_ids = [item.decision_id for item in self.decisions]
        decision_candidates = [item.candidate_id for item in self.decisions]
        audit_ids = [item.audit_id for item in self.audit_records]
        audit_decisions = [item.decision_id for item in self.audit_records]
        if len(decision_ids) != len(set(decision_ids)):
            raise ValueError("Evidence admission decision IDs must be unique")
        if len(audit_ids) != len(set(audit_ids)):
            raise ValueError("Evidence admission audit IDs must be unique")
        if len(self.decisions) != len(self.candidate_ids):
            raise ValueError("every Evidence candidate must have one decision")
        if len(self.audit_records) != len(self.decisions):
            raise ValueError("every Evidence decision must have one audit")
        if set(decision_candidates) != set(self.candidate_ids):
            raise ValueError("every Evidence candidate must have exactly one decision")
        if set(audit_decisions) != set(decision_ids):
            raise ValueError("every Evidence decision must have exactly one audit")
        if any(
            decision.audit_ref != audit.audit_id
            for decision in self.decisions
            for audit in self.audit_records
            if audit.decision_id == decision.decision_id
        ):
            raise ValueError("Evidence decision audit refs must resolve")
        audit_by_decision = {item.decision_id: item for item in self.audit_records}
        for decision in self.decisions:
            audit = audit_by_decision[decision.decision_id]
            if (
                audit.candidate_id != decision.candidate_id
                or audit.candidate_hash != decision.candidate_hash
                or audit.outcome != decision.outcome
                or audit.reason_codes != decision.reason_codes
                or audit.provenance_assessment_hash
                != decision.provenance_assessment_hash
                or audit.freshness_assessment_hash
                != decision.freshness_assessment_hash
            ):
                raise ValueError("Evidence decision and audit must match")
            if (
                audit.request_id != self.request_ref.request_id
                or audit.trace_id != self.request_ref.trace_id
                or audit.actor_id != self.request_ref.actor_id
                or audit.workspace != self.request_ref.workspace
                or audit.batch_ref != self.batch_ref
                or audit.grant_id != self.scope_grant_ref.grant_id
                or audit.grant_hash != self.scope_grant_ref.grant_hash
                or audit.policy_snapshot_version
                != self.runtime_ref.policy_snapshot_version
                or audit.release_id != self.runtime_ref.release_id
                or audit.data_profile_id
                != self.runtime_ref.runtime_data_profile_id
                or audit.data_profile_version
                != self.runtime_ref.runtime_data_profile_version
            ):
                raise ValueError("Evidence audit refs must match admission result refs")
        admitted_candidates = {
            item.candidate_id
            for item in self.decisions
            if item.outcome in {"accepted", "accepted_with_limitation"}
        }
        item_ids = [item.evidence_id for item in self.items]
        item_candidates = [item.candidate.candidate_id for item in self.items]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("Governed Evidence item IDs must be unique")
        if len(item_candidates) != len(set(item_candidates)):
            raise ValueError("Governed Evidence candidates must be unique")
        if set(item_candidates) != admitted_candidates:
            raise ValueError("admitted items must match accepted Evidence decisions")
        decision_by_id = {item.decision_id: item for item in self.decisions}
        for item in self.items:
            decision = decision_by_id.get(item.admission_decision_ref)
            if decision is None or (
                item.candidate.candidate_id != decision.candidate_id
                or item.candidate.candidate_hash != decision.candidate_hash
                or item.admission_decision_hash != decision.decision_hash
                or item.provenance_assessment_ref
                != decision.provenance_assessment_ref
                or item.provenance_assessment_hash
                != decision.provenance_assessment_hash
                or item.freshness_assessment_ref != decision.freshness_assessment_ref
                or item.freshness_assessment_hash
                != decision.freshness_assessment_hash
            ):
                raise ValueError("Governed Evidence item must resolve its decision")
            candidate = item.candidate
            if (
                candidate.batch_id != self.batch_ref.artifact_id
                or candidate.batch_revision != self.batch_ref.revision
                or candidate.batch_hash != self.batch_ref.artifact_hash
                or candidate.request_ref != self.request_ref
                or candidate.plan_ref != self.plan_ref
                or candidate.scope_grant_ref != self.scope_grant_ref
                or candidate.runtime_ref != self.runtime_ref
            ):
                raise ValueError("Governed Evidence item refs must match result refs")
        call_groups = (self.empty_tool_call_ids, self.non_candidate_tool_call_ids)
        if any(len(group) != len(set(group)) for group in call_groups):
            raise ValueError("Evidence non-candidate call refs must be unique")
        if set(self.empty_tool_call_ids) & set(self.non_candidate_tool_call_ids):
            raise ValueError("Evidence non-candidate call groups must be disjoint")
        return self

    @property
    def result_hash(self) -> str:
        return canonical_sha256(self)


def default_admission_policy(
    *, policy_snapshot_version: str
) -> EvidenceAdmissionPolicy:
    return EvidenceAdmissionPolicy(
        policy_id="evidence-admission-default",
        policy_version="v1",
        required_policy_snapshot_version=policy_snapshot_version,
        maximum_data_classification="confidential",
        provenance_policy=default_provenance_policy(),
        freshness_policy=default_freshness_policy(),
    )
