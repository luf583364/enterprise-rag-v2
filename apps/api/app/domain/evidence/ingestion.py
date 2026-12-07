"""Fail-closed Evidence admission gate over EE-06 normalized candidates."""

from __future__ import annotations

from datetime import datetime

from pydantic import ValidationError

from app.domain.agent_run.evidence import GovernedEvidenceItem
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.evidence.candidates import EvidenceCandidate, PublicWebSupportContentV1
from app.domain.evidence.decisions import (
    AdmissionOutcome,
    EvidenceAdmissionAuditRecord,
    EvidenceAdmissionDecision,
    EvidenceAdmissionPolicy,
    EvidenceAdmissionResult,
)
from app.domain.evidence.freshness import FreshnessAssessment, assess_freshness
from app.domain.evidence.goal_admission import (
    GoalDocumentAdmissionResultV1,
    admit_goal_document_processing,
)
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.evidence.ports import EvidenceProcessingResult
from app.domain.evidence.provenance import ProvenanceAssessment, assess_provenance
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.domain.query_routing.hashing import canonical_sha256


class EvidenceAdmissionError(ValueError):
    """Stable boundary failure for malformed processing artifacts."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class EvidenceAdmissionGate:
    def __init__(self, policy: EvidenceAdmissionPolicy) -> None:
        self._policy = policy

    def admit(
        self,
        processing: EvidenceProcessingResult,
        *,
        assessed_at: datetime,
    ) -> EvidenceAdmissionResult:
        if assessed_at.tzinfo is None or assessed_at.utcoffset() is None:
            raise EvidenceAdmissionError("EVIDENCE_ASSESSMENT_TIME_NOT_AWARE")
        validated = self._validate_processing(processing)
        processing_hash = validated.result_hash
        items: list[GovernedEvidenceItem] = []
        decisions: list[EvidenceAdmissionDecision] = []
        audits: list[EvidenceAdmissionAuditRecord] = []
        for candidate in validated.candidates:
            provenance = assess_provenance(
                candidate,
                self._policy.provenance_policy,
                assessed_at=assessed_at,
            )
            freshness = assess_freshness(
                candidate,
                self._policy.freshness_policy,
                assessed_at=assessed_at,
            )
            outcome, reasons = self._decide(
                candidate,
                provenance,
                freshness,
                assessed_at=assessed_at,
            )
            decision, audit = self._records(
                validated,
                candidate,
                provenance,
                freshness,
                outcome=outcome,
                reasons=reasons,
                assessed_at=assessed_at,
                processing_hash=processing_hash,
            )
            decisions.append(decision)
            audits.append(audit)
            if outcome != "rejected":
                items.append(
                    GovernedEvidenceItem(
                        evidence_id=f"evidence-{decision.decision_id.removeprefix('decision-')}",
                        candidate=candidate,
                        admission_decision_ref=decision.decision_id,
                        admission_decision_hash=decision.decision_hash,
                        provenance_assessment_ref=provenance.assessment_id,
                        provenance_assessment_hash=provenance.assessment_hash,
                        freshness_assessment_ref=freshness.assessment_id,
                        freshness_assessment_hash=freshness.assessment_hash,
                        admission_limitation_codes=(
                            reasons if outcome == "accepted_with_limitation" else ()
                        ),
                    )
                )
        return EvidenceAdmissionResult(
            processing_result_hash=processing_hash,
            batch_ref=validated.batch_ref,
            request_ref=validated.request_ref,
            plan_ref=validated.plan_ref,
            scope_grant_ref=validated.scope_grant_ref,
            runtime_ref=validated.runtime_ref,
            candidate_ids=tuple(item.candidate_id for item in validated.candidates),
            items=tuple(items),
            decisions=tuple(decisions),
            audit_records=tuple(audits),
            empty_tool_call_ids=validated.empty_tool_call_ids,
            non_candidate_tool_call_ids=validated.non_candidate_tool_call_ids,
        )

    @staticmethod
    def _validate_processing(
        processing: EvidenceProcessingResult,
    ) -> EvidenceProcessingResult:
        try:
            return EvidenceProcessingResult.model_validate(processing.model_dump())
        except ValidationError as exc:
            raise EvidenceAdmissionError("MALFORMED_EVIDENCE_PROCESSING_RESULT") from exc

    def _decide(
        self,
        candidate: EvidenceCandidate,
        provenance: ProvenanceAssessment,
        freshness: FreshnessAssessment,
        *,
        assessed_at: datetime,
    ) -> tuple[AdmissionOutcome, tuple[str, ...]]:
        return decide_evidence_admission(
            policy=self._policy,
            policy_snapshot_version=candidate.runtime_ref.policy_snapshot_version,
            grant_expires_at=candidate.scope_grant_ref.expires_at,
            data_classification=candidate.data_classification,
            provenance=provenance,
            freshness=freshness,
            warning_codes=candidate.warning_codes,
            limitation_codes=candidate.limitation_codes,
            content=candidate.content,
            assessed_at=assessed_at,
        )

    def admit_goal_documents(
        self,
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
        assessed_at: datetime,
    ) -> GoalDocumentAdmissionResultV1:
        """Goal-only admission; old Evidence input/output contracts stay unchanged."""
        return admit_goal_document_processing(
            processing,
            admission_context=admission_context,
            batch=batch,
            grant=grant,
            route=route,
            scopes=scopes,
            policy=self._policy,
            assessed_at=assessed_at,
        )

    def _records(
        self,
        processing: EvidenceProcessingResult,
        candidate: EvidenceCandidate,
        provenance: ProvenanceAssessment,
        freshness: FreshnessAssessment,
        *,
        processing_hash: str,
        outcome: AdmissionOutcome,
        reasons: tuple[str, ...],
        assessed_at: datetime,
    ) -> tuple[EvidenceAdmissionDecision, EvidenceAdmissionAuditRecord]:
        fingerprint = canonical_sha256(
            {
                "processing_result_hash": processing_hash,
                "candidate_hash": candidate.candidate_hash,
                "policy_hash": self._policy.policy_hash,
                "provenance_hash": provenance.assessment_hash,
                "freshness_hash": freshness.assessment_hash,
                "outcome": outcome,
                "reasons": reasons,
                "decided_at": assessed_at.isoformat(),
            }
        )
        decision_id = f"decision-{fingerprint[:24]}"
        audit_id = f"evidence-audit-{fingerprint[24:48]}"
        decision = EvidenceAdmissionDecision(
            decision_id=decision_id,
            candidate_id=candidate.candidate_id,
            candidate_hash=candidate.candidate_hash,
            outcome=outcome,
            reason_codes=reasons,
            audit_ref=audit_id,
            provenance_assessment_ref=provenance.assessment_id,
            provenance_assessment_hash=provenance.assessment_hash,
            freshness_assessment_ref=freshness.assessment_id,
            freshness_assessment_hash=freshness.assessment_hash,
            data_classification=candidate.data_classification,
            policy_id=self._policy.policy_id,
            policy_version=self._policy.policy_version,
            policy_hash=self._policy.policy_hash,
            decided_at=assessed_at,
        )
        audit = EvidenceAdmissionAuditRecord(
            audit_id=audit_id,
            decision_id=decision_id,
            request_id=processing.request_ref.request_id,
            trace_id=processing.request_ref.trace_id,
            actor_id=processing.request_ref.actor_id,
            workspace=processing.request_ref.workspace,
            batch_ref=processing.batch_ref,
            candidate_id=candidate.candidate_id,
            candidate_hash=candidate.candidate_hash,
            tool_call_id=candidate.tool_call_id,
            node_id=candidate.node_id,
            grant_id=processing.scope_grant_ref.grant_id,
            grant_hash=processing.scope_grant_ref.grant_hash,
            policy_proof_hash=candidate.policy_proof_hash,
            policy_snapshot_version=processing.runtime_ref.policy_snapshot_version,
            release_id=processing.runtime_ref.release_id,
            data_profile_id=processing.runtime_ref.runtime_data_profile_id,
            data_profile_version=processing.runtime_ref.runtime_data_profile_version,
            data_classification=candidate.data_classification,
            outcome=outcome,
            reason_codes=reasons,
            provenance_assessment_hash=provenance.assessment_hash,
            freshness_assessment_hash=freshness.assessment_hash,
            decided_at=assessed_at,
        )
        return decision, audit


def decide_evidence_admission(
    *,
    policy: EvidenceAdmissionPolicy,
    policy_snapshot_version: str,
    grant_expires_at: datetime,
    data_classification: str,
    provenance: ProvenanceAssessment,
    freshness: FreshnessAssessment,
    warning_codes: tuple[str, ...],
    limitation_codes: tuple[str, ...],
    content: object,
    assessed_at: datetime,
) -> tuple[AdmissionOutcome, tuple[str, ...]]:
    rejection_reasons: list[str] = []
    limitation_reasons: list[str] = []
    if policy_snapshot_version != policy.required_policy_snapshot_version:
        rejection_reasons.append("EVIDENCE_POLICY_SNAPSHOT_MISMATCH")
    if grant_expires_at <= assessed_at:
        rejection_reasons.append("SCOPE_GRANT_EXPIRED_AT_ADMISSION")
    if data_classification == "restricted":
        rejection_reasons.append("RESTRICTED_EVIDENCE_REQUIRES_RESTRICTED_PATH")
    elif _classification_rank(data_classification) > _classification_rank(
        policy.maximum_data_classification
    ):
        rejection_reasons.append("EVIDENCE_DATA_CLASSIFICATION_NOT_ALLOWED")
    if provenance.status == "rejected":
        rejection_reasons.extend(provenance.reason_codes)
    if freshness.admission_effect == "reject":
        rejection_reasons.extend(freshness.reason_codes)
    elif freshness.admission_effect == "accept_with_limitation":
        limitation_reasons.extend(freshness.reason_codes)
    if warning_codes:
        limitation_reasons.append("CANDIDATE_WARNINGS_PRESENT")
        limitation_reasons.extend(warning_codes)
    if limitation_codes:
        limitation_reasons.append("CANDIDATE_LIMITATIONS_PRESENT")
        limitation_reasons.extend(limitation_codes)
    if isinstance(content, PublicWebSupportContentV1):
        if content.fetch_status == "snippet_only":
            limitation_reasons.append("PUBLIC_WEB_SNIPPET_ONLY")
        elif content.fetch_status == "failed":
            limitation_reasons.extend(("PUBLIC_WEB_FETCH_FAILED", "PUBLIC_WEB_SNIPPET_ONLY"))
    if rejection_reasons:
        return "rejected", tuple(dict.fromkeys(rejection_reasons))
    if limitation_reasons:
        return "accepted_with_limitation", tuple(dict.fromkeys(limitation_reasons))
    return "accepted", ("EVIDENCE_ADMITTED",)


def _classification_rank(value: str) -> int:
    return {"internal": 0, "confidential": 1, "restricted": 2}[value]
