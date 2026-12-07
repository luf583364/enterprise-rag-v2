import pytest
from threading import Barrier, Lock
from pydantic import ValidationError

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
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
    attachment_input,
    comparison_input,
    metric_envelope,
    requirement,
)


def test_verifier_accepts_attachment_chunk_as_exact_excerpt_evidence() -> None:
    analysis_input = attachment_input()
    candidates = StructuralAnalysisStrategy().propose(analysis_input)

    verification = ClaimVerifierV2().verify(analysis_input, candidates)

    assert verification.outcome == "verified_with_limitations"
    assert len(verification.verified_claims) == 1
    assert verification.rejected_claims == ()
    assert (
        verification.verified_claims[0].verification_reason_code
        == "ANALYSIS_EXACT_EXCERPT_VERIFIED"
    )
    assert verification.verified_claims[0].evidence_refs[0].evidence_id == (
        analysis_input.evidence.items[0].evidence_id
    )
    assert "ANALYSIS_DATA_AS_OF_UNKNOWN" in verification.limitations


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


def _scope_for(item) -> ClaimScopeV2:
    candidate = item.candidate
    return ClaimScopeV2(
        subject_refs=candidate.subject_refs,
        entity_refs=candidate.entity_refs,
        period_start=candidate.temporal_scope.period_start,
        period_end=candidate.temporal_scope.period_end,
        data_as_of=candidate.freshness.data_as_of,
    )


def _semantic_claim(
    item,
    *,
    claim_id: str = "semantic-claim",
    evidence_ids: tuple[str, ...] | None = None,
    premise_claim_ids: tuple[str, ...] = (),
) -> CandidateClaimV1:
    return CandidateClaimV1(
        claim_id=claim_id,
        statement_kind="inference" if premise_claim_ids else "fact",
        text=f"Semantic statement for {claim_id}.",
        scope=_scope_for(item),
        evidence_ids=evidence_ids or (item.evidence_id,),
        verification_mode="semantic_entailment",
        premise_claim_ids=premise_claim_ids,
    )


def _candidate_set(analysis_input, claims: tuple[CandidateClaimV1, ...]) -> AnalysisCandidateSetV1:
    structural = StructuralAnalysisStrategy().propose(analysis_input)
    return AnalysisCandidateSetV1(
        candidate_set_id="semantic-hardening-candidates",
        analysis_input_ref=structural.analysis_input_ref,
        analysis_input_hash=structural.analysis_input_hash,
        strategy_ref=structural.strategy_ref,
        outcome="ready",
        claims=claims,
        budget_usage=AnalysisBudgetUsageV1(
            required_claims=len(claims),
            produced_claims=len(claims),
            required_comparison_cells=0,
            produced_comparison_cells=0,
            elapsed_ms=0,
        ),
        reason_codes=("ANALYSIS_SEMANTIC_CANDIDATE_READY",),
    )


class _SemanticVerifier:
    verifier_id = "semantic-test-verifier"
    verifier_version = "v1"

    def __init__(self, decision: SemanticVerificationDecisionV1) -> None:
        self.decision = decision
        self.calls: list[str] = []
        self.timeouts: list[int | None] = []

    def verify(self, claim, evidence, *, timeout_ms: int | None = None):
        del evidence
        self.calls.append(claim.claim_id)
        self.timeouts.append(timeout_ms)
        return self.decision


def test_parallel_semantic_verification_preserves_order_and_verified_premises():
    analysis_input = attachment_input()
    item = analysis_input.evidence.items[0]
    facts = tuple(_semantic_claim(item, claim_id=f"fact-{n}") for n in range(4))
    conclusion = _semantic_claim(item, claim_id="conclusion", premise_claim_ids=("fact-0",))
    blocked = _semantic_claim(item, claim_id="blocked", premise_claim_ids=("fact-3",))
    barrier = Barrier(4, timeout=3)
    completed: set[str] = set()
    calls: list[str] = []
    lock = Lock()

    class Verifier:
        def verify(self, claim, evidence, *, timeout_ms=None):
            assert evidence is analysis_input.evidence
            with lock:
                calls.append(claim.claim_id)
                assert set(claim.premise_claim_ids) <= completed
            if not claim.premise_claim_ids:
                barrier.wait()  # A serial implementation cannot pass this gate.
            supported = claim.claim_id != "fact-3"
            with lock:
                if supported:
                    completed.add(claim.claim_id)
            return SemanticVerificationDecisionV1(
                outcome="supported" if supported else "unsupported",
                evidence_ids=(item.evidence_id,) if supported else (),
                reason_code="TEST_VERDICT",
                verifier_id="test",
                verifier_version="v1",
            )

    result = ClaimVerifierV2(semantic_verifier=Verifier(), max_semantic_concurrency=4).verify(
        analysis_input,
        _candidate_set(analysis_input, (conclusion, *facts, blocked)),
    )
    assert [claim.claim_id for claim in result.verified_claims] == [
        "conclusion",
        "fact-0",
        "fact-1",
        "fact-2",
    ]
    assert {claim.claim_id for claim in result.rejected_claims} == {"fact-3", "blocked"}
    assert "blocked" not in calls
    assert "ANALYSIS_CANDIDATE_CLAIMS_REJECTED" in result.limitations


def test_parallel_queued_claims_share_the_original_deadline():
    analysis_input = attachment_input()
    item = analysis_input.evidence.items[0]
    claims = tuple(_semantic_claim(item, claim_id=f"fact-{n}") for n in range(8))
    now = [0]
    barrier = Barrier(4, action=lambda: now.__setitem__(0, 10_000_000), timeout=3)
    calls: list[str] = []

    class Verifier:
        def verify(self, claim, evidence, *, timeout_ms=None):
            assert timeout_ms == 10
            calls.append(claim.claim_id)
            barrier.wait()
            return SemanticVerificationDecisionV1(
                outcome="supported",
                evidence_ids=(item.evidence_id,),
                reason_code="TEST_VERDICT",
                verifier_id="test",
                verifier_version="v1",
            )

    result = ClaimVerifierV2(
        semantic_verifier=Verifier(),
        max_semantic_concurrency=4,
        monotonic_clock_ns=lambda: now[0],
    ).verify(analysis_input, _candidate_set(analysis_input, claims), deadline_ns=10_000_000)
    assert set(calls) == {f"fact-{n}" for n in range(4)}
    assert len(result.verified_claims) == 4
    assert len(result.rejected_claims) == 4
    assert {claim.reason_code for claim in result.rejected_claims} == {
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
    }
    assert "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE" in result.limitations


def _exact_strength_claim(item, *, claim_id: str, asserted_value: int) -> CandidateClaimV1:
    return CandidateClaimV1(
        claim_id=claim_id,
        statement_kind="fact",
        text=f"Strength is {asserted_value} MPa.",
        scope=_scope_for(item),
        evidence_ids=(item.evidence_id,),
        verification_mode="exact_scalar",
        metric_id="strength",
        asserted_value=asserted_value,
        unit="MPa",
    )


@pytest.mark.parametrize("deadline_ns", [None, 0])
def test_premise_interpretation_cannot_bypass_missing_verifier_or_expired_budget(deadline_ns):
    analysis_input = attachment_input()
    premise = StructuralAnalysisStrategy().propose(analysis_input).claims[0]
    interpretation = CandidateClaimV1(
        claim_id="premise-only-interpretation",
        statement_kind="inference",
        text="An additional obligation follows from this paragraph.",
        scope=premise.scope,
        evidence_ids=premise.evidence_ids,
        verification_mode="premise_bound_interpretation",
        premise_claim_ids=(premise.claim_id,),
    )
    semantic = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=premise.evidence_ids,
            reason_code="TEST_SUPPORTED",
            verifier_id="test",
            verifier_version="v1",
        )
    )
    result = ClaimVerifierV2(
        semantic_verifier=semantic if deadline_ns is not None else None,
        monotonic_clock_ns=lambda: 0,
    ).verify(
        analysis_input,
        _candidate_set(analysis_input, (interpretation, premise)),
        deadline_ns=deadline_ns,
    )
    assert [item.claim_id for item in result.verified_claims] == [premise.claim_id]
    assert [item.claim_id for item in result.rejected_claims] == [interpretation.claim_id]
    assert "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE" in result.limitations
    assert semantic.calls == []


def test_premise_interpretation_cannot_add_evidence_outside_verified_premises():
    analysis_input = _complete_input()
    first, second = analysis_input.evidence.items
    premise = _exact_strength_claim(first, claim_id="premise", asserted_value=3500)
    interpretation = _semantic_claim(
        second,
        premise_claim_ids=(premise.claim_id,),
    ).model_copy(update={"verification_mode": "premise_bound_interpretation"})
    semantic = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(second.evidence_id,),
            reason_code="TEST_SUPPORTED",
            verifier_id="test",
            verifier_version="v1",
        )
    )
    result = ClaimVerifierV2(semantic_verifier=semantic).verify(
        analysis_input,
        _candidate_set(analysis_input, (premise, interpretation)),
    )
    assert result.rejected_claims[0].reason_code == "ANALYSIS_PREMISE_EVIDENCE_MISMATCH"
    assert semantic.calls == []


def test_common_semantic_provider_exception_is_not_a_negative_evidence_judgment():
    analysis_input = attachment_input()
    premise = StructuralAnalysisStrategy().propose(analysis_input).claims[0]
    claim = _semantic_claim(analysis_input.evidence.items[0])

    class UnavailableVerifier:
        def verify(self, *args, **kwargs):
            raise TimeoutError("synthetic verifier unavailable")

    result = ClaimVerifierV2(semantic_verifier=UnavailableVerifier()).verify(
        analysis_input,
        _candidate_set(analysis_input, (premise, claim)),
    )
    assert result.outcome == "verified_with_limitations"
    assert "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE" in result.limitations
    assert "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE" in result.reason_codes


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

        def verify(self, claim, evidence, *, timeout_ms: int | None = None):
            del timeout_ms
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


def test_supported_semantic_decision_requires_evidence_and_verifier_rejects_bypass() -> None:
    with pytest.raises(ValidationError, match="supported semantic verification requires Evidence"):
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(),
            reason_code="SEMANTIC_SUPPORTED_WITHOUT_EVIDENCE",
            verifier_id="broken-semantic-verifier",
            verifier_version="v1",
        )

    analysis_input = _complete_input()
    claim = _semantic_claim(analysis_input.evidence.items[0])
    bypassed = SemanticVerificationDecisionV1.model_construct(
        outcome="supported",
        evidence_ids=(),
        reason_code="SEMANTIC_SUPPORTED_WITHOUT_EVIDENCE",
        verifier_id="broken-semantic-verifier",
        verifier_version="v1",
    )
    verification = ClaimVerifierV2(semantic_verifier=_SemanticVerifier(bypassed)).verify(
        analysis_input, _candidate_set(analysis_input, (claim,))
    )

    assert verification.outcome == "refused"
    assert verification.verified_claims == ()
    assert verification.rejected_claims[0].reason_code == (
        "ANALYSIS_SEMANTIC_VERIFIER_EMPTY_SUPPORT"
    )


def test_semantic_verifier_projects_only_approved_evidence_subset() -> None:
    analysis_input = _complete_input()
    first, second = analysis_input.evidence.items
    claim = _semantic_claim(
        first,
        evidence_ids=(first.evidence_id, second.evidence_id),
    )
    verifier = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(second.evidence_id,),
            reason_code="SEMANTIC_SUBSET_SUPPORTED",
            verifier_id=_SemanticVerifier.verifier_id,
            verifier_version=_SemanticVerifier.verifier_version,
        )
    )

    verification = ClaimVerifierV2(semantic_verifier=verifier).verify(
        analysis_input,
        _candidate_set(analysis_input, (claim,)),
    )

    assert verification.outcome == "verified"
    assert verifier.calls == [claim.claim_id]
    assert tuple(
        reference.evidence_id for reference in verification.verified_claims[0].evidence_refs
    ) == (second.evidence_id,)
    assert tuple(reference.evidence_id for reference in verification.evidence_refs) == (
        second.evidence_id,
    )


def test_semantic_claim_does_not_call_verifier_after_analysis_deadline() -> None:
    analysis_input = _complete_input()
    claim = _semantic_claim(analysis_input.evidence.items[0])
    verifier = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=claim.evidence_ids,
            reason_code="SEMANTIC_SUPPORTED",
            verifier_id=_SemanticVerifier.verifier_id,
            verifier_version=_SemanticVerifier.verifier_version,
        )
    )
    deadline_ns = 125_000_000

    verification = ClaimVerifierV2(
        semantic_verifier=verifier,
        monotonic_clock_ns=lambda: deadline_ns,
    ).verify(
        analysis_input,
        _candidate_set(analysis_input, (claim,)),
        deadline_ns=deadline_ns,
    )

    assert verification.outcome == "refused"
    assert verifier.calls == []
    assert verifier.timeouts == []
    assert verification.rejected_claims[0].reason_code == (
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED"
    )


def test_semantic_verifier_rejects_evidence_outside_candidate_scope() -> None:
    analysis_input = _complete_input()
    first, second = analysis_input.evidence.items
    claim = _semantic_claim(first)
    verifier = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(second.evidence_id,),
            reason_code="SEMANTIC_WRONG_SCOPE",
            verifier_id=_SemanticVerifier.verifier_id,
            verifier_version=_SemanticVerifier.verifier_version,
        )
    )

    verification = ClaimVerifierV2(semantic_verifier=verifier).verify(
        analysis_input,
        _candidate_set(analysis_input, (claim,)),
    )

    assert verification.outcome == "refused"
    assert verification.verified_claims == ()
    assert verification.rejected_claims[0].reason_code == (
        "ANALYSIS_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
    )


def test_semantic_claim_with_unverified_premise_never_calls_verifier() -> None:
    analysis_input = _complete_input()
    first, second = analysis_input.evidence.items
    premise = _exact_strength_claim(
        first,
        claim_id="premise-claim",
        asserted_value=9999,
    )
    semantic = _semantic_claim(
        second,
        claim_id="dependent-semantic-claim",
        premise_claim_ids=(premise.claim_id,),
    )
    verifier = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(second.evidence_id,),
            reason_code="SEMANTIC_DEPENDENCY_SUPPORTED",
            verifier_id=_SemanticVerifier.verifier_id,
            verifier_version=_SemanticVerifier.verifier_version,
        )
    )

    verification = ClaimVerifierV2(semantic_verifier=verifier).verify(
        analysis_input,
        _candidate_set(analysis_input, (semantic, premise)),
    )

    assert verification.outcome == "refused"
    assert verifier.calls == []
    rejections = {item.claim_id: item.reason_code for item in verification.rejected_claims}
    assert rejections[premise.claim_id] == "ANALYSIS_SCALAR_OR_SCOPE_NOT_BACKED"
    assert rejections[semantic.claim_id] == "ANALYSIS_PREMISE_NOT_VERIFIED"


def test_semantic_claim_waits_for_verified_premise_then_calls_verifier() -> None:
    analysis_input = _complete_input()
    first, second = analysis_input.evidence.items
    premise = _exact_strength_claim(
        first,
        claim_id="premise-claim",
        asserted_value=3500,
    )
    semantic = _semantic_claim(
        second,
        claim_id="dependent-semantic-claim",
        premise_claim_ids=(premise.claim_id,),
    )
    verifier = _SemanticVerifier(
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=(second.evidence_id,),
            reason_code="SEMANTIC_DEPENDENCY_SUPPORTED",
            verifier_id=_SemanticVerifier.verifier_id,
            verifier_version=_SemanticVerifier.verifier_version,
        )
    )

    verification = ClaimVerifierV2(semantic_verifier=verifier).verify(
        analysis_input,
        _candidate_set(analysis_input, (semantic, premise)),
    )

    assert verification.outcome == "verified"
    assert verifier.calls == [semantic.claim_id]
    verified = {item.claim_id: item for item in verification.verified_claims}
    assert semantic.claim_id in verified
    assert verified[semantic.claim_id].premise_claim_ids == (premise.claim_id,)
    assert tuple(
        reference.evidence_id for reference in verified[semantic.claim_id].evidence_refs
    ) == (second.evidence_id,)
