from __future__ import annotations

import json

import pytest

from app.application.analysis.web_search_answer_analysis import WebSearchAnswerAnalysis
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.tests.test_public_web_analysis_delivery import _public_web_analysis_input


class Completion:
    def __init__(self, selections, *, official_required=False, official_domain=None):
        self.selections = selections
        self.official_required = official_required
        self.official_domain = official_domain
        self.calls = []

    def complete(self, request):
        self.calls.append(request)
        return json.dumps(
            {
                "official_required": self.official_required,
                "official_domain": self.official_domain,
                "selections": self.selections,
            }
        )


def test_selects_question_relevant_evidence_instead_of_first_hit():
    analysis_input = _public_web_analysis_input()
    fetched = next(i for i in analysis_input.evidence.items if i.candidate.content.rank == 2)
    completion = Completion([{"evidence_id": fetched.evidence_id, "excerpt": "F" * 200}])
    candidates = WebSearchAnswerAnalysis(completion).propose(analysis_input)
    assert candidates.claims[0].evidence_ids == (fetched.evidence_id,)
    assert candidates.claims[0].text == "F" * 200
    assert len(completion.calls) == 1
    assert "public market update" in completion.calls[0].prompt
    assert "Snippet result" in completion.calls[0].prompt
    assert ClaimVerifierV2().verify(analysis_input, candidates).verified_claims


def test_two_points_can_come_from_two_supported_excerpts():
    analysis_input = _public_web_analysis_input()
    snippet = next(i for i in analysis_input.evidence.items if i.candidate.content.rank == 1)
    completion = Completion(
        [
            {"evidence_id": snippet.evidence_id, "excerpt": "Search summary"},
            {"evidence_id": snippet.evidence_id, "excerpt": "only."},
        ]
    )
    candidates = WebSearchAnswerAnalysis(completion).propose(analysis_input)
    assert len(ClaimVerifierV2().verify(analysis_input, candidates).verified_claims) == 2
    assert "PUBLIC_WEB_SNIPPET_ONLY" in candidates.limitations


@pytest.mark.parametrize("excerpt", ["Fabricated summary", "Search summary only. Extra fact"])
def test_fabricated_or_paraphrased_text_is_not_released(excerpt):
    analysis_input = _public_web_analysis_input()
    item = next(i for i in analysis_input.evidence.items if i.candidate.content.rank == 1)
    candidates = WebSearchAnswerAnalysis(
        Completion(
            [
                {"evidence_id": item.evidence_id, "excerpt": excerpt},
            ]
        )
    ).propose(analysis_input)
    assert candidates.outcome == "unsupported"
    assert not candidates.claims
    assert "WEB_SEARCH_ANSWER_UNCONFIRMED" in candidates.reason_codes


def test_official_domain_mismatch_cannot_be_released_as_official():
    analysis_input = _public_web_analysis_input()
    item = next(i for i in analysis_input.evidence.items if i.candidate.content.rank == 1)
    candidates = WebSearchAnswerAnalysis(
        Completion(
            [
                {"evidence_id": item.evidence_id, "excerpt": "Search summary only."},
            ],
            official_required=True,
            official_domain="example.org",
        )
    ).propose(analysis_input)
    assert not candidates.claims


def test_no_reliable_evidence_is_explicit_unconfirmed_not_first_hit_fallback():
    candidates = WebSearchAnswerAnalysis(Completion([])).propose(_public_web_analysis_input())
    assert candidates.outcome == "unsupported"
    assert candidates.reason_codes == ("WEB_SEARCH_ANSWER_UNCONFIRMED",)


def test_model_cannot_remove_explicit_official_source_requirement():
    source = _public_web_analysis_input()
    source = source.model_copy(
        update={
            "directive": source.directive.model_copy(
                update={"resolved_query": "Find official documentation"},
            )
        }
    )
    item = next(i for i in source.evidence.items if i.candidate.content.rank == 1)
    answer = WebSearchAnswerAnalysis(
        Completion(
            [
                {"evidence_id": item.evidence_id, "excerpt": "Search summary only."},
            ]
        )
    ).propose(source)
    assert not answer.claims


@pytest.mark.parametrize(
    "response",
    ["not json", '{"selections":[]}', '{"official_required":false,"selections":[],"extra":1}'],
)
def test_invalid_model_output_fails_closed(response):
    completion = Completion([])
    completion.complete = lambda request: response
    answer = WebSearchAnswerAnalysis(completion).propose(_public_web_analysis_input())
    assert not answer.claims
    assert answer.reason_codes == ("WEB_SEARCH_ANSWER_INVALID",)


def test_policy_denial_is_not_disguised_as_missing_search_results():
    from app.domain.network_policy.errors import EgressPolicyDenied

    completion = Completion([])

    def deny(request):
        raise EgressPolicyDenied("source_revoked")

    completion.complete = deny
    with pytest.raises(EgressPolicyDenied):
        WebSearchAnswerAnalysis(completion).propose(_public_web_analysis_input())
