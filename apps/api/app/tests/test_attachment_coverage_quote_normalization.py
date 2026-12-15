"""Lossless existing coverage quote DTO binding, not a semantic acceptance oracle."""

import json

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_semantic_entailment_verifier import (
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.tests.test_attachment_request_coverage_runtime import handoff, REF, covered_comparisons


def check(fields, quote, *, extra_claim=None, witness=None, repair=None, record=False):
    content = (
        {
            "statement_kind": "fact",
            "source_type_column": 2,
            "record_set": {
                "title": "清单",
                "columns": ["项目", "状态", "来源类型"],
                "rows": [[*fields, "原文明确"]],
            },
        }
        if record
        else {
            "document": {
                "slot": "overview",
                "title": "资料概览",
                "items": [{"text": text} for text in fields],
            }
        }
    )
    raw = {"claims": [{"source_refs": [REF], **content}]}
    if extra_claim:
        raw["claims"].append(
            {
                "source_refs": [REF],
                "document": {"slot": "finding", "title": "另一项", "body": extra_claim},
            }
        )
    proposal = AttachmentAnalysisDraftV1.model_validate(raw)
    analysis_input = AnalysisHandoffServiceV2().prepare(handoff("整理材料。")).analysis_input
    candidates = AttachmentDraftStrategy(proposal).propose(analysis_input)
    before = analysis_input.model_dump(), candidates.model_dump()
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            target = next(
                c for c in data["candidates"] if c["content"].get("title") in {"资料概览", "清单"}
            )
            cid = target["id"]
            text = repair if repair and len(calls) == 2 else quote
            comparisons = covered_comparisons(cid, text, unknown=witness is not None)
            unit = {
                "id": "R1",
                "completion": "answered",
                "information_state": "bounded_unknown" if witness else "determinate",
                "claims": [cid],
                "comparisons": comparisons,
            }
            if witness:
                unit.update(
                    explanation="资料不足，候选说明了边界和待补资料。",
                    uncertainty={"claim_id": cid, "text": fields[0]},
                    resolution={"claim_id": cid, "text": fields[1]},
                )
                unit[witness]["text"] = quote
                comparisons[1]["answer_quotes"][0]["text"] = fields[0]
            return json.dumps({"units": [unit]}, ensure_ascii=False)

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), max_output_tokens=8192, repair_protocol=repair is not None
    ).review_request_coverage(analysis_input, candidates)
    assert before == (analysis_input.model_dump(), candidates.model_dump())
    return receipt, calls


@pytest.mark.parametrize(
    "fields,record",
    [
        (("甲设备待检查。", "乙设备已检查。"), False),
        (("First section.", "Second section."), False),
        (("阀门甲", "待确认"), True),
    ],
)
def test_unique_complete_consecutive_fields_become_existing_separate_quotes(fields, record):
    receipt, calls = check(fields, "".join(fields), record=record)
    assert receipt.failure_code is None and len(calls) == 1
    quotes = receipt.items[0].comparisons[1].answer_quotes
    assert tuple(q.text for q in quotes) == fields
    assert len({q.claim_id for q in quotes}) == 1
    assert "".join(q.text for q in quotes) == "".join(fields)


@pytest.mark.parametrize(
    "fields,quote,extra",
    [
        (("甲设备", "乙设备"), "乙设备甲设备", None),
        (("甲设备", "乙设备"), "甲设备，乙设备", None),
        (("甲设备", "乙设备"), "设备乙设备", None),
        (("甲设备", "乙设备"), "甲设备乙设", None),
        (("甲设备", "乙设备", "甲设备", "乙设备"), "甲设备乙设备", None),
        (("甲设备", "乙设备"), "甲设备丙设备", "丙设备"),
        (("甲设备", "乙设备"), "资料概览甲设备", None),
    ],
)
def test_changed_ambiguous_partial_cross_claim_or_title_quotes_stay_invalid(fields, quote, extra):
    receipt, calls = check(fields, quote, extra_claim=extra)
    assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert not receipt.items and len(calls) == 1


@pytest.mark.parametrize("witness", ["uncertainty", "resolution"])
def test_singular_unknown_witness_never_accepts_combined_fields(witness):
    fields = ("本期状态无法确认。", "需要本期检查记录。")
    receipt, calls = check(fields, "".join(fields), witness=witness)
    assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert not receipt.items and len(calls) == 1


def test_direct_single_field_substring_remains_valid_and_malformed_quote_keeps_one_repair():
    receipt, calls = check(("甲设备待确认。", "乙设备。"), "待确认")
    assert receipt.failure_code is None and len(calls) == 1
    assert [q.text for q in receipt.items[0].comparisons[1].answer_quotes] == ["待确认"]
    receipt, calls = check(("甲设备", "乙设备"), "甲设备和乙设备", repair="甲设备乙设备")
    assert receipt.failure_code is None
    assert [call.operation for call in calls] == ["verification_reduce", "verification_repair"]
    assert "answer_quotes[0]" in calls[1].prompt and "PREVIOUS_RESPONSE_JSON" in calls[1].prompt
    assert [q.text for q in receipt.items[0].comparisons[1].answer_quotes] == ["甲设备", "乙设备"]
