from app.application.claim_verifier_v2 import ClaimVerifierV2
from app.application.structural_analysis_strategy import StructuralAnalysisStrategy
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    CandidateClaimV1,
    CandidateComparisonCellV1,
)
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.agent_run.analysis_strategy_ports import (
    SemanticEntailmentVerifierPort,
)
from app.domain.agent_run.analysis_verification import (
    SemanticVerificationDecisionV1,
)
from app.tests._analysis_v2_fixtures import (
    comparison_input,
    metric_envelope,
    requirement,
)


def _complete_input():
    return comparison_input(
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


def test_verifier_preserves_complete_comparison_matrix() -> None:
    analysis_input = _complete_input()
    candidates = StructuralAnalysisStrategy().propose(analysis_input)

    verification = ClaimVerifierV2().verify(analysis_input, candidates)

    assert verification.outcome == "verified"
    assert len(verification.comparison_matrices) == 1
    assert [
        (cell.subject_ref, cell.status, cell.value)
        for cell in verification.comparison_matrices[0].cells
    ] == [
        ("GQ3522", "supported", 3500),
        ("GM3035", "supported", 3000),
    ]
    assert len(verification.evidence_refs) == 2


def test_verifier_rejects_tampered_comparison_value() -> None:
    analysis_input = _complete_input()
    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    matrix = candidates.comparison_matrices[0]
    tampered_cell = CandidateComparisonCellV1(
        **{
            **matrix.cells[0].model_dump(exclude={"schema_version", "value"}),
            "value": 9999,
        }
    )
    tampered_matrix = matrix.model_copy(update={"cells": (tampered_cell, *matrix.cells[1:])})
    tampered = AnalysisCandidateSetV1(
        **{
            **candidates.model_dump(exclude={"schema_version", "comparison_matrices"}),
            "comparison_matrices": (tampered_matrix,),
        }
    )

    verification = ClaimVerifierV2().verify(analysis_input, tampered)

    assert verification.outcome == "refused"
    assert verification.comparison_matrices == ()
    assert verification.rejected_claims[0].reason_code == ("ANALYSIS_COMPARISON_CELL_NOT_BACKED")


def test_ambiguous_subject_becomes_verified_missing_not_a_fake_value() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="ambiguous",
                subjects=("GQ3522", "GM3035"),
                requirement_id="req-both",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
        ),
        requirements=(requirement("req-both", ("GQ3522", "GM3035")),),
    )
    candidates = StructuralAnalysisStrategy().propose(analysis_input)

    verification = ClaimVerifierV2().verify(analysis_input, candidates)

    assert verification.outcome == "verified_with_limitations"
    assert all(cell.status == "missing" for cell in verification.comparison_matrices[0].cells)
    assert all(
        cell.reason_code == "ANALYSIS_AMBIGUOUS_SUBJECT_BINDING"
        for cell in verification.comparison_matrices[0].cells
    )


def test_semantic_claim_fails_closed_without_verifier_and_accepts_fake_port() -> None:
    analysis_input = _complete_input()
    structural = StructuralAnalysisStrategy().propose(analysis_input)
    evidence_item = analysis_input.evidence.items[0]
    evidence_id = evidence_item.evidence_id
    candidate = evidence_item.candidate
    semantic_claim = CandidateClaimV1(
        claim_id="semantic-claim-1",
        statement_kind="fact",
        text="GQ3522 has strong performance.",
        scope=ClaimScopeV2(
            subject_refs=candidate.subject_refs,
            entity_refs=candidate.entity_refs,
            period_start=candidate.temporal_scope.period_start,
            period_end=candidate.temporal_scope.period_end,
            data_as_of=candidate.freshness.data_as_of,
        ),
        evidence_ids=(evidence_id,),
        verification_mode="semantic_entailment",
    )
    semantic_candidates = AnalysisCandidateSetV1(
        candidate_set_id="semantic-candidates-1",
        analysis_input_ref=structural.analysis_input_ref,
        analysis_input_hash=structural.analysis_input_hash,
        strategy_ref=structural.strategy_ref,
        outcome="ready",
        claims=(semantic_claim,),
        budget_usage=AnalysisBudgetUsageV1(
            required_claims=1,
            produced_claims=1,
            required_comparison_cells=0,
            produced_comparison_cells=0,
            elapsed_ms=0,
        ),
        reason_codes=("ANALYSIS_SEMANTIC_CANDIDATE_READY",),
    )

    unavailable = ClaimVerifierV2().verify(analysis_input, semantic_candidates)

    class FakeSemanticVerifier:
        verifier_id = "fake-semantic"
        verifier_version = "v1"

        def verify(self, claim, evidence):
            assert evidence == analysis_input.evidence
            return SemanticVerificationDecisionV1(
                outcome="supported",
                evidence_ids=claim.evidence_ids,
                reason_code="FAKE_SEMANTIC_SUPPORT",
                verifier_id=self.verifier_id,
                verifier_version=self.verifier_version,
            )

    fake = FakeSemanticVerifier()
    accepted = ClaimVerifierV2(semantic_verifier=fake).verify(
        analysis_input,
        semantic_candidates,
    )

    assert unavailable.outcome == "refused"
    assert unavailable.rejected_claims[0].reason_code == ("ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE")
    assert isinstance(fake, SemanticEntailmentVerifierPort)
    assert accepted.outcome == "verified"
    assert accepted.verified_claims[0].verification_reason_code == ("FAKE_SEMANTIC_SUPPORT")
