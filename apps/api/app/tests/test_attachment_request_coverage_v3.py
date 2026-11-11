import pytest
from pydantic import ValidationError

from app.domain.agent_run.attachment_request_coverage import (
    AttachmentRequestCoverageV1,
    AttachmentRequirementCoverageV1,
    COVERAGE_ASPECTS,
)
from app.domain.query_routing.hashing import canonical_sha256


def item(**changes):
    value = dict(
        requirement_id="R1",
        requirement="说明当前状态和所需记录",
        completion="answered",
        information_state="bounded_unknown",
        claim_ids=["C1"],
        explanation="材料仅有历史记录，已交付当前未知及补充记录要求。",
        comparisons=[
            dict(
                aspect=a,
                outcome="matched",
                reason="回应了对应要求",
                answer_quotes=[dict(claim_id="C1", text="状态尚不能确定，需要当前记录。")],
            )
            for a in sorted(COVERAGE_ASPECTS)
        ],
        uncertainty=dict(claim_id="C1", text="状态尚不能确定"),
        resolution=dict(claim_id="C1", text="需要当前记录"),
    )
    value.update(changes)
    return value


def receipt(value, version="attachment-request-coverage.v3"):
    return AttachmentRequestCoverageV1(
        schema_version=version,
        analysis_input_hash="a" * 64,
        candidate_set_hash="b" * 64,
        items=[value],
    )


def test_unknown_is_answered_without_asserting_information_is_determinate():
    review = receipt(item())
    current = review.items[0]
    assert current.responds and not current.is_incomplete
    assert current.effective_completion({"C1"}) == "answered"
    assert current.information_state == "bounded_unknown"
    assert review.missing({"C1"}) == ()
    assert "status" not in current.model_dump()
    assert review.missing(set())[0].candidate_claim_ids == ("C1",)


def test_partial_and_unanswered_drive_existing_gap_path():
    partial = item(completion="partial")
    partial["comparisons"][0].update(outcome="missing", answer_quotes=[], reason="缺少所需材料说明")
    review = receipt(partial)
    assert review.items[0].effective_completion({"C1"}) == "partial"
    assert review.items[0].responds
    assert len(review.missing({"C1"})) == 1
    absent = receipt(
        item(
            completion="unanswered",
            information_state="not_assessed",
            comparisons=[],
            uncertainty=None,
            resolution=None,
        )
    )
    assert not absent.items[0].responds
    assert absent.items[0].effective_completion({"C1"}) == "unanswered"
    assert len(absent.missing({"C1"})) == 1


def test_removed_one_of_multiple_required_candidates_recomputes_completion():
    value = item(claim_ids=["C1", "C2"])
    value["comparisons"][0]["answer_quotes"].append(dict(claim_id="C2", text="所需材料清单"))
    current = receipt(value).items[0]
    assert current.effective_completion({"C1", "C2"}) == "answered"
    assert current.effective_completion({"C1"}) == "partial"
    assert current.effective_completion(set()) == "unanswered"


@pytest.mark.parametrize(
    "changes",
    [
        dict(uncertainty=None),
        dict(resolution=None),
        dict(explanation=None),
        dict(information_state="determinate"),
        dict(information_state="not_assessed"),
        dict(status="answered"),
        dict(completion="partial"),
        dict(claim_ids=[]),
    ],
)
def test_unknown_cannot_be_supported_by_model_label_alone(changes):
    with pytest.raises(ValidationError):
        receipt(item(**changes))


def test_missing_or_unknown_comparison_cannot_be_hidden_under_positive_status():
    value = item(information_state="determinate", uncertainty=None, resolution=None)
    receipt(value)
    value["comparisons"][0]["outcome"] = "unknown"
    with pytest.raises(ValidationError):
        receipt(value)
    value["comparisons"][0].update(outcome="missing", answer_quotes=[])
    with pytest.raises(ValidationError):
        receipt(value)


@pytest.mark.parametrize(
    "version", ["attachment-request-coverage.v1", "attachment-request-coverage.v2"]
)
def test_historical_serialization_and_certainty_remain_unchanged(version):
    legacy = dict(
        requirement_id="R1",
        requirement="历史要求",
        status="answered",
        claim_ids=["C1"],
        explanation=None,
    )
    if version.endswith("v2"):
        legacy["comparisons"] = item()["comparisons"]
    source = dict(
        schema_version=version,
        analysis_input_hash="a" * 64,
        candidate_set_hash="b" * 64,
        items=[legacy],
        failure_code=None,
    )
    parsed = AttachmentRequestCoverageV1.model_validate(source)
    assert parsed.model_dump(mode="json") == source
    assert canonical_sha256(parsed) == canonical_sha256(source)
    assert parsed.items[0].information_state is None
    assert parsed.items[0].completion is None
    assert parsed.items[0].effective_completion({"C1"}) == "answered"
    with pytest.raises(ValidationError):
        receipt(legacy)
    with pytest.raises(ValidationError):
        receipt(item(), version)


def test_legacy_uncertain_does_not_gain_new_information_state():
    value = AttachmentRequirementCoverageV1(
        requirement_id="R",
        requirement="legacy",
        status="uncertain",
        explanation="historical unknown",
        claim_ids=["C"],
    )
    assert value.responds and value.information_state is None
    assert value.effective_completion({"C"}) == "answered"


def test_technical_failure_is_not_an_unknown_answer():
    failure = AttachmentRequestCoverageV1(
        schema_version="attachment-request-coverage.v3",
        analysis_input_hash="a" * 64,
        candidate_set_hash="b" * 64,
        failure_code="ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED",
    )
    assert failure.items == ()
    assert failure.limitations(set()) == ("ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE",)
    with pytest.raises(ValidationError):
        AttachmentRequestCoverageV1(**{**failure.model_dump(), "items": [item()]})
