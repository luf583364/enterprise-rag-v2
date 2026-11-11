from __future__ import annotations

from datetime import timedelta

from app.application.analysis.attachment_targeted_analysis import (
    AttachmentTargetedAnalysisCoordinator,
)
from app.application.delivery.attachment_targeted_delivery import (
    ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE,
    AttachmentTargetedDeliveryCoordinator,
)
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.answer_view_model import LimitationsBlockV1, RefusalBlockV1
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_targeted_analysis import _request


def _case():
    request = _request()
    analysis = AttachmentTargetedAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )
    assert analysis.artifact is not None
    return request.evidence, analysis.artifact


def test_targeted_delivery_limits_citations_to_actual_hit_subset_and_surfaces_scope_notice() -> (
    None
):
    evidence, analysis = _case()

    result = AttachmentTargetedDeliveryCoordinator().deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "delivered_with_limitations"
    assert result.failure_code is None
    assert result.answer_view is not None
    assert result.plan_result is not None
    assert result.plan_result.plan is not None
    assert result.delivery_plan_ref == result.plan_result.plan.to_ref()
    # The user authorized A+B, but the verified answer cites only the actual A hit.
    assert analysis.requested_attachment_refs == (
        "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    )
    assert analysis.hit_attachment_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)
    assert {item.file_id for item in result.answer_view.citations} == {
        "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
    assert {item.evidence_id for item in result.answer_view.citations} == set(
        analysis.selected_evidence_ids
    )
    limitations = [
        item
        for block in result.answer_view.blocks
        if isinstance(block, LimitationsBlockV1)
        for item in block.items
    ]
    assert ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE in {item.message for item in limitations}
    assert "ATTACHMENT_TARGETED_SCOPE_LIMITATION_VISIBLE" in result.answer_view.reason_codes


def test_targeted_delivery_projects_no_hit_as_citation_free_typed_refusal() -> None:
    analysis_result = AttachmentTargetedAnalysisCoordinator().analyze(
        _request(no_hit=True),
        produced_at=NOW + timedelta(seconds=3),
    )
    assert analysis_result.artifact is None
    assert analysis_result.analysis_output is not None

    result = AttachmentTargetedDeliveryCoordinator().project_refusal(
        analysis_result.analysis_output,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "refused"
    assert result.failure_code == "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT"
    assert result.answer_view is not None
    assert result.answer_view.status == "refused"
    assert result.answer_view.citations == ()
    block = next(item for item in result.answer_view.blocks if isinstance(item, RefusalBlockV1))
    assert block.reason_code == "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT"
    assert result.delivery_plan_ref == result.answer_view.delivery_plan_ref


def test_targeted_delivery_projects_low_confidence_as_citation_free_typed_refusal() -> None:
    no_hit = AttachmentTargetedAnalysisCoordinator().analyze(
        _request(no_hit=True),
        produced_at=NOW + timedelta(seconds=3),
    )
    assert no_hit.analysis_output is not None
    values = no_hit.analysis_output.model_dump(
        mode="python", exclude={"schema_version", "content_hash", "reason_codes"}
    )
    low_confidence = AnalysisOutputEnvelopeV1.create(
        **values,
        reason_codes=("ATTACHMENT_TARGETED_LOW_CONFIDENCE",),
    )

    result = AttachmentTargetedDeliveryCoordinator().project_refusal(
        low_confidence,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "refused"
    assert result.failure_code == "ATTACHMENT_TARGETED_LOW_CONFIDENCE"
    assert result.answer_view is not None
    block = next(item for item in result.answer_view.blocks if isinstance(item, RefusalBlockV1))
    assert block.reason_code == "ATTACHMENT_TARGETED_LOW_CONFIDENCE"
    assert block.title == "检索结果置信度不足"


def test_targeted_delivery_rejects_analysis_hit_scope_that_exceeds_cited_evidence() -> None:
    evidence, analysis = _case()
    changed = analysis.model_copy(
        update={
            "hit_attachment_refs": (
                "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            )
        }
    )

    result = AttachmentTargetedDeliveryCoordinator().deliver(
        evidence,
        changed,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "refused"
    assert result.failure_code in {
        "ATTACHMENT_TARGETED_DELIVERY_INPUT_CONTRACT_INVALID",
        "ATTACHMENT_TARGETED_DELIVERY_HIT_SUBSET_MISMATCH",
    }
