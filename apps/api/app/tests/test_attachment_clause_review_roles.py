"""Candidate clause isolation and typed advice boundaries, not a semantic oracle."""

import json
from pathlib import Path

import pytest

from app.tests.retained_replay import retained_replay_text
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    minimum_response,
    quote_bank,
    review_units,
    validate_alignment,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.tests.test_attachment_semantic_entailment_verifier import _claim


def test_candidate_comma_units_preserve_offsets_and_source_sentence_context():
    body = "甲与乙都重要，它们分别对应两个结果；线上交流往往有限，因此不能绝对化。文件为a.docx，数值3.14。"
    document = AttachmentDocumentContentV2(slot="finding", title="内容", body=body)
    units = [
        unit
        for unit in review_units(document, document.claim_text, "fact")
        if unit["path"] == "claim.content.body"
    ]
    assert [unit["text"] for unit in units] == [
        "甲与乙都重要，",
        "它们分别对应两个结果；",
        "线上交流往往有限，",
        "因此不能绝对化。",
        "文件为a.docx，",
        "数值3.14。",
    ]
    assert "".join(unit["text"] for unit in units) == body
    assert all(body[unit["start"] : unit["end"]] == unit["text"] for unit in units)
    sources, _ = quote_bank({"E1": body})
    assert sources["E1"][0]["text"] == "甲与乙都重要，它们分别对应两个结果；"
    assert "".join(quote["text"] for quote in sources["E1"]) == body


@pytest.mark.parametrize("boundary", ["。", "；", ";"])
def test_later_typed_action_sentence_is_not_forced_to_be_an_existing_fact(boundary):
    body = f"建议每周记录一次，用完整句子表达{boundary}也可以按个人时间安排复述练习。"
    document = AttachmentDocumentContentV2(slot="recommendation", body=body, audience="读者")
    units = review_units(document, document.claim_text, "recommendation")
    body_units = [unit for unit in units if unit["path"] == "claim.content.body"]
    assert all(unit["review_role"] == "proposal_with_embedded_facts" for unit in body_units)
    value = json.loads(minimum_response(units, "recommendation"))
    second = next(unit for unit in value["units"] if unit["id"] == body_units[-1]["id"])
    assert second["reason"] == "proposal"
    assert (
        validate_alignment(
            AlignmentPayload.model_validate(value),
            units,
            {"Q1": ("E1", "材料另外列出复述方法。")},
            "recommendation",
        )
        is None
    )


def test_raw_and_record_advice_are_not_reclassified_by_document_sentence_rule():
    raw = "建议记录。建议复述。"
    record = AttachmentRecordSetV1(
        title="建议", columns=("行动", "来源"), rows=((raw, "补充建议"),)
    )
    for content, text in ((None, raw), (record, record.claim_text)):
        units = review_units(content, text, "recommendation")
        assert all(unit["review_role"] != "embedded_factual_context" for unit in units)
        assert (
            validate_alignment(
                AlignmentPayload.model_validate(
                    json.loads(minimum_response(units, "recommendation"))
                ),
                units,
                {"Q1": ("E1", "原文列出记录与复述。")},
                "recommendation",
            )
            is None
        )


def test_only_neutral_advice_labels_can_use_presentation_without_a_quote():
    document = AttachmentDocumentContentV2(
        slot="recommendation", audience="读者", body="建议检查阀门。已出现泄漏。（补充建议）"
    )
    units = review_units(document, document.claim_text, "recommendation")
    value = json.loads(minimum_response(units, "recommendation"))
    bank = {"Q1": ("E1", "原文列出阀门检查和泄漏。")}
    labels = [unit for unit in units if unit.get("neutral_label")]
    assert [unit["text"] for unit in labels] == ["（补充建议）"]
    for decision in value["units"]:
        if any(unit["id"] == decision["id"] for unit in labels):
            decision.update(reason="presentation", evidence=[])
    assert (
        validate_alignment(AlignmentPayload.model_validate(value), units, bank, "recommendation")
        is None
    )
    assertion = next(unit for unit in units if unit["text"] == "已出现泄漏。")
    next(decision for decision in value["units"] if decision["id"] == assertion["id"])["reason"] = (
        "presentation"
    )
    with pytest.raises(ValueError, match="cannot bypass review"):
        validate_alignment(AlignmentPayload.model_validate(value), units, bank, "recommendation")


@pytest.mark.parametrize("wire_index", [7, 8, 15, 16])
def test_actual46_neutral_label_receipts_replay_without_changing_semantic_verdicts(wire_index):
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    wire = json.loads(
        retained_replay_text(evidence / "dsh-comparison-integrated46-1-model-wire.json")
    )
    call = wire[wire_index]
    prompt = next(
        message["content"]
        for message in call["request"]["messages"]
        if "VERIFICATION_DATA_START\n" in message.get("content", "")
    )
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    receipt = AlignmentPayload.model_validate_json(
        call["response"]["choices"][0]["message"]["content"]
    )
    bank = {
        quote["id"]: (item["evidence_id"], quote["text"])
        for item in data["evidence"]
        for quote in item["quotes"]
    }
    for candidate in data["candidates"]:
        prefix = candidate["id"] + "."
        local = AlignmentPayload(
            units=tuple(
                unit.model_copy(update={"id": unit.id.removeprefix(prefix)})
                for unit in receipt.units
                if unit.id.startswith(prefix)
            )
        )
        original_units = [
            {**unit, "id": unit["id"].removeprefix(prefix)}
            for unit in data["review_units"]
            if unit["id"].startswith(prefix)
        ]
        with pytest.raises(ValueError):
            validate_alignment(local, original_units, bank, "recommendation")
        document = AttachmentDocumentContentV2.model_validate(candidate["claim"]["content"])
        current_units = review_units(document, document.claim_text, "recommendation")
        assert [(u["id"], u["text"], u["start"], u["end"]) for u in current_units] == [
            (u["id"], u["text"], u["start"], u["end"]) for u in original_units
        ]
        # The historical naked-positive receipt predates parts/relations. The
        # display-label repair cannot silently upgrade it to a v5 proof.
        with pytest.raises(ValueError, match="parts|relations"):
            validate_alignment(local, current_units, bank, "recommendation")


def test_later_proposal_does_not_need_spurious_protocol_repair():
    document = AttachmentDocumentContentV2(
        slot="recommendation",
        audience="读者",
        body="建议每周记录一次，用完整句子表达。也可以按个人时间安排复述练习。",
    )
    source, claim = _claim(text=document.claim_text, evidence_text="材料列出记录经历和复述方法。")
    claim = claim.model_copy(update={"statement_kind": "recommendation"})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            value = json.loads(minimum_response(data["review_units"], "recommendation"))
            if len(requests) == 1:
                for unit in value["units"]:
                    unit["reason"] = "proposal"
            return json.dumps(value)

    result = AttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_output_tokens=4096
    ).verify(claim, source.evidence)
    assert result.outcome == "supported", (
        result.reason_code,
        result.unsupported_summary,
        len(requests),
    )
    assert [request.operation for request in requests] == ["verification_reduce"]


def test_actual44_second_sentence_factual_rejection_still_reaches_revision():
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    wire = json.loads(
        retained_replay_text(evidence / "dsh-comparison-integrated44-1-model-wire.json")
    )
    call = wire[7]
    prompt = next(
        message["content"]
        for message in call["request"]["messages"]
        if "VERIFICATION_DATA_START\n" in message.get("content", "")
    )
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    candidate = next(candidate for candidate in data["candidates"] if candidate["id"] == "C1")
    document = AttachmentDocumentContentV2.model_validate(candidate["claim"]["content"])
    actual = json.loads(call["response"]["choices"][0]["message"]["content"])
    original_verdict = next(unit for unit in actual["units"] if unit["id"] == "C1.U2")
    assert original_verdict["reason"] == "proposal" and original_verdict["verdict"] == "supported"
    units = review_units(document, document.claim_text, "recommendation")
    contextual = next(
        unit for unit in units if unit["text"] == "长期坚持书写本身也是在锻炼第三视角的表达能力。"
    )
    assert contextual["review_role"] == "proposal_with_embedded_facts"
    # Retain the actual old false-positive above. A controlled negative receipt
    # checks the existing factual rejection route, not a claim of model repair.
    value = json.loads(minimum_response(units, "recommendation"))
    decision = next(unit for unit in value["units"] if unit["id"] == contextual["id"])
    decision.update(
        verdict="unsupported",
        reason="insufficient",
        evidence=[],
        fact_fragment=contextual["text"],
        gap="书写与第三视角之间的关系未获原文支持。",
        parts=[],
        relations=[],
    )
    bank = {
        quote["id"]: (item["evidence_id"], quote["text"])
        for item in data["evidence"]
        for quote in item["quotes"]
    }
    summary = validate_alignment(
        AlignmentPayload.model_validate(value), units, bank, "recommendation"
    )
    rejection, retained = summary.splitlines()
    assert rejection == "书写与第三视角之间的关系未获原文支持。"
    assert json.loads(retained.split("：", 1)[1]) == [
        {key: unit[key] for key in ("path", "start", "end", "text")}
        for unit in units
        if unit["path"] == contextual["path"] and unit["id"] != contextual["id"]
    ]


@pytest.mark.parametrize("position", [0, 1, 4])
def test_actual53_optional_second_clause_keeps_the_typed_advice_role(position):
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    proof = json.loads(
        retained_replay_text(evidence / "seams53-recommendation-role-first-deviation.json")
    )
    observed = proof["actual_observations"][position]
    prompt = observed["request"]["messages"][0]["content"]
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    previous = observed["input_unit"]
    claim = (
        next(c["claim"] for c in data["candidates"] if c["id"] == previous["candidate_id"])
        if "candidate_id" in previous
        else data["claim"]
    )
    document = AttachmentDocumentContentV2.model_validate(claim["content"])
    units = review_units(document, document.claim_text, "recommendation")
    actual = next(
        u for u in units if u["path"] == previous["path"] and u["start"] == previous["start"]
    )
    assert actual["text"] == previous["text"] and actual["end"] == previous["end"]
    assert actual["review_role"] == "proposal_with_embedded_facts"
    assert not actual["presentation_allowed"]  # The label is not a special bypass.
    assert observed["raw_judgement"]["verdict"] == "unsupported"  # Real old failure is retained.
    bank = {q["id"]: (e["evidence_id"], q["text"]) for e in data["evidence"] for q in e["quotes"]}
    controlled = json.loads(minimum_response(units, "recommendation"))
    assert (
        validate_alignment(
            AlignmentPayload.model_validate(controlled), units, bank, "recommendation"
        )
        is None
    )
    # The controlled valid response proves the protocol permits advice here,
    # not that the model will change its saved negative judgement.


def test_second_sentence_existing_fact_still_rejects_with_its_exact_fragment():
    document = AttachmentDocumentContentV2(
        slot="recommendation",
        audience="读者",
        body="建议安排设备复检。上个月所有设备均已通过验收。",
    )
    units = review_units(document, document.claim_text, "recommendation")
    raw = json.loads(minimum_response(units, "recommendation"))
    fact = next(u for u in units if u["text"] == "上个月所有设备均已通过验收。")
    decision = next(u for u in raw["units"] if u["id"] == fact["id"])
    decision.update(
        verdict="unsupported",
        reason="insufficient",
        evidence=[],
        parts=[],
        relations=[],
        gap="材料只有检查安排，没有全部验收记录。",
        fact_fragment=fact["text"],
    )
    parsed = AlignmentPayload.model_validate(raw)
    assert parsed.outcome == "unsupported"
    bank = {"Q1": ("E1", "材料记录设备检查安排。")}
    summary = validate_alignment(parsed, units, bank, "recommendation")
    rejection, retained = summary.splitlines()
    assert rejection == "材料只有检查安排，没有全部验收记录。"
    assert json.loads(retained.split("：", 1)[1]) == [
        {
            "path": fact["path"],
            "start": 0,
            "end": fact["start"],
            "text": "建议安排设备复检。",
        }
    ]
    decision.pop("fact_fragment")
    with pytest.raises(ValueError, match="exact fact_fragment"):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")


def test_other_topic_optional_second_sentence_and_quote_scope_remain_checked():
    document = AttachmentDocumentContentV2(
        slot="recommendation",
        audience="读者",
        body="建议每次演练后记录发现的问题。复盘时间也可由参与者协商。",
    )
    units = review_units(document, document.claim_text, "recommendation")
    raw = json.loads(minimum_response(units, "recommendation"))
    bank = {"Q1": ("E1", "通知安排了消防演练。")}
    assert (
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")
        is None
    )
    raw["units"][1]["parts"][0]["evidence"] = ["outside"]
    from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptScopeError

    with pytest.raises(EvidencePromptScopeError):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")


def test_role_version_flows_to_single_batch_verifiers_and_reuse_key():
    from app.application.analysis.attachment_verification_alignment import (
        ALIGNMENT_PROTOCOL_VERSION,
        ALIGNMENT_INSTRUCTIONS,
    )
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        BatchAttachmentSemanticEntailmentVerifier,
    )
    from app.application.analysis import attachment_analysis_reuse

    assert ALIGNMENT_PROTOCOL_VERSION == "attachment-alignment.v5.4"
    assert AttachmentSemanticEntailmentVerifier.verifier_version == ALIGNMENT_PROTOCOL_VERSION
    assert (
        BatchAttachmentSemanticEntailmentVerifier.verifier_version
        == ALIGNMENT_PROTOCOL_VERSION + "-batch"
    )
    assert attachment_analysis_reuse.ALIGNMENT_PROTOCOL_VERSION == ALIGNMENT_PROTOCOL_VERSION
    assert "Protocol " + ALIGNMENT_PROTOCOL_VERSION in ALIGNMENT_INSTRUCTIONS
