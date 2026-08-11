"""Contract tests for governed BadCase review and evaluation association."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.domain.observability.badcase_review_link import (
    BADCASE_ASSOCIATION_KINDS,
    BADCASE_REVIEW_CASE_SCHEMA_VERSION,
    BADCASE_REVIEW_LINK_SCHEMA_VERSION,
    BadCaseDispositionInputV1,
    BadCaseReviewArtifactRefV1,
    BadCaseReviewAssociationV1,
    BadCaseReviewCaseV1,
    BadCaseReviewInputV1,
    BadCaseReviewLinkV1,
)

NOW = datetime(2026, 8, 10, 14, 0, tzinfo=timezone.utc)


def _association(
    kind: str,
    *,
    status: str = "not_recorded",
    artifacts: tuple[BadCaseReviewArtifactRefV1, ...] = (),
    reason_codes: tuple[str, ...] = ("ASSOCIATION_NOT_RECORDED",),
) -> BadCaseReviewAssociationV1:
    return BadCaseReviewAssociationV1.model_validate(
        {
            "kind": kind,
            "status": status,
            "artifacts": artifacts,
            "reason_codes": reason_codes,
        }
    )


def _link(**updates: object) -> BadCaseReviewLinkV1:
    values: dict[str, object] = {
        "case_id": "case-batch-b-1",
        "request_id": "req-batch-b-1",
        "revision": 1,
        "label": "evidence_answer_conflict",
        "target_module": "evidence_mapping",
        "expected_answer": "应当引用已核验的证据。",
        "note": "人工复核确认引用不一致。",
        "reviewer_actor_id": "admin-reviewer-1",
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(updates)
    return BadCaseReviewLinkV1.model_validate(values)


def _case(**updates: object) -> BadCaseReviewCaseV1:
    review = _link()
    values: dict[str, object] = {
        "case_id": review.case_id,
        "case_status": "pending",
        "query": "为什么回答没有对应证据？",
        "source_request_id": review.request_id,
        "review_authority": "governed",
        "label": review.label,
        "target_module": review.target_module,
        "expected_answer": review.expected_answer,
        "note": review.note,
        "review_link": review,
        "associations": (
            _association(
                "operation_snapshot",
                status="available",
                artifacts=(BadCaseReviewArtifactRefV1(artifact_id=review.request_id),),
                reason_codes=("OPERATION_SNAPSHOT_AVAILABLE",),
            ),
            _association("execution_evidence_comparison"),
            _association(
                "analysis_shadow_evaluation",
                status="disabled",
                reason_codes=("ANALYSIS_SHADOW_REVIEW_DISABLED",),
            ),
        ),
        "created_at": NOW,
        "promoted_at": None,
    }
    values.update(updates)
    return BadCaseReviewCaseV1.model_validate(values)


def test_review_contracts_are_versioned_frozen_and_forbid_unknown_fields() -> None:
    review = _link()
    case = _case()

    assert review.schema_version == BADCASE_REVIEW_LINK_SCHEMA_VERSION
    assert case.schema_version == BADCASE_REVIEW_CASE_SCHEMA_VERSION

    with pytest.raises(ValidationError):
        review.revision = 2  # type: ignore[misc]

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        BadCaseReviewLinkV1.model_validate({**review.model_dump(), "metadata": {"x": 1}})


def test_associations_use_fixed_order_and_available_requires_safe_artifacts() -> None:
    case = _case()

    assert tuple(item.kind for item in case.associations) == BADCASE_ASSOCIATION_KINDS

    with pytest.raises(ValidationError, match="fixed association order"):
        _case(associations=tuple(reversed(case.associations)))

    with pytest.raises(ValidationError, match="available association requires artifacts"):
        _association(
            "operation_snapshot",
            status="available",
            artifacts=(),
            reason_codes=("OPERATION_SNAPSHOT_AVAILABLE",),
        )

    with pytest.raises(ValidationError, match="unavailable association cannot expose artifacts"):
        _association(
            "analysis_shadow_evaluation",
            status="disabled",
            artifacts=(BadCaseReviewArtifactRefV1(artifact_id="analysis-evaluation-1"),),
            reason_codes=("ANALYSIS_SHADOW_REVIEW_DISABLED",),
        )


def test_governed_authority_requires_matching_review_and_request_anchor() -> None:
    review = _link()

    with pytest.raises(ValidationError, match="governed authority requires review_link"):
        _case(review_link=None)

    with pytest.raises(ValidationError, match="only governed authority may carry review_link"):
        _case(review_authority="legacy")

    with pytest.raises(
        ValidationError, match="review_link request_id must match source_request_id"
    ):
        _case(source_request_id="req-another")

    with pytest.raises(ValidationError, match="review fields must match review_link"):
        _case(label="another_label")

    legacy = _case(
        review_authority="legacy",
        review_link=None,
        label="legacy_label",
        target_module="retrieval",
        expected_answer="legacy expected answer",
        note="legacy note",
    )
    assert legacy.review_authority == "legacy"
    assert legacy.review_link is None
    assert review.revision == 1


def test_review_input_uses_closed_business_fields_and_revision() -> None:
    modules = {
        "routing",
        "authorization",
        "context_resolution",
        "retrieval",
        "evidence_mapping",
        "execution",
        "analysis",
        "slot_extraction",
        "ingestion_ocr",
        "performance",
        "db",
        "other",
    }
    for target_module in modules:
        payload = BadCaseReviewInputV1(
            label="owner_review",
            target_module=target_module,
            expected_answer="",
            note="needs more evidence",
            expected_revision=None,
        )
        assert payload.target_module == target_module

    with pytest.raises(ValidationError):
        BadCaseReviewInputV1(
            label="owner_review",
            target_module="model_magic",  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        BadCaseReviewInputV1(
            label="owner_review",
            target_module="other",
            expected_revision=0,
        )

    assert BadCaseDispositionInputV1(expected_review_revision=1).expected_review_revision == 1


def test_revision_timestamps_and_terminal_status_are_closed() -> None:
    with pytest.raises(ValidationError):
        _link(revision=0)

    with pytest.raises(ValidationError, match="timezone-aware"):
        _link(updated_at=NOW.replace(tzinfo=None))

    with pytest.raises(ValidationError, match="timestamps are not monotonic"):
        _link(updated_at=NOW - timedelta(seconds=1))

    with pytest.raises(ValidationError, match="promoted case requires promoted_at"):
        _case(case_status="promoted")

    with pytest.raises(ValidationError, match="only promoted case may carry promoted_at"):
        _case(case_status="pending", promoted_at=NOW)

    promoted = _case(case_status="promoted", promoted_at=NOW + timedelta(seconds=1))
    assert promoted.case_status == "promoted"


def test_artifact_ids_hashes_and_reason_codes_are_safe_and_unique() -> None:
    with pytest.raises(ValidationError):
        BadCaseReviewArtifactRefV1(artifact_id="../../secret")

    with pytest.raises(ValidationError):
        BadCaseReviewArtifactRefV1(artifact_id="evaluation-1", artifact_hash="A" * 64)

    artifact = BadCaseReviewArtifactRefV1(
        artifact_id="evaluation-1",
        artifact_hash="a" * 64,
    )
    with pytest.raises(ValidationError, match="artifact IDs must be unique"):
        _association(
            "analysis_shadow_evaluation",
            status="available",
            artifacts=(artifact, artifact),
            reason_codes=("ANALYSIS_EVALUATION_AVAILABLE",),
        )

    with pytest.raises(ValidationError, match="reason codes must be unique"):
        _association(
            "analysis_shadow_evaluation",
            status="not_recorded",
            reason_codes=("EVALUATION_NOT_RECORDED", "EVALUATION_NOT_RECORDED"),
        )

    with pytest.raises(ValidationError):
        _association(
            "analysis_shadow_evaluation",
            status="not_recorded",
            reason_codes=("unsafe reason",),
        )


def test_contract_field_names_exclude_free_metadata_and_runtime_payloads() -> None:
    forbidden = {
        "metadata",
        "sql",
        "prompt",
        "credential",
        "raw_row",
        "connection",
        "evidence",
        "evaluation_metrics",
        "judgement",
    }
    models = (
        BadCaseReviewArtifactRefV1,
        BadCaseReviewAssociationV1,
        BadCaseReviewInputV1,
        BadCaseDispositionInputV1,
        BadCaseReviewLinkV1,
        BadCaseReviewCaseV1,
    )

    for model in models:
        assert forbidden.isdisjoint(model.model_fields)
