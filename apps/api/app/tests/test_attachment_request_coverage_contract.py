"""Request coverage lineage and actual Delivery presence, without provider calls."""

from datetime import timedelta

import pytest

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.analysis_verification import AnalysisVerificationResultV2
from app.domain.agent_run.attachment_full_text_analysis import AttachmentFullTextVerifiedAnalysisV1
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_attachment_full_text_analysis import (
    _request,
    _two_chunk_request,
    _SemanticAttachmentVerifier,
    NOW,
)


class CapturingVerifier(ClaimVerifierV2):
    def __init__(self, *, with_coverage=False):
        super().__init__()
        self.with_coverage = with_coverage

    def verify(self, analysis_input, candidates, **kwargs):
        self.required = kwargs.get("require_request_coverage")
        result = super().verify(analysis_input, candidates, **kwargs)
        if self.with_coverage:
            data = result.model_dump(mode="json")
            data["request_coverage"] = {
                "analysis_input_hash": result.analysis_input_hash,
                "candidate_set_hash": result.candidate_set_hash,
                "items": [
                    {
                        "requirement_id": "requested-content",
                        "requirement": "Show the source content",
                        "status": "answered",
                        "claim_ids": [result.verified_claims[0].claim_id],
                    }
                ],
            }
            result = AnalysisVerificationResultV2.model_validate(data)
        self.result = result
        return result


def case(*, with_coverage=True):
    request = _request()
    verifier = CapturingVerifier(with_coverage=with_coverage)
    result = AttachmentFullTextAnalysisCoordinator(verifier=verifier).analyze(
        request, produced_at=NOW + timedelta(seconds=3)
    )
    assert result.artifact is not None
    return request.evidence, result.artifact, verifier


def deliver(evidence, artifact, projector=None):
    kwargs = {"projector": projector} if projector is not None else {}
    return AttachmentFullTextDeliveryCoordinator(**kwargs).deliver(
        evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )


def test_absent_coverage_preserves_legacy_payload_and_hash_in_both_contracts():
    _, artifact, verifier = case(with_coverage=False)
    for value, hash_name in [
        (artifact, "content_hash"),
        (verifier.result, "verification_result_hash"),
    ]:
        old = value.model_dump(mode="json")
        assert "request_coverage" not in old
        explicit_null = type(value).model_validate({**old, "request_coverage": None})
        assert explicit_null.model_dump(mode="json") == old
        assert explicit_null.model_dump_json() == value.model_dump_json()
        assert getattr(explicit_null, hash_name) == canonical_sha256(old)


def test_coordinator_carries_same_receipt_and_structural_path_does_not_require_it():
    evidence, artifact, verifier = case()
    assert verifier.required is False
    assert artifact.request_coverage == verifier.result.request_coverage
    assert (
        artifact.verification_result_ref.artifact_hash == verifier.result.verification_result_hash
    )
    assert deliver(evidence, artifact).outcome.startswith("delivered")


@pytest.mark.parametrize("contract", ["verification", "artifact"])
@pytest.mark.parametrize("field", ["analysis_input_hash", "candidate_set_hash"])
def test_coverage_must_bind_exact_input_and_candidate_revision(contract, field):
    _, artifact, verifier = case()
    value = artifact if contract == "artifact" else verifier.result
    data = value.model_dump(mode="json")
    data["request_coverage"][field] = "f" * 64
    with pytest.raises(ValueError, match="lineage mismatch"):
        type(value).model_validate(data)


@pytest.mark.parametrize("contract", ["verification", "artifact"])
def test_coverage_cannot_reference_unverified_unrejected_foreign_claim(contract):
    _, artifact, verifier = case()
    value = artifact if contract == "artifact" else verifier.result
    data = value.model_dump(mode="json")
    data["request_coverage"]["items"][0]["claim_ids"] = ["foreign-claim"]
    with pytest.raises(ValueError, match="undeclared"):
        type(value).model_validate(data)


class OmitRequiredContent:
    def project(self, *args):
        view = DeterministicAnswerViewProjectorV1().project(*args)
        # References in a citations or limitations block are not presented content.
        blocks = tuple(
            block
            for block in view.blocks
            if block.kind not in {"summary", "key_findings", "data_table"}
        )
        return view.model_copy(update={"blocks": blocks})


@pytest.mark.parametrize("status", ["answered", "uncertain"])
def test_delivery_refuses_missing_required_content_even_when_claim_verified(status):
    evidence, artifact, _ = case()
    data = artifact.model_dump(mode="json")
    item = data["request_coverage"]["items"][0]
    item["status"] = status
    if status == "uncertain":
        item["explanation"] = "The source only supports an explicitly limited answer."
    artifact = AttachmentFullTextVerifiedAnalysisV1.model_validate(data)
    result = deliver(evidence, artifact, OmitRequiredContent())
    assert result.outcome == "refused"
    assert result.failure_code == "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED"
    assert result.answer_view is None


def test_unfulfilled_requirement_remains_analysis_gap_not_delivery_fact():
    evidence, artifact, _ = case()
    data = artifact.model_dump(mode="json")
    data["request_coverage"]["items"][0].update(
        status="unfulfilled",
        claim_ids=[],
        explanation="No candidate addressed the requested advice.",
    )
    artifact = AttachmentFullTextVerifiedAnalysisV1.model_validate(data)
    assert artifact.request_coverage.missing(set())
    # This guard only detects loss of an otherwise verified requirement. Analysis
    # owns the limitation/status for an unfulfilled request, not this projector.
    result = deliver(evidence, artifact, OmitRequiredContent())
    assert result.failure_code != "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED"


def test_empty_optional_receipt_is_not_serialized_but_real_receipt_changes_hash():
    _, artifact, verifier = case()
    for value, hash_name in [
        (artifact, "content_hash"),
        (verifier.result, "verification_result_hash"),
    ]:
        data = value.model_dump(mode="json")
        assert data["request_coverage"]["items"]
        old = {k: v for k, v in data.items() if k != "request_coverage"}
        assert getattr(value, hash_name) != canonical_sha256(old)


def test_semantic_service_requires_coverage_and_missing_fake_capability_is_limited():
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.tests.test_attachment_draft_strategy import draft

    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=_SemanticAttachmentVerifier(supported=True)),
    ).analyze(
        _request(),
        produced_at=NOW + timedelta(seconds=3),
        strategy=AttachmentDraftStrategy(draft()),
    )
    assert result.artifact is not None
    assert (
        result.artifact.request_coverage.failure_code == "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE"
    )
    assert (
        "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE"
        in result.artifact.snapshot_result.snapshot.limitations
    )
    assert result.artifact.analysis_output.outcome == "deliverable_with_limitations"


def test_delivery_requires_all_linked_claims_not_just_one_survivor():
    request = _two_chunk_request()
    verifier = CapturingVerifier()
    result = AttachmentFullTextAnalysisCoordinator(verifier=verifier).analyze(
        request, produced_at=NOW + timedelta(seconds=3)
    )
    artifact = result.artifact
    ids = [c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims]
    assert len(ids) >= 2
    data = artifact.model_dump(mode="json")
    data["request_coverage"] = {
        "analysis_input_hash": artifact.analysis_input_ref.artifact_hash,
        "candidate_set_hash": artifact.candidate_set_ref.artifact_hash,
        "items": [
            {
                "requirement_id": "both-parts",
                "requirement": "Show both source parts",
                "status": "answered",
                "claim_ids": ids[:2],
            }
        ],
    }
    artifact = AttachmentFullTextVerifiedAnalysisV1.model_validate(data)

    class OnlyOneClaim:
        def project(self, *args):
            view = DeterministicAnswerViewProjectorV1().project(*args)
            blocks = tuple(
                b.model_copy(
                    update={
                        "binding": b.binding.model_copy(
                            update={
                                "claim_ids": tuple(
                                    cid for cid in b.binding.claim_ids if cid != ids[1]
                                )
                            }
                        )
                    }
                )
                for b in view.blocks
            )
            return view.model_copy(update={"blocks": blocks})

    failed = deliver(request.evidence, artifact, OnlyOneClaim())
    assert failed.failure_code == "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED"


def test_rejected_claim_reference_is_valid_lineage_but_not_verified_coverage():
    from app.tests.test_attachment_draft_review import reviewed

    _, artifact, _ = reviewed()
    snapshot = artifact.snapshot_result.snapshot
    rejected_id = snapshot.rejected_claims[0].claim_id
    data = artifact.model_dump(mode="json")
    data["request_coverage"] = {
        "analysis_input_hash": artifact.analysis_input_ref.artifact_hash,
        "candidate_set_hash": artifact.candidate_set_ref.artifact_hash,
        "items": [
            {
                "requirement_id": "overview",
                "requirement": "Provide an overview",
                "status": "answered",
                "claim_ids": [rejected_id],
            }
        ],
    }
    checked = AttachmentFullTextVerifiedAnalysisV1.model_validate(data)
    gaps = checked.request_coverage.missing({c.claim_id for c in snapshot.verified_claims})
    assert len(gaps) == 1
    assert gaps[0].candidate_claim_ids == (rejected_id,)
