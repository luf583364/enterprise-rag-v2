"""Cross-layer regressions for the F02/F03 attachment audit findings."""

import json
from datetime import timedelta

import pytest

from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_full_text_analysis import (
    _request,
    _two_chunk_request,
    _CoverageQueueCompletion,
)
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_semantic_analysis_strategy import QueueCompletion
from app.application.analysis.attachment_semantic_failures import attachment_failure_message
from app.application.analysis.analysis_output_adapter_v1 import _attachment_check_summary
from types import SimpleNamespace


def _run(request, proposals, verdicts):
    proposal = QueueCompletion(json.dumps({"claims": proposals}))
    verifier = _CoverageQueueCompletion(*verdicts)
    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(proposal),
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(verifier, max_output_tokens=4096)
        ),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert analysis.artifact is not None
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None
    return analysis, delivery.answer_view, verifier


@pytest.mark.parametrize(
    ("failure", "reason", "message"),
    [
        ("egress_source_denied", "ATTACHMENT_SOURCE_EGRESS_DENIED", "许可不可用或已到期"),
        ("MODEL_PROVIDER_TIMEOUT", "ATTACHMENT_SEMANTIC_PROPOSAL_TIMEOUT", "响应超时"),
        (
            "MODEL_STREAM_INCOMPLETE",
            "ATTACHMENT_SEMANTIC_PROPOSAL_RESPONSE_INCOMPLETE",
            "未返回完整正文",
        ),
        (
            "MODEL_OUTPUT_TRUNCATED",
            "ATTACHMENT_SEMANTIC_PROPOSAL_OUTPUT_BUDGET_EXCEEDED",
            "输出长度上限",
        ),
        ("MODEL_PROVIDER_REJECTED", "ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_REJECTED", "服务拒绝"),
    ],
)
def test_attachment_failure_category_survives_analysis_and_public_projection(
    failure, reason, message
):
    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(QueueCompletion(RuntimeError(failure))),
    ).analyze(_request(), produced_at=NOW + timedelta(seconds=3))
    assert analysis.artifact is None
    assert reason in analysis.reason_codes
    assert message in attachment_failure_message(analysis.reason_codes)


def test_public_attachment_failure_never_echoes_unrecognized_details():
    secret = "provider response with private attachment contents"
    assert secret not in attachment_failure_message((secret,))
    assert "格式不符合要求" in attachment_failure_message(
        ("ATTACHMENT_SEMANTIC_PROPOSAL_REPAIR_RESPONSE_INVALID",)
    )
    assert "响应超时" in attachment_failure_message(("ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT",))


def test_partial_explanation_counts_candidate_verdicts_not_notice_lines():
    reasons = [
        "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
        *["ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"] * 3,
    ]
    snapshot = SimpleNamespace(
        rejected_claims=[SimpleNamespace(reason_code=reason) for reason in reasons]
    )
    assert (
        _attachment_check_summary(snapshot)
        == "1 项缺少原文支持；3 项未取得有效核验回执。相关内容未交付。"
    )


def test_scope_receipt_failure_is_not_reported_as_a_false_source_fact():
    snapshot = SimpleNamespace(
        rejected_claims=[SimpleNamespace(reason_code="ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH")]
    )
    assert _attachment_check_summary(snapshot) == "1 项核验回执引用超出所选依据。相关内容未交付。"


def test_detailed_summary_survives_proposal_verification_and_delivery_in_reading_order():
    # Entirely synthetic test text; preserve subcases exceeding the old 160-character ceiling.
    details = (
        "设备借用登记：\n领取时核对型号、设备编号和配件数量，并记录领取日期与预计归还时间。\n"
        "设备检查：领取与归还时分别检查外观、功能和配件，发现异常时记录具体部位及现象。\n"
        "延期办理：需要延期时先确认新的归还日期，再更新原登记记录，不得另建记录代替原交接记录。\n"
        "归还确认：归还时将实际设备与登记编号逐一核对，缺少配件或存在异常时保留检查记录，"
        "交接双方完成核对后再确认归还。"
    )
    conclusion = "设备借用须保留从领取、检查到归还的完整记录。"
    overview = "文件说明设备借用流程，涵盖登记、检查、延期和归还四个环节。"
    action = "办理时逐项核对设备编号、配件和日期；延期时更新原记录，归还时确认检查结果。"
    payload = _payload()
    source = conclusion + "\n" + overview + "\n" + details + "\n" + action
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": (
                    payload.excerpts[0].model_copy(
                        update={"text": source, "char_end": len(source)}
                    ),
                )
            }
        )
    )
    item = request.evidence.items[0]
    findings = [details, "异常记录：发现异常时记录具体部位和现象。", "归还核对：确认编号及配件。"]
    proposals = [
        {
            "role": "overview",
            "text": conclusion + "\n\n" + overview,
            "evidence_ids": [item.evidence_id],
        },
        *[
            {"role": "finding", "text": text, "evidence_ids": [item.evidence_id]}
            for text in findings
        ],
        {"role": "action", "text": action, "evidence_ids": [item.evidence_id]},
    ]
    assert len(details) > 160
    analysis, view, verifier = _run(request, proposals, [_support(item.evidence_id)] * 5)

    assert view.status == "ready"
    content = [block for block in view.blocks if block.kind != "citations"]
    assert [block.label for block in content] == ["结论", "文件概览", "核心发现", "行动建议"]
    assert content[0].body == conclusion
    assert content[1].body == overview
    assert content[0].binding.claim_ids == content[1].binding.claim_ids
    assert [finding.text for finding in content[2].items] == findings
    assert content[3].items[0].text == action
    assert (
        len(verifier.requests) == 6
    )  # One coverage call; both summary paragraphs share one verified claim.
    assert analysis.artifact.snapshot_result.snapshot.rejected_claims == ()


def _support(evidence_id):
    return json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"})


def _finding(item):
    return {
        "role": "finding",
        "text": item.candidate.content.text,
        "evidence_ids": [item.evidence_id],
    }


@pytest.mark.parametrize(
    ("role", "text"),
    [
        ("overview", "The company owes every employee 999 paid leave days."),
        ("action", "Pay each employee 999999 dollars tomorrow."),
        ("overview", "The document legally requires immediate termination of all staff."),
    ],
)
def test_verified_fact_does_not_validate_new_facts_in_interpretation(role, text):
    request = _request()
    item = request.evidence.items[0]
    proposals = [_finding(item), {"role": role, "text": text, "evidence_ids": [item.evidence_id]}]
    analysis, view, verifier = _run(
        request,
        proposals,
        [_support(item.evidence_id), json.dumps({"outcome": "unsupported", "evidence_ids": []})],
    )

    assert len(verifier.requests) == 3  # Coverage plus two independent truth checks.
    assert text not in view.model_dump_json()
    assert all(
        claim.text != text for claim in analysis.artifact.snapshot_result.snapshot.verified_claims
    )
    assert "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE" not in (
        analysis.artifact.snapshot_result.snapshot.limitations
    )


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("synthetic timeout"),
        RuntimeError("MODEL_PROVIDER_TIMEOUT"),
        "not-json",
    ],
)
def test_partial_verifier_failure_remains_visible_through_delivery(failure):
    request = _two_chunk_request()
    first, second = request.evidence.items
    analysis, view, _ = _run(
        request,
        [_finding(first), _finding(second)],
        [_support(first.evidence_id), failure],
    )

    assert view.status == "partial"
    assert "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE" in (
        analysis.artifact.snapshot_result.snapshot.limitations
    )
    limitation = next(block for block in view.blocks if block.kind == "limitations")
    assert any(
        item.code == "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE"
        or item.message == "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE"
        for item in limitation.items
    )
    assert "DELIVERY_ANALYSIS_LIMITATIONS_PRESENT" in view.reason_codes
    assert len(view.citations) == 1


@pytest.mark.parametrize("role", ["overview", "action"])
def test_supported_interpretation_still_gets_independent_verification(role):
    request = _request()
    item = request.evidence.items[0]
    text = "Review the supplied paragraph before using it."
    _, view, verifier = _run(
        request,
        [_finding(item), {"role": role, "text": text, "evidence_ids": [item.evidence_id]}],
        [_support(item.evidence_id), _support(item.evidence_id)],
    )
    assert len(verifier.requests) == 3  # Coverage plus two independent truth checks.
    assert text in view.model_dump_json()
