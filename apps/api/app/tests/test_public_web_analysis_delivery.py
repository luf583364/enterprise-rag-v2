from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.structural_analysis_strategy import _public_web_excerpt
from app.domain.agent_run.analysis import AnalysisBudget, AnalysisDirective, AnalysisInputV1
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV1
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1
from app.domain.agent_run.answer_view_model import CitationItemV2
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec, GovernedEvidenceBundle
from app.domain.agent_run.execution_result import (
    PublicWebResultItemV1,
    PublicWebResultsPayloadV1,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.domain.evidence.candidates import PublicWebSupportContentV1
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result
from app.tests.test_analysis_contract_v1 import _bundle_ref


def _public_web_bundle() -> GovernedEvidenceBundle:
    payload = PublicWebResultsPayloadV1(
        query="public market update",
        status="partial",
        reason_codes=("PAGE_FETCH_PARTIAL",),
        results=(
            PublicWebResultItemV1(
                rank=1,
                source_id="web-result-snippet",
                url="https://example.com/snippet",
                title="Snippet result",
                snippet="Search summary only.",
                fetch_status="snippet_only",
            ),
            PublicWebResultItemV1(
                rank=2,
                source_id="web-result-fetched",
                url="https://example.org/fetched",
                title="Fetched result",
                snippet="Fetched page summary.",
                fetched_text="F" * 1_200,
                fetched_at=NOW,
                fetch_status="fetched",
                content_hash="a" * 64,
            ),
            PublicWebResultItemV1(
                rank=3,
                source_id="web-result-failed",
                url="https://example.net/failed",
                title="Failed fetch",
                snippet="Unverified fallback summary.",
                fetch_status="failed",
            ),
        ),
    )
    envelope = result(
        payload=payload,
        tool_call_id="call-web-analysis",
        node_id="node-web-analysis",
        capability_id="web.search",
        source_kind="public_web",
        source_id="published-search-connection",
        requirement_id="public-web-required",
        evidence_kind="public_web",
        data_classification="internal",
    )
    requirement = EvidenceRequirementSpec(
        requirement_id="public-web-required",
        evidence_kind="public_web",
        minimum_distinct_items=1,
    )
    return assembler().assemble_bundle(admit(envelope), (requirement,), built_at=NOW)


def _public_web_analysis_input() -> AnalysisInputV1:
    bundle = _public_web_bundle()
    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=0,
            remaining_elapsed_ms=0,
        ),
    )
    handoff = AnalysisHandoffService().prepare(
        AnalysisHandoffRequestV1(
            idempotency_key="public-web-analysis-fixture",
            evidence=bundle,
            sufficiency_decision=decision,
            directive=AnalysisDirective(
                directive_id="analysis-directive-public-web",
                analysis_kind="grounded_answer",
                resolved_query="public market update",
                requested_output_shapes=("answer",),
            ),
            budget=AnalysisBudget(
                max_claims=10,
                max_comparison_cells=1,
                max_output_tokens=2_048,
                max_duration_ms=5_000,
            ),
            handoff_at=NOW + timedelta(seconds=2),
        )
    )
    assert handoff.analysis_input is not None, handoff
    return handoff.analysis_input


def test_public_web_analysis_uses_only_the_highest_ranked_usable_result() -> None:
    analysis_input = _public_web_analysis_input()

    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    verification = ClaimVerifierV2().verify(analysis_input, candidates)

    assert candidates.outcome == "ready_with_limitations"
    assert [claim.text for claim in candidates.claims] == ["Search summary only."]
    assert all(claim.verification_mode == "exact_excerpt" for claim in candidates.claims)
    assert "PUBLIC_WEB_SNIPPET_ONLY" in candidates.limitations
    assert "PUBLIC_WEB_FETCH_FAILED" not in candidates.limitations
    assert verification.outcome == "verified_with_limitations"
    assert len(verification.verified_claims) == 1


def test_public_web_analysis_bounds_the_selected_excerpt() -> None:
    content = PublicWebSupportContentV1(
        rank=1,
        source_id="web-result-long",
        url="https://example.com/long",
        title="Long result",
        snippet="S" * 600,
        fetch_status="snippet_only",
    )

    assert _public_web_excerpt(content) == "S" * 180


def test_public_web_verifier_rejects_text_not_present_in_bound_evidence() -> None:
    analysis_input = _public_web_analysis_input()
    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    tampered_claim = candidates.claims[0].model_copy(
        update={"text": "Search summary only. Fabricated conclusion."}
    )
    tampered = AnalysisCandidateSetV1.model_validate(
        {
            **candidates.model_dump(mode="python"),
            "claims": (tampered_claim, *candidates.claims[1:]),
        }
    )

    verification = ClaimVerifierV2().verify(analysis_input, tampered)

    assert verification.verified_claims == ()
    assert verification.rejected_claims[0].claim_id == tampered_claim.claim_id
    assert verification.rejected_claims[0].reason_code == "ANALYSIS_EXCERPT_OR_SCOPE_NOT_BACKED"


def test_public_web_catalog_reuses_existing_title_url_and_preview_slots() -> None:
    catalog = EvidenceCitationCatalogBuilderV1().build(_public_web_bundle())

    assert len(catalog.items) == 3
    citation = next(item for item in catalog.items if item.file_name == "Snippet result")
    assert citation.source_type == "public_web"
    assert citation.source_span == "https://example.com/snippet"
    assert citation.preview_text == "Search summary only."
    projected = CitationItemV2.model_validate(
        {**citation.model_dump(mode="json"), "schema_version": "citation-item.v2"}
    )
    assert projected.source_type == "public_web"
    assert projected.evidence_id == citation.evidence_id


@pytest.mark.parametrize("model", [CitationCatalogItemV1, CitationItemV2])
def test_public_web_citation_requires_title_and_url_locators(model: type) -> None:
    with pytest.raises(ValidationError, match="requires title and URL locators"):
        model.model_validate(
            {
                "citation_id": "citation-public-web",
                "evidence_id": "evidence-public-web",
                "source_type": "public_web",
            }
        )
