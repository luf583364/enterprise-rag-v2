"""Output structure stays distinct from source facts without waiving evidence checks."""

import json

import pytest

from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    review_units,
    validate_alignment,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2


def record_units():
    record = AttachmentRecordSetV1(
        title="登记情况",
        columns=("对象", "待处理事项", "来源性质"),
        rows=(("样品甲", "该登记记录仅确认验收，不能确认当前待办", "原文明确"),),
    )
    return review_units(record, record.claim_text, "fact")


def test_output_headers_are_not_labeled_as_source_facts_but_cells_remain_factual():
    units = record_units()
    assert {u["review_role"] for u in units if u["presentation_allowed"]} == {
        "presentation_with_embedded_facts"
    }
    assert {u["review_role"] for u in units if u["position"] == "record_cell"} == {"source_fact"}
    assert (
        "".join(u["text"] for u in units if u["path"] == "claim.content.rows[0][1]")
        == "该登记记录仅确认验收，不能确认当前待办"
    )


@pytest.mark.parametrize("path", ["claim.content.columns[1]", "claim.content.rows[0][1]"])
def test_negative_review_keeps_the_rejected_coordinate_and_remains_rejected(path):
    units = record_units()
    response = json.loads(minimum_response(units, "fact"))
    target = next(u for u in units if u["path"] == path)
    decision = next(d for d in response["units"] if d["id"] == target["id"])
    decision.clear()
    decision.update(
        id=target["id"],
        verdict="unsupported",
        reason="insufficient",
        evidence=[],
        gap="所选证据不能支持该断言。",
    )
    payload = AlignmentPayload.model_validate(response)
    assert payload.outcome == "unsupported"
    summary = validate_alignment(payload, units, {"Q1": ("E1", "样品甲已验收。")}, "fact")
    assert summary.startswith(f"{path} ({target['id']}):")
    assert "所选证据不能支持该断言。" in summary
    if path.startswith("claim.content.rows["):
        assert json.dumps(target["text"], ensure_ascii=False) in summary


def test_heading_role_never_authorizes_an_unquoted_positive_or_cell_as_presentation():
    units = record_units()
    bank = {"Q1": ("E1", "样品甲已验收。")}
    response = json.loads(minimum_response(units, "fact"))
    header = next(u for u in units if u["path"] == "claim.content.columns[1]")
    next(d for d in response["units"] if d["id"] == header["id"])["evidence"] = []
    with pytest.raises(AlignmentProtocolError, match="every positive unit requires"):
        validate_alignment(AlignmentPayload.model_validate(response), units, bank, "fact")
    response = json.loads(minimum_response(units, "fact"))
    cell = next(u for u in units if u["path"] == "claim.content.rows[0][0]")
    next(d for d in response["units"] if d["id"] == cell["id"])["reason"] = "presentation"
    with pytest.raises(AlignmentProtocolError, match="cannot bypass review"):
        validate_alignment(AlignmentPayload.model_validate(response), units, bank, "fact")


@pytest.mark.parametrize("prefix", ["另外，", "此外，", "同时，", "因此，", "另外，此外，"])
def test_connective_stays_with_its_assertion_without_waiving_its_facts(prefix):
    text = "已登记验收。" + prefix + "负责人尚无法确认。"
    units = review_units(None, text, "fact")
    assert [unit["text"] for unit in units] == ["已登记验收。", prefix + "负责人尚无法确认。"]
    assert all(text[u["start"] : u["end"]] == u["text"] for u in units)
    assert "".join(u["text"] for u in units) == text
    assert not units[-1]["presentation_allowed"]
    raw = json.loads(minimum_response(units, "fact"))
    raw["units"][-1]["evidence"] = []
    with pytest.raises(AlignmentProtocolError, match="every positive unit requires"):
        validate_alignment(
            AlignmentPayload.model_validate(raw), units, {"Q1": ("E1", "已登记验收。")}, "fact"
        )


def test_protocol_repair_locates_changed_conjunction_without_accepting_paraphrased_receipt():
    units = review_units(None, "适用于试用与交接。", "fact")
    raw = json.loads(minimum_response(units, "fact"))
    raw["units"][0]["parts"][0]["fragment"] = "适用于试用和交接。"
    with pytest.raises(AlignmentProtocolError, match="expected '与交接。', received '和交接。'"):
        validate_alignment(
            AlignmentPayload.model_validate(raw),
            units,
            {"Q1": ("E1", "适用于试用与交接。")},
            "fact",
        )


@pytest.mark.parametrize(
    "statement,source,rejected",
    [
        ("登记快照中无未结事项记载", "| 项目甲 | 已登记 |", True),
        ("无未结事项（按该快照）", "| 项目甲 | 已登记 |", True),
        ("无未结事项（按该快照）", "项目甲无未结事项记载。", True),
        ("按该快照无法确认当前未结事项", "| 项目甲 | 已登记 |", False),
        ("无未结事项（按该快照）", "| 项目甲 | 已登记 | 无未结事项 |", False),
        ("本文未列后续待办", "| 项目甲 | 已验收 |\n本表为历史快照。", True),
        ("本文未列后续复核记录", "复核窗口没有登记记录。", True),
        ("该材料未列明复核结论", "| 项目甲 | 已受理 | 无 |", True),
        ("本文未列后续待办", "项目甲：本文未列后续待办。", False),
        ("根据该表无法确认当前后续待办", "| 项目甲 | 已验收 |", False),
        ("原文未列入候选名单", "| 项目甲 | 未入选 |", False),
        ("快照中该项目未列待复核事项", "| 项目甲 | 已验收 |", True),
        ("无法确认该项目是否未列入记录", "| 项目甲 | 已验收 |", False),
        ("登记表未见待处理事项", "| 项目甲 | 已验收 |\n本表为历史快照，不代表实时状态。", True),
        ("记录未提供复核结论", "| 项目甲 | 已受理 |", True),
        ("材料没有说明复核日期", "| 项目甲 | 已受理 |", True),
        ("未查到负责人", "记录范围仅为历史登记。", True),
        ("登记表未见待处理事项", "项目甲：登记表未见待处理事项。", False),
        ("材料没有说明复核日期", "材料没有说明复核日期。", False),
        ("按历史登记无法确认负责人", "记录范围仅为历史登记。", False),
        ("没有提供负责人姓名", "本文没有给出维修步骤、负责人姓名或联系方式。", False),
        ("全文没有给出任何保修期限", "本文未提供最长保存期限、保修期限、运输温度。", False),
        ("没有提供负责人姓名", "本文没有给出负责人电话。", True),
        ("没有提供保修期限和负责人姓名", "本文未提供保修期限。", True),
        (
            "没有给出负责人姓名（或负责人电话）",
            "本文没有给出负责人姓名。没有提供负责人电话。",
            False,
        ),
    ],
)
def test_record_scope_does_not_turn_absence_of_evidence_into_a_negative_fact(
    statement, source, rejected
):
    record = AttachmentRecordSetV1(
        title="登记", columns=("对象", "状态"), rows=(("项目甲", statement),)
    )
    units = review_units(record, record.claim_text, "fact")
    receipt = AlignmentPayload.model_validate_json(minimum_response(units, "fact"))
    summary = validate_alignment(receipt, units, {"Q1": ("E1", source)}, "fact")
    if rejected:
        assert summary.startswith("claim.content.rows[0][1]") and "无法确认" in summary
    else:
        assert summary is None


def test_missing_evidence_in_heading_and_body_reports_both_locations():
    content = AttachmentDocumentContentV2(
        slot="finding",
        title="项目甲：快照中无待复核事项登记",
        body="项目甲已验收，没有为该项目另列待复核事项。",
    )
    units = review_units(content, "", "fact")
    payload = json.loads(minimum_response(units, "fact"))
    title = next(unit for unit in payload["units"] if unit["id"] == units[0]["id"])
    title["reason"] = "presentation"
    summary = validate_alignment(
        AlignmentPayload.model_validate(payload),
        units,
        {"Q1": ("E1", "| 项目甲 | 已验收 |\n本表为历史快照。")},
        "fact",
    )
    assert "claim.content.title" in summary and "claim.content.body" in summary


@pytest.mark.parametrize(
    "statement,source",
    [
        ("该台账中项目甲未列复核日期。", "该台账中项目甲未列复核日期。"),
        ("材料未记载三月及以后的执行情况。", "材料未记载三月及以后的安排或执行情况。"),
    ],
)
def test_explicit_absence_in_original_is_preserved_in_narrative(statement, source):
    content = AttachmentDocumentContentV2(slot="finding", title="登记情况", body=statement)
    units = review_units(content, "", "fact")
    receipt = AlignmentPayload.model_validate_json(minimum_response(units, "fact"))
    assert validate_alignment(receipt, units, {"Q1": ("E1", source)}, "fact") is None


@pytest.mark.parametrize("semantic_rejection", [False, True])
def test_repair_feedback_distinguishes_the_bad_clause_from_supported_text_in_same_cell(
    semantic_rejection,
):
    record = AttachmentRecordSetV1(
        title="登记",
        columns=("对象", "登记状态", "当前进展"),
        rows=(("项目甲", "已受理", "该记录未列后续进展；按历史快照无法确认当前进展。"),),
    )
    units = review_units(record, record.claim_text, "fact")
    payload = json.loads(minimum_response(units, "fact"))
    target = next(u for u in units if u["text"] == "该记录未列后续进展；")
    if semantic_rejection:
        decision = next(d for d in payload["units"] if d["id"] == target["id"])
        decision.clear()
        decision.update(
            id=target["id"],
            verdict="unsupported",
            reason="insufficient",
            evidence=[],
            gap="材料不能证明该缺项。",
        )
    summary = validate_alignment(
        AlignmentPayload.model_validate(payload),
        units,
        {"Q1": ("E1", "项目甲已受理。该表为历史快照，不代表当前实时进展。")},
        "fact",
    )
    assert "拒绝片段" in summary and "该记录未列后续进展；" in summary
    assert "同一字段已通过" in summary and "按历史快照无法确认当前进展。" in summary
    assert "修订后仍须核验" in summary

    # An untrusted or incomplete receipt cannot supply retained positive text.
    payload["units"][-1]["evidence"] = ["Q-OUTSIDE"]
    from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptScopeError

    with pytest.raises(EvidencePromptScopeError):
        validate_alignment(
            AlignmentPayload.model_validate(payload),
            units,
            {"Q1": ("E1", "项目甲已受理。")},
            "fact",
        )


def test_retained_repair_context_excludes_each_deterministically_rejected_fragment():
    record = AttachmentRecordSetV1(
        title="执行情况",
        columns=("项目", "情况"),
        rows=(("项目甲", "项目甲按时交付；项目甲完成验收。"),),
    )
    units = review_units(record, record.claim_text, "fact")
    receipt = AlignmentPayload.model_validate_json(minimum_response(units, "fact"))
    summary = validate_alignment(
        receipt, units, {"Q1": ("E1", "项目甲通常按时交付；项目甲通常完成验收。")}, "fact"
    )
    assert "频率限定" in summary
    assert "同一字段已通过" not in summary


@pytest.mark.parametrize(
    "text,should_reject",
    [
        ("文档提醒不得把没有异常记录等同于通过认证。", False),
        ("该文件说明禁止将没有事故记录视为通过认证。", False),
        ("文档说明没有异常记录。", True),
        ("文档提醒不得把没有异常记录等同于通过认证；文档说明没有异常记录。", True),
        ("文档提醒不得把未见异常等同于通过认证。", False),
    ],
)
def test_prohibited_absence_inference_is_not_an_assertion_that_records_are_absent(
    text, should_reject
):
    content = AttachmentDocumentContentV2(slot="finding", body=text)
    units = review_units(content, "", "fact")
    receipt = AlignmentPayload.model_validate_json(minimum_response(units, "fact"))
    summary = validate_alignment(
        receipt,
        units,
        {"Q1": ("E1", "不得把没有异常记录等同于通过认证。禁止将没有事故记录视为通过认证。")},
        "fact",
    )
    assert (summary is not None) == should_reject
