"""Project verified Analysis output into checkpoint-safe orchestration state."""

from __future__ import annotations

from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV1
from app.domain.agent_run.analysis_verification import (
    AnalysisNextActionV1,
    AnalysisSnapshotBuildResultV2,
    AnalysisStateProjectionV1,
    AnalysisVerificationResultV2,
)
from app.domain.agent_run.execution_result import ArtifactRef


def project_analysis_state(
    candidates: AnalysisCandidateSetV1,
    verification: AnalysisVerificationResultV2,
    snapshot_result: AnalysisSnapshotBuildResultV2,
    *,
    idempotency_key: str,
) -> AnalysisStateProjectionV1:
    candidate_ref = ArtifactRef(
        artifact_id=candidates.candidate_set_id,
        revision=1,
        artifact_hash=candidates.candidate_set_hash,
    )
    verification_ref = ArtifactRef(
        artifact_id=verification.verification_result_id,
        revision=1,
        artifact_hash=verification.verification_result_hash,
    )
    if verification.candidate_set_ref != candidate_ref:
        raise ValueError("Analysis state Candidate Set ref mismatch")
    if snapshot_result.verification_result_ref != verification_ref:
        raise ValueError("Analysis state Verification Result ref mismatch")
    snapshot_ref = (
        ArtifactRef(
            artifact_id=snapshot_result.snapshot.verified_snapshot_id,
            revision=1,
            artifact_hash=snapshot_result.snapshot.snapshot_hash,
        )
        if snapshot_result.snapshot is not None
        else None
    )
    action = {
        "verified": "continue_to_delivery",
        "verified_with_limitations": "continue_to_delivery_limited",
        "budget_exceeded": "return_to_analysis_input",
        "refused": "refuse",
    }[verification.outcome]
    return AnalysisStateProjectionV1(
        idempotency_key=idempotency_key,
        analysis_input_ref=verification.analysis_input_ref,
        candidate_set_ref=candidate_ref,
        verification_result_ref=verification_ref,
        snapshot_ref=snapshot_ref,
        outcome=verification.outcome,
        next_action=AnalysisNextActionV1(
            action=action,
            reason_code=verification.reason_codes[0],
            target_ref=(
                snapshot_result.snapshot.verified_snapshot_id
                if snapshot_result.snapshot is not None
                else verification.verification_result_id
            ),
        ),
        verified_claim_count=len(verification.verified_claims),
        rejected_claim_count=len(verification.rejected_claims),
        comparison_matrix_count=len(verification.comparison_matrices),
        limitation_count=len(verification.limitations),
        reason_codes=verification.reason_codes,
    )
