import asyncio
from datetime import timedelta

import pytest

from app.application.analysis.attachment_draft_review import attachment_draft_review
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.attachment_document_template import document_content
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftReviewV1,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequestCoverageV1,
    AttachmentRequirementCoverageV1,
    request_coverage_units,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_attachment_draft_strategy import draft, record, REF
from app.tests.test_attachment_full_text_analysis import _request, _SemanticAttachmentVerifier, NOW
from app.tests.test_attachment_full_text_primary_runtime import (
    _runtime,
    _store,
    _route_and_grant,
    _envelope,
    _packet,
)


class _ContentCoverageVerifier(_SemanticAttachmentVerifier):
    def review_request_coverage(self, analysis_input, candidates, *, timeout_ms=None):
        # Script initial coverage independently of the per-claim failure below.
        # These fixtures test repair projection, not real content completeness.
        visible = tuple(
            claim
            for claim in candidates.claims
            if claim.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
        )
        assert visible
        for claim in visible:
            assert document_content(claim.text) or AttachmentRecordSetV1.model_validate_json(
                claim.text
            )
        return AttachmentRequestCoverageV1(
            analysis_input_hash=analysis_input.analysis_input_hash,
            candidate_set_hash=candidates.candidate_set_hash,
            items=tuple(
                AttachmentRequirementCoverageV1(
                    requirement_id=key,
                    requirement=text,
                    status="answered",
                    claim_ids=tuple(claim.claim_id for claim in visible),
                )
                for key, text in request_coverage_units(analysis_input.directive)
            ),
        )


class OverviewRejected(_ContentCoverageVerifier):
    def __init__(self, reason="ATTACHMENT_SEMANTIC_NOT_ENTAILED"):
        super().__init__(supported=True)
        self.reason = reason

    def verify(self, claim, evidence, *, timeout_ms=None):
        content = document_content(claim.text)
        self._supported = not content or content.slot != "overview"
        decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
        return decision.model_copy(
            update={
                "reason_code": "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
                if self._supported
                else self.reason
            }
        )


def reviewed(reason="ATTACHMENT_SEMANTIC_NOT_ENTAILED"):
    request = _request()
    candidate = draft()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=OverviewRejected(reason))
    )
    result = coordinator.analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    return candidate, result.artifact, request.evidence


def test_review_uses_actual_rejections_and_preserves_candidate_index():
    candidate, artifact, evidence = reviewed()
    result = attachment_draft_review(candidate, artifact, evidence)
    assert result.request_id == evidence.request_ref.request_id
    assert result.draft_hash == canonical_sha256(candidate)
    assert [(x.candidate_index, x.slot, x.reason_code) for x in result.rejected_documents] == [
        (1, "overview", "ATTACHMENT_SEMANTIC_NOT_ENTAILED")
    ]
    assert len(artifact.snapshot_result.snapshot.verified_claims) >= 3


@pytest.mark.parametrize(
    "reason",
    [
        "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH",
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
        "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE",
    ],
)
def test_non_semantic_failure_never_invites_revision(reason):
    candidate, artifact, evidence = reviewed(reason)
    assert attachment_draft_review(candidate, artifact, evidence) is None


def test_rejected_text_or_source_must_bind_the_actual_draft():
    candidate, artifact, evidence = reviewed()
    changed = candidate.model_dump(mode="json")
    changed["claims"][1]["document"]["body"] = "A different overview."
    assert (
        attachment_draft_review(type(candidate).model_validate(changed), artifact, evidence) is None
    )
    changed = candidate.model_dump(mode="json")
    changed["claims"][1]["source_refs"] = ["att_" + "b" * 32]
    with pytest.raises(ValueError, match="SOURCE_OUT_OF_SCOPE"):
        attachment_draft_review(type(candidate).model_validate(changed), artifact, evidence)
    wrong = evidence.model_copy(
        update={
            "request_ref": evidence.request_ref.model_copy(update={"request_id": "other-request"})
        }
    )
    with pytest.raises(ValueError, match="LINEAGE_MISMATCH"):
        attachment_draft_review(candidate, artifact, wrong)


def test_real_primary_pipeline_emits_review_after_delivery(tmp_path):
    calls = []
    route, grant = _route_and_grant()
    candidate = draft()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=OverviewRejected())
    )
    result = asyncio.run(
        _runtime(_store(tmp_path), analysis=coordinator).run(
            query_envelope=_envelope(),
            context_packet=_packet(),
            route_plan=route,
            grant=grant,
            analysis_draft=candidate,
            attachment_draft_review_consumer=calls.append,
        )
    )
    assert result.outcome == "delivered_with_limitations"
    assert len(calls) == 1
    assert calls[0].draft_hash == canonical_sha256(candidate)
    assert calls[0].rejected_documents[0].candidate_index == 1


def test_review_callback_failure_does_not_become_provider_failure(tmp_path):
    from app.application.orchestration.attachment_full_text_primary_runtime import (
        AttachmentFullTextPrimaryError,
    )

    def fail(review):
        raise RuntimeError("local callback failed")

    route, grant = _route_and_grant()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=OverviewRejected())
    )
    with pytest.raises(AttachmentFullTextPrimaryError, match="ATTACHMENT_DRAFT_REVIEW_FAILED"):
        asyncio.run(
            _runtime(_store(tmp_path), analysis=coordinator).run(
                query_envelope=_envelope(),
                context_packet=_packet(),
                route_plan=route,
                grant=grant,
                analysis_draft=draft(),
                attachment_draft_review_consumer=fail,
            )
        )


def record_review(candidate, *, reason="ATTACHMENT_SEMANTIC_NOT_ENTAILED", reject_text="bad-row"):
    class RowRejected(_ContentCoverageVerifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            self._supported = reject_text not in claim.text
            decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
            return decision.model_copy(
                update={
                    "reason_code": "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
                    if self._supported
                    else reason,
                    "unsupported_summary": None
                    if self._supported
                    else "The specified method needs correction.",
                }
            )

    request = _request()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=RowRejected(supported=True))
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    return result.artifact, request.evidence


def test_record_review_maps_rejected_row_without_changing_accepted_rows():
    raw = record("fact", "good-row")
    raw["record_set"]["rows"].append(["expression", "bad-row", "method", "原文明确"])
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    original = candidate.model_dump(mode="json")
    artifact, evidence = record_review(candidate)
    review = attachment_draft_review(candidate, artifact, evidence)
    assert review.rejected_documents == ()
    assert [(item.candidate_index, item.row_index) for item in review.rejected_records] == [(0, 1)]
    assert (
        review.rejected_records[0].unsupported_summary == "The specified method needs correction."
    )
    assert review.draft_hash == canonical_sha256(candidate)
    assert candidate.model_dump(mode="json") == original
    accepted = [
        claim
        for claim in artifact.snapshot_result.snapshot.verified_claims
        if "good-row" in claim.text
    ]
    assert len(accepted) == 1
    assert AttachmentRecordSetV1.model_validate_json(accepted[0].text).rows == (
        candidate.claims[0].record_set.rows[0],
    )

    repaired = candidate.model_dump(mode="json")
    repaired["claims"][0]["record_set"]["rows"][1][1] = "corrected method"
    repaired = AttachmentAnalysisDraftV1.model_validate(repaired)
    repaired_artifact, repaired_evidence = record_review(repaired)
    assert attachment_draft_review(repaired, repaired_artifact, repaired_evidence) is None
    assert repaired.claims[0].record_set.rows[0] == candidate.claims[0].record_set.rows[0]
    assert not repaired_artifact.snapshot_result.snapshot.rejected_claims
    # Both the previously accepted row and replacement run through Analysis again.
    assert (
        len(
            [
                claim
                for claim in repaired_artifact.snapshot_result.snapshot.verified_claims
                if claim.claim_id.startswith("attachment-record-row-")
            ]
        )
        == 2
    )


@pytest.mark.parametrize(
    "reason",
    [
        "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH",
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
        "ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE",
    ],
)
def test_record_nonsemantic_failure_does_not_invite_repair(reason):
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [record("fact", "bad-row")]})
    artifact, evidence = record_review(candidate, reason=reason)
    assert attachment_draft_review(candidate, artifact, evidence) is None


def test_record_review_rejects_ambiguous_duplicate_occurrences_and_unbound_content():
    raw = record("fact", "bad-row")
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [raw, raw]})
    artifact, evidence = record_review(candidate)
    assert attachment_draft_review(candidate, artifact, evidence) is None
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    artifact, evidence = record_review(candidate)
    changed = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [record("fact", "different-row")]}
    )
    assert attachment_draft_review(changed, artifact, evidence) is None
    changed = candidate.model_dump(mode="json")
    changed["claims"][0]["source_refs"] = ["att_" + "b" * 32]
    with pytest.raises(ValueError, match="SOURCE_OUT_OF_SCOPE"):
        attachment_draft_review(
            AttachmentAnalysisDraftV1.model_validate(changed), artifact, evidence
        )


def test_review_can_bind_documents_and_records_together():
    raw = draft().model_dump(mode="json")
    raw["claims"][1]["document"]["body"] = "bad-row overview"
    raw["claims"].append(record("recommendation", "bad-row advice"))
    candidate = AttachmentAnalysisDraftV1.model_validate(raw)
    artifact, evidence = record_review(candidate)
    review = attachment_draft_review(candidate, artifact, evidence)
    assert [(item.candidate_index, item.slot) for item in review.rejected_documents] == [
        (1, "overview")
    ]
    assert [(item.candidate_index, item.row_index) for item in review.rejected_records] == [(4, 0)]


def test_review_old_serialization_is_identical_and_new_coordinates_are_strict():
    old = {
        "schema_version": "attachment-draft-review.v1",
        "request_id": "req",
        "draft_hash": "a" * 64,
        "rejected_documents": [
            {
                "candidate_index": 0,
                "slot": "overview",
                "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
            }
        ],
    }
    assert AttachmentDraftReviewV1.model_validate(old).model_dump(mode="json") == old
    assert canonical_sha256(AttachmentDraftReviewV1.model_validate(old)) == canonical_sha256(old)
    target = {
        "candidate_index": 0,
        "row_index": 0,
        "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
    }
    new = {**old, "rejected_documents": [], "rejected_records": [target]}
    assert AttachmentDraftReviewV1.model_validate(new).model_dump(mode="json") == new
    for invalid in [
        {**new, "rejected_records": []},
        {**new, "rejected_records": [target, target]},
        {**old, "rejected_records": [target]},
        {**new, "rejected_records": [{**target, "row_index": True}]},
        {**new, "rejected_records": [{**target, "row_index": -1}]},
    ]:
        with pytest.raises(ValueError):
            AttachmentDraftReviewV1.model_validate(invalid)
    assert (
        len(
            AttachmentDraftReviewV1.model_validate(
                {**new, "rejected_records": [{**target, "row_index": i} for i in range(35)]}
            ).rejected_records
        )
        == 35
    )


def test_coverage_record_coordinates_require_a_gap_and_cannot_overlap_rejected_targets():
    base = dict(
        request_id="req",
        draft_hash="a" * 64,
        rejected_documents=(),
        allowed_source_refs=("source",),
        missing_requirements=[
            dict(requirement_id="R1", requirement="说明进展", reason="缺少当前进展")
        ],
        coverage_record_coordinates=((0, 2),),
    )
    assert AttachmentDraftReviewV1.model_validate(base).coverage_record_coordinates == ((0, 2),)
    for patch in (
        {"missing_requirements": []},
        {"allowed_source_refs": []},
        {"coverage_record_coordinates": [(True, 2)]},
        {"coverage_record_coordinates": [(0, -1)]},
        {"coverage_record_coordinates": [(22, 0)]},
        {"coverage_record_coordinates": [(0, 2), (0, 2)]},
        {"coverage_document_indices": [0]},
        {
            "rejected_records": [
                dict(candidate_index=0, row_index=2, reason_code="ATTACHMENT_SEMANTIC_NOT_ENTAILED")
            ]
        },
    ):
        with pytest.raises(ValueError):
            AttachmentDraftReviewV1.model_validate({**base, **patch})


def test_actual32_rejected_row_maps_after_mixed_source_normalization():
    import json
    from pathlib import Path

    fixture = json.loads(
        (
            Path(__file__).parent / "fixtures" / "attachment_draft_integrated32_record_review.json"
        ).read_text(encoding="utf-8")
    )
    raw = fixture["draft"]
    for claim in raw["claims"]:
        claim["source_refs"] = [REF]
    candidate = AttachmentAnalysisDraftV1.model_validate(raw)
    artifact, evidence = record_review(candidate, reject_text=fixture["rejected_method"])
    review = attachment_draft_review(candidate, artifact, evidence)
    assert [(item.candidate_index, item.row_index) for item in review.rejected_records] == [(1, 0)]
    assert candidate.claims[1].record_set.rows[0][2] == fixture["rejected_method"]
    assert sum(len(claim.record_set.rows) for claim in candidate.claims) == 5
    # The fixed local verdict proves row projection, not real model repair quality.


def test_real_primary_pipeline_delivers_record_review_on_existing_callback(tmp_path):
    calls = []
    route, grant = _route_and_grant()
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [record("fact", "bad-row")]})

    class Rejected(_ContentCoverageVerifier):
        def verify(self, claim, evidence, *, timeout_ms=None):
            decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
            return decision.model_copy(update={"reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED"})

    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=Rejected(supported=False))
    )
    asyncio.run(
        _runtime(_store(tmp_path), analysis=coordinator).run(
            query_envelope=_envelope(),
            context_packet=_packet(),
            route_plan=route,
            grant=grant,
            analysis_draft=candidate,
            attachment_draft_review_consumer=calls.append,
        )
    )
    assert len(calls) == 1
    assert calls[0].rejected_documents == ()
    assert [(item.candidate_index, item.row_index) for item in calls[0].rejected_records] == [
        (0, 0)
    ]


class MixedRejections(_ContentCoverageVerifier):
    def __init__(self, technical_reason="ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"):
        super().__init__(supported=True)
        self.technical_reason = technical_reason
        self.reviewed_texts = []

    def verify(self, claim, evidence, *, timeout_ms=None):
        self.reviewed_texts.append(claim.text)
        content = document_content(claim.text)
        if content and content.slot == "conclusion":
            reason = self.technical_reason
        elif content and content.slot == "overview" and content.body != "Corrected overview.":
            reason = "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        elif not content and "bad-row" in claim.text:
            reason = "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        elif not content and "protocol-row" in claim.text:
            reason = self.technical_reason
        else:
            reason = None
        self._supported = reason is None
        decision = super().verify(claim, evidence, timeout_ms=timeout_ms)
        return decision.model_copy(
            update={
                "reason_code": reason or "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED",
                "unsupported_summary": "The selected source does not support this assertion."
                if reason == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
                else None,
            }
        )


def mixed_artifact(candidate, technical_reason="ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"):
    request = _request()
    semantic = MixedRejections(technical_reason)
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=semantic)
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    return result.artifact, request.evidence, semantic


@pytest.mark.parametrize(
    "reason",
    [
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID",
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INCOMPLETE",
        "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED",
        "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT",
    ],
)
def test_mixed_local_verifier_failure_does_not_hide_bound_semantic_document_target(reason):
    candidate = draft()
    before = candidate.model_dump(mode="json")
    artifact, evidence, _ = mixed_artifact(candidate, reason)
    review = attachment_draft_review(candidate, artifact, evidence)
    assert [(item.candidate_index, item.slot) for item in review.rejected_documents] == [
        (1, "overview")
    ]
    assert review.rejected_records == ()
    assert review.draft_hash == canonical_sha256(candidate)
    assert review.technical_failures == (reason,)
    assert candidate.model_dump(mode="json") == before
    assert {item.reason_code for item in artifact.snapshot_result.snapshot.rejected_claims} == {
        reason,
        "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
    }
    # A protocol failure or local timeout never authorizes a content edit itself.
    technical_draft, technical_artifact, technical_evidence = reviewed(reason)
    assert attachment_draft_review(technical_draft, technical_artifact, technical_evidence) is None


@pytest.mark.parametrize(
    "reason",
    [
        "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
        "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED",
        "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH",
        "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH",
        "ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_UNAVAILABLE",
        "ATTACHMENT_SEMANTIC_VERIFIER_CONFIG_INVALID",
        "EGRESS_SOURCE_DENIED",
        "UNKNOWN_FAILURE",
    ],
)
def test_semantic_target_never_reopens_fatal_or_unclassified_failures(reason):
    candidate = draft()
    artifact, evidence, _ = mixed_artifact(candidate, reason)
    assert attachment_draft_review(candidate, artifact, evidence) is None


def test_preserved_protocol_rejection_must_still_match_exact_draft_and_sources():
    candidate = draft()
    artifact, evidence, _ = mixed_artifact(candidate)
    changed = candidate.model_dump(mode="json")
    changed["claims"][0]["document"]["body"] = "An unrelated technical candidate."
    assert (
        attachment_draft_review(
            AttachmentAnalysisDraftV1.model_validate(changed), artifact, evidence
        )
        is None
    )


def test_mixed_record_projection_edits_only_the_semantically_rejected_row():
    raw = record("fact", "good-row")
    raw["record_set"]["rows"].extend(
        [
            ["expression", "bad-row", "method", "原文明确"],
            ["expression", "protocol-row", "method", "原文明确"],
        ]
    )
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": [raw]})
    before = candidate.model_dump(mode="json")
    artifact, evidence, _ = mixed_artifact(candidate)
    review = attachment_draft_review(candidate, artifact, evidence)
    assert review.rejected_documents == ()
    assert [(item.candidate_index, item.row_index) for item in review.rejected_records] == [(0, 1)]
    assert candidate.model_dump(mode="json") == before
    assert len(artifact.snapshot_result.snapshot.rejected_claims) == 2


@pytest.mark.parametrize("technical_recovers", [False, True])
def test_final_analysis_reverifies_unchanged_technical_and_accepted_candidates(technical_recovers):
    candidate = draft()
    artifact, evidence, _ = mixed_artifact(candidate)
    review = attachment_draft_review(candidate, artifact, evidence)
    assert [item.candidate_index for item in review.rejected_documents] == [1]
    changed = candidate.model_dump(mode="json")
    changed["claims"][1]["document"]["body"] = "Corrected overview."
    repaired = AttachmentAnalysisDraftV1.model_validate(changed)
    assert all(repaired.claims[index] == candidate.claims[index] for index in (0, 2, 3))

    final, final_evidence, semantic = mixed_artifact(
        repaired, None if technical_recovers else "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    )
    snapshot = final.snapshot_result.snapshot
    assert set(semantic.reviewed_texts) == {item.document.claim_text for item in repaired.claims}
    assert attachment_draft_review(repaired, final, final_evidence) is None
    technical_text = candidate.claims[0].document.claim_text
    accepted_texts = {item.text for item in snapshot.verified_claims}
    assert repaired.claims[1].document.claim_text in accepted_texts
    if technical_recovers:
        assert not snapshot.rejected_claims and technical_text in accepted_texts
    else:
        assert technical_text not in accepted_texts
        assert [(item.text, item.reason_code) for item in snapshot.rejected_claims] == [
            (technical_text, "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID")
        ]


def test_primary_existing_callback_projects_mixed_failure_without_exposing_protocol_as_semantics(
    tmp_path,
):
    calls = []
    route, grant = _route_and_grant()
    candidate = draft()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=MixedRejections())
    )
    result = asyncio.run(
        _runtime(_store(tmp_path), analysis=coordinator).run(
            query_envelope=_envelope(),
            context_packet=_packet(),
            route_plan=route,
            grant=grant,
            analysis_draft=candidate,
            attachment_draft_review_consumer=calls.append,
        )
    )
    assert result.outcome == "delivered_with_limitations"
    assert len(calls) == 1
    assert [item.candidate_index for item in calls[0].rejected_documents] == [1]
    assert all(
        item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        for item in calls[0].rejected_documents
    )
