"""Independent candidate -> ClaimVerifier -> Snapshot citation-closure regression."""

import pytest

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.tests.test_knowledge_semantic_analysis import (
    Completion,
    answer,
    knowledge_input,
    supported,
)


@pytest.mark.parametrize(
    "first,second,claim",
    [
        (
            "Employees may spend 300 CNY per night on hotels.",
            "Reimbursement requires a receipt.",
            "Employees may spend 300 CNY per night on hotels.",
        ),
        (
            "Table columns: city; manager grade; other employees. Unit: CNY per night.",
            "Table row: City A; 600; 300.",
            "Other employees in City A may spend 300 CNY per night on hotels.",
        ),
    ],
    ids=["amount-support-removed", "header-labels-removed"],
)
@pytest.mark.parametrize("complete_support", [False, True], ids=["shrunken", "complete"])
def test_final_snapshot_cannot_lose_part_of_the_candidate_reference_closure(
    first, second, claim, complete_support
):
    value = knowledge_input(first, second, query="What is the employee hotel spending limit?")
    full_ids = tuple(item.evidence_id for item in value.evidence.items)
    second_id = next(
        item.evidence_id for item in value.evidence.items if item.candidate.content.text == second
    )
    completion = Completion(
        answer(value, claim, ids=full_ids),
        supported(full_ids if complete_support else (second_id,)),
    )
    candidates = KnowledgeQuestionAnswerStrategy(completion).propose(value)
    assert candidates.outcome == "ready"
    assert candidates.claims[0].evidence_ids == full_ids
    verification = ClaimVerifierV2(
        semantic_verifier=KnowledgeSemanticEntailmentVerifier(completion)
    ).verify(value, candidates)
    snapshot = VerifiedSnapshotBuilderV2().build(value, verification)

    assert len(completion.requests) == 2
    if complete_support:
        assert verification.outcome == "verified"
        assert snapshot.snapshot is not None
        assert snapshot.snapshot.verified_claims[0].text == claim
        assert {
            ref.evidence_id for ref in snapshot.snapshot.verified_claims[0].evidence_refs
        } == set(full_ids)
    else:
        assert verification.outcome == "refused"
        assert verification.verified_claims == ()
        assert verification.rejected_claims[0].reason_code == (
            "KNOWLEDGE_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
        )
        assert snapshot.snapshot is None
