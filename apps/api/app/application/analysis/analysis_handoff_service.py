"""Deterministic Evidence -> Analysis handoff preparation."""

from __future__ import annotations

from app.domain.agent_run.analysis import (
    AnalysisHandoffDecision,
    AnalysisHandoffOutcome,
    AnalysisInputV1,
    SufficiencyDecisionRef,
)
from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffDecisionV2,
    AnalysisHandoffRequestV1,
    AnalysisHandoffRequestV2,
    AnalysisHandoffResultV1,
    AnalysisHandoffResultV2,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256


class AnalysisHandoffService:
    """Build a closed Analysis input without touching tools or framework state."""

    def prepare(self, request: AnalysisHandoffRequestV1) -> AnalysisHandoffResultV1:
        outcome, reason_codes = _classify_handoff(request)
        analysis_input = (
            _build_analysis_input(request, limited=outcome == "accepted_with_limitations")
            if outcome in {"accepted", "accepted_with_limitations"}
            else None
        )
        input_ref = (
            ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            )
            if analysis_input is not None
            else None
        )
        bundle = request.evidence
        decision_ref = SufficiencyDecisionRef(
            decision_id=request.sufficiency_decision.decision_id,
            decision_hash=request.sufficiency_decision.decision_hash,
        )
        decision_fingerprint = canonical_sha256(
            {
                "idempotency_key": request.idempotency_key,
                "request_hash": request.request_hash,
                "outcome": outcome,
                "reason_codes": reason_codes,
                "analysis_input_ref": (
                    input_ref.model_dump(mode="json") if input_ref is not None else None
                ),
            }
        )
        handoff_decision = AnalysisHandoffDecision(
            handoff_decision_id=f"analysis-handoff-{decision_fingerprint[:24]}",
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            evidence_bundle_ref=_bundle_ref(bundle),
            sufficiency_decision_ref=decision_ref,
            analysis_input_ref=input_ref,
            outcome=outcome,
            reason_codes=reason_codes,
            decided_at=request.handoff_at,
        )
        return AnalysisHandoffResultV1(
            idempotency_key=request.idempotency_key,
            request_hash=request.request_hash,
            decision=handoff_decision,
            analysis_input=analysis_input,
        )


class AnalysisHandoffServiceV2:
    """Prepare the self-verifying v2 handoff without runtime side effects."""

    def prepare(self, request: AnalysisHandoffRequestV2) -> AnalysisHandoffResultV2:
        outcome, reason_codes = _classify_handoff(request)
        analysis_input = (
            _build_analysis_input(request, limited=outcome == "accepted_with_limitations")
            if outcome in {"accepted", "accepted_with_limitations"}
            else None
        )
        input_ref = (
            ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            )
            if analysis_input is not None
            else None
        )
        bundle = request.evidence
        sufficiency_ref = SufficiencyDecisionRef(
            decision_id=request.sufficiency_decision.decision_id,
            decision_hash=request.sufficiency_decision.decision_hash,
        )
        request_ref = request.to_ref()
        directive_decision_ref = request.directive_decision.to_ref()
        decision_fingerprint = canonical_sha256(
            {
                "idempotency_key": request.idempotency_key,
                "handoff_request_ref": request_ref.model_dump(mode="json"),
                "directive_decision_ref": directive_decision_ref.model_dump(mode="json"),
                "outcome": outcome,
                "reason_codes": reason_codes,
                "analysis_input_ref": (
                    input_ref.model_dump(mode="json") if input_ref is not None else None
                ),
            }
        )
        handoff_decision = AnalysisHandoffDecisionV2(
            handoff_decision_id=f"analysis-handoff-v2-{decision_fingerprint[:24]}",
            handoff_request_ref=request_ref,
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            directive_decision_ref=directive_decision_ref,
            directive_ref=request.directive.to_ref(),
            evidence_bundle_ref=_bundle_ref(bundle),
            sufficiency_decision_ref=sufficiency_ref,
            analysis_input_ref=input_ref,
            outcome=outcome,
            reason_codes=reason_codes,
            decided_at=request.handoff_at,
        )
        result_fingerprint = canonical_sha256(
            {
                "idempotency_key": request.idempotency_key,
                "handoff_request_ref": request_ref.model_dump(mode="json"),
                "decision_hash": handoff_decision.decision_hash,
            }
        )
        return AnalysisHandoffResultV2.create(
            handoff_result_id=f"analysis-handoff-result-v2-{result_fingerprint[:24]}",
            idempotency_key=request.idempotency_key,
            handoff_request_ref=request_ref,
            decision=handoff_decision,
            analysis_input=analysis_input,
        )


def _classify_handoff(
    request: AnalysisHandoffRequestV1 | AnalysisHandoffRequestV2,
) -> tuple[AnalysisHandoffOutcome, tuple[str, ...]]:
    decision = request.sufficiency_decision
    if request.handoff_at >= request.evidence.scope_grant_ref.expires_at:
        return "refused", ("ANALYSIS_SCOPE_GRANT_EXPIRED",)
    if not _directive_is_covered(request):
        return "refused", ("ANALYSIS_DIRECTIVE_EXCEEDS_EVIDENCE_REQUIREMENTS",)
    if decision.outcome == "sufficient":
        return "accepted", ("ANALYSIS_HANDOFF_ACCEPTED",)
    if decision.outcome == "stop_with_limitations":
        return "accepted_with_limitations", (
            "ANALYSIS_HANDOFF_ACCEPTED_WITH_LIMITATIONS",
            *decision.reason_codes,
        )
    if decision.outcome == "delta_required":
        return "not_ready", (
            "ANALYSIS_HANDOFF_NOT_READY",
            *decision.reason_codes,
        )
    return "refused", ("ANALYSIS_HANDOFF_REFUSED", *decision.reason_codes)


def _directive_is_covered(
    request: AnalysisHandoffRequestV1 | AnalysisHandoffRequestV2,
) -> bool:
    directive = request.directive
    if directive.analysis_kind == "document_analysis":
        attachment_requirements = tuple(
            requirement
            for requirement in request.evidence.requirements
            if requirement.evidence_kind == "temporary_attachment"
        )
        if not attachment_requirements:
            return False
        requirement_subjects = {
            subject_ref
            for requirement in attachment_requirements
            for subject_ref in requirement.subject_refs
        }
        return set(directive.subject_refs) == requirement_subjects
    if directive.analysis_kind != "comparison":
        return True
    requirement_subjects = {
        subject_ref
        for requirement in request.evidence.requirements
        for subject_ref in requirement.subject_refs
    }
    return set(directive.subject_refs) <= requirement_subjects


def _build_analysis_input(
    request: AnalysisHandoffRequestV1 | AnalysisHandoffRequestV2,
    *,
    limited: bool,
) -> AnalysisInputV1:
    bundle = request.evidence
    decision = request.sufficiency_decision
    request_fingerprint = (
        {"handoff_request_hash": request.content_hash}
        if isinstance(request, AnalysisHandoffRequestV2)
        else {"request_hash": request.request_hash}
    )
    fingerprint = canonical_sha256(
        {
            "idempotency_key": request.idempotency_key,
            **request_fingerprint,
            "bundle_hash": bundle.bundle_hash,
            "decision_hash": decision.decision_hash,
            "directive": request.directive.model_dump(mode="json"),
            "budget": request.budget.model_dump(mode="json"),
        }
    )
    if not limited:
        limitations = ()
    else:
        attachment_limitations = (
            tuple(
                code
                for item in bundle.items
                for code in (
                    *item.candidate.limitation_codes,
                    *item.admission_limitation_codes,
                )
            )
            if request.directive.analysis_kind == "document_analysis"
            else ()
        )
        limitations = tuple(
            dict.fromkeys(
                (
                    *request.limitations,
                    *decision.reason_codes,
                    *(attachment_limitations),
                )
            )
        )
    return AnalysisInputV1(
        analysis_input_id=f"analysis-input-{fingerprint[:24]}",
        request_ref=bundle.request_ref,
        plan_ref=bundle.plan_ref,
        scope_grant_ref=bundle.scope_grant_ref,
        runtime_ref=bundle.runtime_ref,
        evidence_bundle_ref=_bundle_ref(bundle),
        evidence_bundle_hash=bundle.bundle_hash,
        sufficiency_decision_ref=SufficiencyDecisionRef(
            decision_id=decision.decision_id,
            decision_hash=decision.decision_hash,
        ),
        sufficiency_decision=decision,
        directive=request.directive,
        evidence=bundle,
        handoff_mode=("limited" if limited else "full"),
        limitations=limitations,
        budget=request.budget,
        handoff_at=request.handoff_at,
    )


def _bundle_ref(bundle) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )
