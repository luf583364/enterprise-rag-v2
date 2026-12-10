"""Goal document admission using the existing Evidence policy algorithms."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import (
    Freshness,
    RuntimeRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.decisions import AdmissionOutcome, EvidenceAdmissionPolicy
from app.domain.evidence.freshness import FreshnessAssessment, assess_freshness
from app.domain.evidence.freshness import (
    DOCUMENT_CONTENT_DATE_UNREVIEWED,
    is_undated_document_content,
)
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.evidence.provenance import ProvenanceAssessment, assess_provenance
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1


@dataclass(frozen=True, slots=True)
class _GoalAssessmentCandidate:
    """Only the shared assessors' input fields; never a legacy Grant adapter."""

    candidate_id: str
    candidate_hash: str
    candidate_kind: Literal["document_support"]
    content: DocumentSupportContent
    runtime_ref: RuntimeRef
    provenance: tuple[SourceProvenance, ...]
    freshness: Freshness
    warning_codes: tuple[str, ...]
    limitation_codes: tuple[str, ...]


class GoalDocumentAdmissionDecisionV1(ContractModel):
    candidate_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId
    node_id: ContractId
    candidate_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: AdmissionOutcome
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    policy_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance_assessment: ProvenanceAssessment
    freshness_assessment: FreshnessAssessment
    assessed_at: datetime


class DocumentDateProof(Protocol):
    freshness: Freshness
    temporal_scope: TemporalScope


def admits_undated_document_content(
    decision: GoalDocumentAdmissionDecisionV1, proof: DocumentDateProof
) -> bool:
    return (
        decision.outcome == "accepted_with_limitation"
        and decision.provenance_assessment.status == "verified"
        and decision.freshness_assessment.admission_effect == "accept_with_limitation"
        and is_undated_document_content(proof.freshness, proof.temporal_scope)
        and set(decision.reason_codes)
        == {DOCUMENT_CONTENT_DATE_UNREVIEWED, "FRESHNESS_UNKNOWN_NOT_COVERED"}
    )


class GoalDocumentAdmissionResultV1(ContractModel):
    schema_version: Literal["goal-document-admission-result.v1"] = (
        "goal-document-admission-result.v1"
    )
    processing_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decisions: tuple[GoalDocumentAdmissionDecisionV1, ...]
    admitted_candidate_ids: tuple[ContractId, ...]
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentAdmissionResultV1":
        payload = {"schema_version": "goal-document-admission-result.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        ids = [item.candidate_id for item in self.decisions]
        if len(ids) != len(set(ids)) or self.admitted_candidate_ids != tuple(
            item.candidate_id for item in self.decisions if item.outcome != "rejected"
        ):
            raise ValueError("Goal admission decisions do not close")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("Goal admission result hash mismatch")
        return self


def admit_goal_document_processing(
    processing: GoalDocumentProcessingV1,
    *,
    admission_context: GoalDocumentAdmissionContextV1
    | GoalDocumentAdmissionContextV2
    | GoalDocumentAdmissionContextV3
    | GoalDocumentAdmissionContextV4
    | GoalDocumentAdmissionContextV5
    | GoalDocumentAdmissionContextV6,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2 | GoalKnowledgeSupplementBatchV1,
    grant: AuthorizedScopeGrantV3,
    route: RoutePlanV3,
    scopes: tuple[GoalKnowledgeScopeV1, ...],
    policy: EvidenceAdmissionPolicy,
    assessed_at: datetime,
) -> GoalDocumentAdmissionResultV1:
    """No old Bundle conversion, no tool call, and no claim of requirement coverage."""
    if assessed_at.tzinfo is None or assessed_at.utcoffset() is None:
        raise ValueError("GOAL_ADMISSION_CLOCK_INVALID")
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if not grant.issued_at <= assessed_at < expiry:
        raise ValueError("GOAL_ADMISSION_AUTHORIZATION_EXPIRED")
    admission_context.require_processing(
        processing,
        batch=batch,
        grant=grant,
        route=route,
        scopes=scopes,
    )
    if type(admission_context) is GoalDocumentAdmissionContextV4:
        admission_context.require_current_original_proof(
            batch=batch,
            grant=grant,
            route=route,
            scopes=scopes,
            assessed_at=assessed_at,
        )
    from app.domain.evidence.ingestion import decide_evidence_admission

    proof_by_id = {item.candidate_id: item for item in admission_context.items}
    decisions = []
    for candidate in processing.candidates:
        proof = proof_by_id[candidate.candidate_id]
        assessed = _GoalAssessmentCandidate(
            candidate_id=candidate.candidate_id,
            candidate_hash=canonical_sha256(
                {
                    "candidate": candidate.model_dump(mode="json"),
                    "proof": proof.model_dump(mode="json"),
                }
            ),
            candidate_kind="document_support",
            content=candidate.content,
            runtime_ref=admission_context.runtime_ref,
            provenance=(proof.provenance,),
            freshness=proof.freshness,
            warning_codes=(),
            limitation_codes=candidate.limitation_codes,
        )
        provenance = assess_provenance(assessed, policy.provenance_policy, assessed_at=assessed_at)
        freshness = assess_freshness(assessed, policy.freshness_policy, assessed_at=assessed_at)
        outcome, reasons = decide_evidence_admission(
            policy=policy,
            policy_snapshot_version=assessed.runtime_ref.policy_snapshot_version,
            grant_expires_at=expiry,
            data_classification=proof.policy_proof.output_classification,
            provenance=provenance,
            freshness=freshness,
            warning_codes=assessed.warning_codes,
            limitation_codes=assessed.limitation_codes,
            content=assessed.content,
            assessed_at=assessed_at,
        )
        decisions.append(
            GoalDocumentAdmissionDecisionV1(
                candidate_id=candidate.candidate_id,
                goal_id=candidate.goal_id,
                requirement_id=candidate.requirement_id,
                node_id=candidate.node_id,
                candidate_hash=assessed.candidate_hash,
                outcome=outcome,
                reason_codes=reasons,
                policy_hash=policy.policy_hash,
                policy_proof_hash=proof.policy_proof.proof_hash,
                provenance_assessment=provenance,
                freshness_assessment=freshness,
                assessed_at=assessed_at,
            )
        )
    return GoalDocumentAdmissionResultV1.build(
        processing_hash=processing.result_hash,
        context_hash=admission_context.content_hash,
        route_hash=canonical_sha256(route),
        decisions=tuple(decisions),
        admitted_candidate_ids=tuple(
            item.candidate_id for item in decisions if item.outcome != "rejected"
        ),
    )
