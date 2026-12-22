import json
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.analysis.attachment_draft_review import attachment_draft_review
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftRejectedDocumentV1,
)
from app.domain.agent_run.claims import ClaimRejectionV2, VerifiedAnalysisSnapshotV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.query_routing.hashing import canonical_sha256
from app.tests._analysis_v2_fixtures import attachment_input
from app.tests.test_attachment_semantic_entailment_verifier import (
    _claim,
    ChecklistCompletion,
    checklist_response,
)
from app.tests.test_attachment_draft_strategy import draft, record
from app.tests.test_attachment_draft_review import reviewed
from app.tests.test_attachment_full_text_analysis import _covered_response, _request, NOW
from app.tests.test_claim_verifier_v2 import _semantic_claim, _candidate_set
from app.tests.test_verified_analysis_snapshot_v3 import _snapshot_values


SUMMARY = (
    "The evidence mentions both controls together but does not assign one outcome to each control."
)


@pytest.mark.parametrize(
    "summary", [SUMMARY, ("An exclusion remains. " * 12) + "It applies only to the pilot."]
)
def test_single_existing_verifier_response_retains_optional_summary(summary):
    source, claim = _claim()
    response = {"outcome": "unsupported", "evidence_ids": []}
    if summary is not None:
        response["unsupported_summary"] = summary
    completion = ChecklistCompletion(json.dumps(response))
    result = AttachmentSemanticEntailmentVerifier(completion).verify(claim, source.evidence)
    assert result.outcome == "unsupported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    assert result.unsupported_summary == summary
    assert len(completion.requests) == 1
    assert completion.requests[0].max_output_tokens == 512
    assert "never hidden reasoning" in completion.requests[0].prompt
    assert "specific missing support or difference in gap" in completion.requests[0].prompt
    assert result.verifier_version == "attachment-alignment.v5.4"


@pytest.mark.parametrize(
    "response",
    [
        {"outcome": "unsupported", "evidence_ids": [], "unsupported_summary": "  "},
        {"outcome": "unsupported", "evidence_ids": [], "unsupported_summary": 12},
        {"outcome": "supported", "evidence_ids": ["E1"], "unsupported_summary": SUMMARY},
        {"outcome": "unsupported", "evidence_ids": [], "reasoning": "not an allowed field"},
    ],
)
def test_invalid_diagnostics_fail_closed_without_changing_admission(response):
    source, claim = _claim()
    result = AttachmentSemanticEntailmentVerifier(ChecklistCompletion(json.dumps(response))).verify(
        claim, source.evidence
    )
    assert result.outcome == "unsupported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert result.unsupported_summary is None


def verdict(claim, *, reason="ATTACHMENT_SEMANTIC_NOT_ENTAILED", foreign=False):
    return SemanticVerificationDecisionV1(
        outcome="unsupported",
        evidence_ids=("foreign-evidence",) if foreign else (),
        reason_code=reason,
        verifier_id="controlled",
        verifier_version="v1",
        unsupported_summary=f"{claim.claim_id}: {SUMMARY}",
    )


@pytest.mark.parametrize("path", ["single", "parallel", "batch"])
@pytest.mark.parametrize(
    "reason,foreign",
    [
        ("ATTACHMENT_SEMANTIC_NOT_ENTAILED", False),
        ("ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT", False),
        ("ATTACHMENT_SEMANTIC_NOT_ENTAILED", True),
    ],
)
def test_summary_follows_its_claim_in_all_paths_but_never_scope_or_transport_failure(
    path, reason, foreign
):
    source = attachment_input()
    claims = tuple(
        _semantic_claim(source.evidence.items[0], claim_id=f"claim-{n}") for n in range(3)
    )

    class Single:
        verifier_id = "controlled"
        verifier_version = "v1"

        def verify(self, claim, evidence, *, timeout_ms=None):
            return verdict(claim, reason=reason, foreign=foreign)

    class Batch(Single):
        def verify_many(self, claims, evidence, *, timeout_ms=None):
            return tuple(verdict(claim, reason=reason, foreign=foreign) for claim in claims)

    verifier = Batch() if path == "batch" else Single()
    result = ClaimVerifierV2(
        semantic_verifier=verifier, max_semantic_concurrency=3 if path == "parallel" else 1
    ).verify(source, _candidate_set(source, claims))
    assert [c.claim_id for c in result.rejected_claims] == [c.claim_id for c in claims]
    assert not result.verified_claims
    for rejected in result.rejected_claims:
        expected = (
            f"{rejected.claim_id}: {SUMMARY}"
            if not foreign and reason == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
            else None
        )
        assert rejected.unsupported_summary == expected


def test_coordinator_snapshot_and_review_keep_same_public_diagnostic_without_admitting_claim():
    # Real parser/verifier/coordinator/projection; completion is controlled and
    # tests transport fidelity, not a live model's judgment or summary quality.
    summary = (SUMMARY + " ") * 3 + "The timing restriction also needs to be preserved."

    class Completion:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") == "request_coverage":
                return _covered_response(data)
            document = data["claim"]["content"]
            if document.get("slot") == "overview":
                response = {
                    "outcome": "unsupported",
                    "evidence_ids": [],
                    "unsupported_summary": summary,
                }
            else:
                response = {"outcome": "supported", "evidence_ids": data["claim"]["evidence_ids"]}
            return checklist_response(json.dumps(response), request)

    request = _request()
    candidate = draft()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                Completion(), max_output_tokens=4096
            )
        )
    )
    result = coordinator.analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    snapshot = result.artifact.snapshot_result.snapshot
    assert snapshot.rejected_claims[0].unsupported_summary == summary
    review = attachment_draft_review(candidate, result.artifact, request.evidence)
    assert review.rejected_documents[0].candidate_index == 1
    assert review.rejected_documents[0].unsupported_summary == summary
    assert summary not in "\n".join(c.text for c in snapshot.verified_claims)


def test_record_rejection_keeps_diagnostic_in_existing_typed_review():
    candidate = AttachmentAnalysisDraftV1.model_validate(
        {"claims": [record("recommendation", "a proposal")]}
    )
    request = _request()

    class Completion:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            if data.get("task") == "request_coverage":
                return _covered_response(data)
            return checklist_response(
                json.dumps(
                    {"outcome": "unsupported", "evidence_ids": [], "unsupported_summary": SUMMARY}
                ),
                request,
            )

    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                Completion(), max_output_tokens=4096
            )
        )
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    assert (
        result.artifact.snapshot_result.snapshot.rejected_claims[0].unsupported_summary == SUMMARY
    )
    review = attachment_draft_review(candidate, result.artifact, request.evidence)
    assert review.rejected_documents == ()
    assert [
        (item.candidate_index, item.row_index, item.unsupported_summary)
        for item in review.rejected_records
    ] == [(0, 0, SUMMARY)]


def test_absent_fields_preserve_old_rejection_decision_and_review_canonical_hashes():
    old_rejection = {
        "schema_version": "claim-rejection.v2",
        "claim_id": "reject-1",
        "statement_kind": "fact",
        "text": "A claim",
        "reason_code": "NOT_SUPPORTED",
        "evidence_ids": ["evidence-1"],
    }
    old_decision = {
        "schema_version": "semantic-verification-decision.v1",
        "outcome": "unsupported",
        "evidence_ids": [],
        "reason_code": "NOT_SUPPORTED",
        "verifier_id": "test",
        "verifier_version": "v1",
    }
    old_review = {
        "candidate_index": 0,
        "slot": "overview",
        "reason_code": "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
    }
    for cls, old in [
        (ClaimRejectionV2, old_rejection),
        (SemanticVerificationDecisionV1, old_decision),
        (AttachmentDraftRejectedDocumentV1, old_review),
    ]:
        value = cls.model_validate(old)
        for mode in ["python", "json"]:
            assert "unsupported_summary" not in value.model_dump(
                mode=mode, exclude_none=False, round_trip=True
            )
        assert value.model_dump(mode="json") == old
        assert canonical_sha256(value) == canonical_sha256(old)
        assert cls.model_validate_json(value.model_dump_json()) == value


def test_old_v2_and_v3_snapshot_json_still_roundtrips_with_original_hash():
    _, artifact, _ = reviewed()
    old_v2 = artifact.snapshot_result.snapshot.model_dump(mode="json")
    assert old_v2["rejected_claims"]
    assert all("unsupported_summary" not in r for r in old_v2["rejected_claims"])
    payload = {k: v for k, v in old_v2.items() if k not in {"schema_version", "content_hash"}}
    assert canonical_sha256(payload) == old_v2["content_hash"]
    assert VerifiedAnalysisSnapshotV2.model_validate(old_v2).model_dump(mode="json") == old_v2
    old_v3 = VerifiedAnalysisSnapshotV3.create(**_snapshot_values()).model_dump(mode="json")
    payload = {k: v for k, v in old_v3.items() if k not in {"schema_version", "content_hash"}}
    assert canonical_sha256(payload) == old_v3["content_hash"]
    assert VerifiedAnalysisSnapshotV3.model_validate(old_v3).model_dump(mode="json") == old_v3


def test_supported_internal_decision_cannot_include_rejection_summary():
    with pytest.raises(ValidationError):
        SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=("e-1",),
            reason_code="OK",
            verifier_id="test",
            verifier_version="v1",
            unsupported_summary=SUMMARY,
        )


def test_v3_deterministic_rejections_retain_the_legacy_canonical_shape():
    values = _snapshot_values()
    original = values["candidate_set"]
    candidates = original.model_copy(
        update={
            "facts": (
                original.facts[0].model_copy(update={"text": "An unsupported replacement."}),
                *original.facts[1:],
            )
        }
    )
    result = ClaimVerifierV2().verify_v2(values["analysis_input"], candidates)
    assert result.rejected_claims
    old = result.model_dump(mode="json")
    for rejected in old["rejected_claims"]:
        assert set(rejected) == {
            "schema_version",
            "claim_id",
            "statement_kind",
            "text",
            "reason_code",
            "evidence_ids",
        }
    assert result.verification_result_hash == canonical_sha256(old)
    assert type(result).model_validate(old).model_dump(mode="json") == old
