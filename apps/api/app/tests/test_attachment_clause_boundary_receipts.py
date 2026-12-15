"""Mechanical receipt boundary compatibility; no claim about future model accuracy."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptScopeError
from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    review_units,
    validate_alignment,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.tests.test_verification_alignment_v3 import Completion, data
from app.tests.test_attachment_semantic_entailment_verifier import _claim


@pytest.mark.parametrize("reply_index", [0, 1])
def test_saved_kimi_s04_retains_substantive_guards_and_repairs_boundary_only(tmp_path, reply_index):
    folder = (
        Path(__file__).resolve().parents[4]
        / "tests/dsh_comparison_runtime/seams55-initial-qualification"
    )
    path = folder / "S04_explicit_new_proposal.jsonl"
    if not path.exists():
        pytest.skip("Requires retained S04 real trace; controlled boundary tests remain mandatory.")
    request_id = json.loads(path.read_text(encoding="utf-8").splitlines()[0])["request_id"]
    rows = [
        json.loads(line)
        for line in (folder / "model-wire.jsonl").read_text(encoding="utf-8").splitlines()
        if request_id in line
    ]
    row = rows[reply_index]
    saved = data(type("Saved", (), {"prompt": row["request"]["messages"][0]["content"]})())
    raw = row["response"]["choices"][0]["message"]["content"]
    source = "".join(q["text"] for evidence in saved["evidence"] for q in evidence["quotes"])
    handoff, claim = _claim(text=saved["claim"]["text"], evidence_text=source)
    claim = claim.model_copy(update={"statement_kind": "recommendation"})
    completion = Completion(raw)
    result = AttachmentSemanticEntailmentVerifier(
        completion, max_output_tokens=4096, repair_protocol=True
    ).verify(claim, handoff.evidence)
    actual = data(completion.requests[0])
    assert actual["review_units"] == saved["review_units"]
    assert [e["quotes"] for e in actual["evidence"]] == [e["quotes"] for e in saved["evidence"]]
    assert actual["claim"]["text"] == saved["claim"]["text"]
    assert completion.respond == raw
    if reply_index == 0:
        assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
        assert len(completion.requests) == 2
        assert "presentation" in completion.requests[1].prompt
        assert "evidence:" in completion.requests[1].prompt
    else:
        assert result.outcome == "supported"
        assert len(completion.requests) == 1
    (tmp_path / f"s04-boundary-{reply_index}.json").write_text(
        json.dumps(
            {
                "offline_replay": True,
                "new_supplier_calls": 0,
                "source": str(path),
                "response_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                "candidate_units_and_evidence_unchanged": True,
                "result": result.model_dump(mode="json"),
                "program_completion_calls": len(completion.requests),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "mode",
    [
        "boundary",
        "exact",
        "lost_character",
        "lost_negation",
        "lost_digit",
        "lost_internal_punctuation",
        "reordered",
        "overlap",
        "inserted",
        "terminal_field_comma",
        "noncontiguous_next",
        "different_field",
        "lost_full_stop",
        "lost_semicolon",
        "unknown_quote",
        "presentation_without_evidence",
        "missing_relation",
        "negative_part",
    ],
)
def test_boundary_receipt_does_not_excuse_content_or_semantic_errors(mode):
    text = "Do not omit 12 (red) devices，keep the record。"
    if mode == "terminal_field_comma":
        text = "Do not omit 12 (red) devices，"
    if mode == "lost_full_stop":
        text = text.replace("，", "。")
    if mode == "lost_semicolon":
        text = text.replace("，", "；")
    units = review_units(None, text, "fact")
    raw = json.loads(minimum_response(units, "fact"))
    unit = raw["units"][0]
    unit["parts"][0]["fragment"] = units[0]["text"][:-1]
    if mode == "exact":
        unit["parts"][0]["fragment"] = units[0]["text"]
    elif mode == "lost_character":
        unit["parts"][0]["fragment"] = unit["parts"][0]["fragment"][:-1]
    elif mode == "lost_negation":
        unit["parts"][0]["fragment"] = unit["parts"][0]["fragment"].replace("not ", "")
    elif mode == "lost_digit":
        unit["parts"][0]["fragment"] = unit["parts"][0]["fragment"].replace("12", "1")
    elif mode == "lost_internal_punctuation":
        unit["parts"][0]["fragment"] = unit["parts"][0]["fragment"].replace("(", "")
    elif mode == "reordered":
        unit["parts"][0]["fragment"] = "devices Do not omit 12 (red)"
    elif mode == "overlap":
        unit["parts"].append(copy.deepcopy(unit["parts"][0]))
    elif mode == "inserted":
        unit["parts"][0]["fragment"] += "!"
    elif mode == "noncontiguous_next":
        units[1]["start"] += 1
    elif mode == "different_field":
        units[1]["path"] = "claim.content.note"
    elif mode == "unknown_quote":
        unit["parts"][0]["evidence"] = ["Q999"]
    elif mode == "presentation_without_evidence":
        unit["parts"][0].update(reason="presentation", evidence=[])
    elif mode == "missing_relation":
        unit["relations"].pop()
    elif mode == "negative_part":
        unit["parts"][0].update(
            verdict="unsupported", reason="insufficient", gap="The count is not recorded."
        )
    before = copy.deepcopy((raw, units))
    payload = AlignmentPayload.model_validate(raw)
    if mode in {"boundary", "exact"}:
        assert validate_alignment(payload, units, {"Q1": ("E1", text)}, "fact") is None
    elif mode == "negative_part":
        assert payload.outcome == "unsupported"
        assert "The count is not recorded." in validate_alignment(
            payload, units, {"Q1": ("E1", text)}, "fact"
        )
    else:
        with pytest.raises(
            EvidencePromptScopeError if mode == "unknown_quote" else AlignmentProtocolError
        ):
            validate_alignment(payload, units, {"Q1": ("E1", text)}, "fact")
    assert (raw, units) == before


@pytest.mark.parametrize("fragment,evidence", [("：", []), ("不", []), ("：", ["Q999"])])
def test_separate_separator_can_join_a_valid_part_without_skipping_fact_or_scope_checks(
    fragment, evidence
):
    text = "交接：保留批次单"
    units = review_units(None, text, "fact")
    raw = json.loads(minimum_response(units, "fact"))
    first = raw["units"][0]["parts"][0]
    raw["units"][0]["parts"] = [
        {**first, "fragment": "交接"},
        {
            "fragment": fragment,
            "verdict": "not_applicable",
            "reason": "not_applicable",
            "evidence": evidence,
        },
        {**first, "fragment": "保留批次单"},
    ]
    if fragment != "：" or evidence:
        with pytest.raises(ValidationError):
            AlignmentPayload.model_validate(raw)
        return
    payload = AlignmentPayload.model_validate(raw)
    assert validate_alignment(payload, units, {"Q1": ("E1", text)}, "fact") is None
    assert "".join(p.fragment for p in payload.units[0].parts) == text
    assert raw["units"][0]["parts"][0]["fragment"] == "交接"
