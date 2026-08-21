"""Build an immutable v2 Snapshot only from verified Analysis output."""

from __future__ import annotations

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV2
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.analysis_verification import (
    AnalysisSnapshotBuildResultV2,
    AnalysisSnapshotBuildResultV3,
    AnalysisVerificationResultV2,
    AnalysisVerificationResultV3,
)
from app.domain.agent_run.claims import EvidenceReferenceV2, VerifiedAnalysisSnapshotV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256


class VerifiedSnapshotBuilderV2:
    def build(
        self,
        analysis_input: AnalysisInputV1,
        verification: AnalysisVerificationResultV2,
    ) -> AnalysisSnapshotBuildResultV2:
        _validate_verification_binding(analysis_input, verification)
        verification_ref = ArtifactRef(
            artifact_id=verification.verification_result_id,
            revision=1,
            artifact_hash=verification.verification_result_hash,
        )
        if verification.outcome == "budget_exceeded":
            return _build_result(
                verification_ref,
                outcome="not_ready",
                reason_codes=("ANALYSIS_SNAPSHOT_BLOCKED_BY_BUDGET",),
            )
        if verification.outcome == "refused":
            return _build_result(
                verification_ref,
                outcome="refused",
                reason_codes=verification.reason_codes,
            )

        fingerprint = canonical_sha256(
            {
                "analysis_input_hash": analysis_input.analysis_input_hash,
                "verification_result_hash": verification.verification_result_hash,
            }
        )
        snapshot = VerifiedAnalysisSnapshotV2.create(
            verified_snapshot_id=f"verified-analysis-{fingerprint[:24]}",
            request_ref=analysis_input.request_ref,
            plan_ref=analysis_input.plan_ref,
            evidence_bundle_ref=analysis_input.evidence_bundle_ref,
            sufficiency_decision_ref=analysis_input.sufficiency_decision_ref,
            directive_id=analysis_input.directive.directive_id,
            verified_claims=verification.verified_claims,
            rejected_claims=verification.rejected_claims,
            comparison_matrices=verification.comparison_matrices,
            calculations=verification.calculations,
            evidence_refs=verification.evidence_refs,
            limitations=verification.limitations,
            data_as_of=verification.data_as_of,
        )
        return _build_result(
            verification_ref,
            outcome="built",
            snapshot=snapshot,
            reason_codes=("ANALYSIS_SNAPSHOT_BUILT",),
        )

    def build_v3(
        self,
        analysis_input: AnalysisInputV2,
        candidates: AnalysisCandidateSetV2,
        verification: AnalysisVerificationResultV3,
    ) -> AnalysisSnapshotBuildResultV3:
        """Build V3 only from the deterministic V2 fact verifier result."""

        verification = AnalysisVerificationResultV3.model_validate(
            verification.model_dump(mode="python", round_trip=True)
        )
        resolved = analysis_input
        resolved_candidates = candidates
        if verification.analysis_input_ref != resolved.to_ref():
            raise ValueError("Analysis V3 Verification input ref mismatch")
        if verification.candidate_set_ref != resolved_candidates.to_ref():
            raise ValueError("Analysis V3 Verification Candidate Set ref mismatch")
        if verification.outcome == "budget_exceeded":
            return _build_result_v3(
                verification,
                outcome="not_ready",
                reason_codes=("ANALYSIS_V3_SNAPSHOT_BLOCKED_BY_BUDGET",),
            )
        if verification.outcome == "refused":
            return _build_result_v3(
                verification,
                outcome="refused",
                reason_codes=verification.reason_codes,
            )
        expected_evidence = tuple(
            EvidenceReferenceV2(
                evidence_id=item.evidence_id,
                evidence_hash=item.evidence_hash,
                requirement_id=item.candidate.requirement_id,
            )
            for item in resolved.evidence.items
        )
        if verification.evidence_refs != expected_evidence:
            raise ValueError("Analysis V3 Verification Evidence closure mismatch")
        expected_data_as_of = resolved.evidence_data_as_of()
        if verification.data_as_of != expected_data_as_of:
            raise ValueError("Analysis V3 Verification data_as_of mismatch")
        if not set(resolved.limitations) <= set(verification.limitations):
            raise ValueError("Analysis V3 Verification dropped input limitations")
        fingerprint = canonical_sha256(
            {
                "analysis_input_ref": resolved.to_ref().model_dump(mode="json"),
                "verification_ref": verification.to_ref().model_dump(mode="json"),
            }
        )
        snapshot = VerifiedAnalysisSnapshotV3.create_from_analysis_input(
            analysis_input=resolved,
            candidates=resolved_candidates,
            verification_result_ref=verification.to_ref(),
            verified_snapshot_id=f"verified-analysis-{fingerprint[:24]}",
        )
        return _build_result_v3(
            verification,
            outcome="built",
            snapshot=snapshot,
            reason_codes=("ANALYSIS_V3_SNAPSHOT_BUILT",),
        )


def _validate_verification_binding(
    analysis_input: AnalysisInputV1,
    verification: AnalysisVerificationResultV2,
) -> None:
    expected = ArtifactRef(
        artifact_id=analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=analysis_input.analysis_input_hash,
    )
    if verification.analysis_input_ref != expected:
        raise ValueError("Analysis Verification input ref mismatch")
    if verification.analysis_input_hash != analysis_input.analysis_input_hash:
        raise ValueError("Analysis Verification input hash mismatch")


def _build_result(
    verification_ref: ArtifactRef,
    *,
    outcome: str,
    reason_codes: tuple[str, ...],
    snapshot: VerifiedAnalysisSnapshotV2 | None = None,
) -> AnalysisSnapshotBuildResultV2:
    fingerprint = canonical_sha256(
        {
            "verification_ref": verification_ref.model_dump(mode="json"),
            "outcome": outcome,
            "snapshot_hash": snapshot.snapshot_hash if snapshot is not None else None,
            "reason_codes": reason_codes,
        }
    )
    return AnalysisSnapshotBuildResultV2(
        build_result_id=f"analysis-snapshot-build-{fingerprint[:24]}",
        verification_result_ref=verification_ref,
        outcome=outcome,
        snapshot=snapshot,
        reason_codes=reason_codes,
    )


def _build_result_v3(
    verification: AnalysisVerificationResultV3,
    *,
    outcome: str,
    reason_codes: tuple[str, ...],
    snapshot: VerifiedAnalysisSnapshotV3 | None = None,
) -> AnalysisSnapshotBuildResultV3:
    fingerprint = canonical_sha256(
        {
            "verification_ref": verification.to_ref().model_dump(mode="json"),
            "outcome": outcome,
            "snapshot_hash": snapshot.snapshot_hash if snapshot is not None else None,
            "reason_codes": reason_codes,
        }
    )
    return AnalysisSnapshotBuildResultV3(
        build_result_id=f"analysis-snapshot-build-{fingerprint[:24]}",
        verification_result_ref=verification.to_ref(),
        outcome=outcome,
        snapshot=snapshot,
        reason_codes=reason_codes,
    )
