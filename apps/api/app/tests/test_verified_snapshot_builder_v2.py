from app.application.analysis.analysis_state_projector import project_analysis_state
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.tests._analysis_v2_fixtures import (
    comparison_input,
    metric_envelope,
    requirement,
)


def test_verified_snapshot_and_state_projection_are_deterministic() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="gq",
                subjects=("GQ3522",),
                requirement_id="req-gq",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
            metric_envelope(
                suffix="gm",
                subjects=("GM3035",),
                requirement_id="req-gm",
                metric_id="strength",
                value=3000,
                unit="MPa",
            ),
        ),
        requirements=(
            requirement("req-gq", ("GQ3522",)),
            requirement("req-gm", ("GM3035",)),
        ),
    )
    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    verification = ClaimVerifierV2().verify(analysis_input, candidates)
    builder = VerifiedSnapshotBuilderV2()

    first = builder.build(analysis_input, verification)
    replay = builder.build(analysis_input, verification)
    projection = project_analysis_state(
        candidates,
        verification,
        first,
        idempotency_key="analysis-state:req-1",
    )

    assert first == replay
    assert first.outcome == "built"
    assert first.snapshot is not None
    assert first.snapshot.snapshot_hash == replay.snapshot.snapshot_hash
    assert projection.next_action.action == "continue_to_delivery"
    checkpoint_fields = type(projection).model_fields
    assert "verified_claims" not in checkpoint_fields
    assert "comparison_matrices" not in checkpoint_fields
    assert "evidence" not in checkpoint_fields


def test_budget_excess_produces_not_ready_state_without_partial_snapshot() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="both",
                subjects=("GQ3522", "GM3035"),
                requirement_id="req-both",
                metric_id="strength",
                value=3500,
            ),
        ),
        requirements=(requirement("req-both", ("GQ3522", "GM3035")),),
        dimensions=("strength", "modulus"),
        max_cells=1,
    )
    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    verification = ClaimVerifierV2().verify(analysis_input, candidates)
    snapshot_result = VerifiedSnapshotBuilderV2().build(
        analysis_input,
        verification,
    )
    projection = project_analysis_state(
        candidates,
        verification,
        snapshot_result,
        idempotency_key="analysis-state:budget",
    )

    assert verification.outcome == "budget_exceeded"
    assert verification.verified_claims == ()
    assert verification.comparison_matrices == ()
    assert snapshot_result.outcome == "not_ready"
    assert snapshot_result.snapshot is None
    assert projection.snapshot_ref is None
    assert projection.next_action.action == "return_to_analysis_input"
