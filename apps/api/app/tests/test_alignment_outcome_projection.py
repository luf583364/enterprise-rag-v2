"""Server aggregation and typed review roles; no fake proves semantic accuracy."""

import copy
import json
from pathlib import Path

import pytest

from app.tests.retained_replay import retained_replay_text
from app.application.analysis.attachment_verification_alignment import (
    ALIGNMENT_INSTRUCTIONS,
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    review_units,
    validate_alignment,
)
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1


def decision(verdict="supported"):
    value = {"id": "U1", "evidence": ["Q1"], "reason": "source_support", "verdict": verdict}
    if verdict != "supported":
        value.update(
            reason="insufficient", gap="The source does not establish the assigned relationship."
        )
    return value


@pytest.mark.parametrize("aggregate", [None, "outcome", "aggregate_outcome"])
@pytest.mark.parametrize("verdict", ["supported", "unsupported"])
def test_server_derives_result_and_accepts_only_consistent_legacy_aggregate(aggregate, verdict):
    text = "An assigned relationship."
    units = review_units(None, text, "fact")
    raw = (
        json.loads(minimum_response(units, "fact"))
        if verdict == "supported"
        else {
            "units": [decision(verdict)],
        }
    )
    if aggregate:
        raw[aggregate] = verdict
    before = copy.deepcopy(raw)
    parsed = AlignmentPayload.model_validate(raw)
    source = text if verdict == "supported" else "The source lists two matters."
    summary = validate_alignment(parsed, units, {"Q1": ("E1", source)}, "fact")
    assert parsed.outcome == verdict and raw == before
    assert (summary is None) == (verdict == "supported")


@pytest.mark.parametrize(
    "extra",
    [
        {"outcome": "unsupported"},
        {"aggregate_outcome": "unsupported"},
        {"outcome": None},
        {"aggregate_outcome": None},
        {"outcome": "supported", "aggregate_outcome": "supported"},
        {"aggregate": "supported"},
        {"checks": ["PPPP"]},
        {"aggregate_outcome": "acceptable"},
    ],
)
def test_ambiguous_inconsistent_unknown_or_unscoped_legacy_aggregate_is_rejected(extra):
    with pytest.raises(ValueError):
        AlignmentPayload.model_validate({"units": [decision()], **extra})


@pytest.mark.parametrize("change", ["missing", "duplicate", "unknown"])
def test_derived_positive_cannot_bypass_full_unit_coverage(change):
    units = review_units(None, "First。Second。", "fact")
    values = [decision()]
    if change == "duplicate":
        values.append(decision())
    if change == "unknown":
        values[0]["id"] = "U99"
    parsed = AlignmentPayload.model_validate({"units": values})
    with pytest.raises(ValueError):
        validate_alignment(parsed, units, {"Q1": ("E1", "Source.")}, "fact")


@pytest.mark.parametrize(
    "kind,role",
    [
        ("fact", "source_fact"),
        ("inference", "inference_with_embedded_facts"),
        ("recommendation", "proposal_with_embedded_facts"),
    ],
)
def test_server_roles_do_not_guess_kind_from_candidate_words(kind, role):
    raw = "This is a recommendation。It always works。"
    units = review_units(None, raw, kind)
    assert {unit["review_role"] for unit in units} == {role}
    assert "".join(unit["text"] for unit in units) == raw


def test_mixed_advice_keeps_old_advice_eligible_without_classifying_all_old_cells_as_fact():
    content = AttachmentRecordSetV1(
        title="Practice",
        columns=("Action", "Source", "Check"),
        rows=(("Write weekly", "补充建议", "补充建议：Keep a practice log"),),
        supplementary_columns=(2,),
    )
    units = review_units(content, content.claim_text, "recommendation")
    cells = [unit for unit in units if unit["path"].startswith("claim.content.rows")]
    assert [unit["review_role"] for unit in cells] == [
        "preserved_content",
        "preserved_content",
        "supplementary_advice",
    ]
    payload = json.loads(minimum_response(units, "recommendation"))
    assert set(payload) == {"units"}
    assert (
        validate_alignment(
            AlignmentPayload.model_validate(payload),
            units,
            {"Q1": ("E1", "Writing can clarify an account.")},
            "recommendation",
        )
        is None
    )
    assert content.claim_text == json.dumps(
        content.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def test_fact_cannot_use_proposal_reason_even_with_a_real_quote():
    units = review_units(None, "The two matters have assigned meanings.", "fact")
    value = decision()
    value["reason"] = "proposal"
    with pytest.raises(ValueError, match="only recommendations"):
        validate_alignment(
            AlignmentPayload.model_validate({"units": [value]}),
            units,
            {"Q1": ("E1", "The two matters are mentioned together.")},
            "fact",
        )


@pytest.mark.parametrize("wire_index", [4, 5, 6])
def test_actual42_complete_aggregate_alias_is_protocol_compatible_not_semantic_proof(wire_index):
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    wire = json.loads(
        retained_replay_text(evidence / "dsh-comparison-integrated42-1-model-wire.json")
    )
    call = wire[wire_index]
    raw = call["response"]["choices"][0]["message"]["content"]
    payload = json.loads(raw)
    assert payload.get("aggregate_outcome") == "supported" and "outcome" not in payload
    # Original saved bytes are not edited or turned into a business golden answer.
    parsed = AlignmentPayload.model_validate(payload)
    assert parsed.outcome == "supported"
    assert len(parsed.units) == len(payload["units"])


def test_actual42_false_positive_remains_a_semantic_counterexample_not_claimed_fixed():
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    wire = json.loads(
        retained_replay_text(evidence / "dsh-comparison-integrated42-1-model-wire.json")
    )
    parsed = AlignmentPayload.model_validate(
        json.loads(wire[2]["response"]["choices"][0]["message"]["content"])
    )
    # The model explicitly supported the disputed relation. Aggregate projection
    # alone cannot detect a semantic error inside an otherwise complete verdict.
    assert parsed.outcome == "supported"
    assert all(unit.verdict == "supported" for unit in parsed.units)


@pytest.mark.parametrize("wire_index", [3, 11])
def test_actual46_fact_expansion_is_still_a_semantic_counterexample(wire_index):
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
    parsed = AlignmentPayload.model_validate_json(
        call["response"]["choices"][0]["message"]["content"]
    )
    bank = {
        quote["id"]: (item["evidence_id"], quote["text"])
        for item in data["evidence"]
        for quote in item["quotes"]
    }
    unit = next(unit for unit in data["review_units"] if unit["id"] == "U7")
    decision = next(unit for unit in parsed.units if unit.id == "U7")
    assert "给过去/未来" in unit["text"]
    assert "过去的五年十年" in bank["Q10"][1] and "未来" not in bank["Q10"][1]
    assert decision.reason == "source_support" and decision.evidence == ("Q9", "Q10")
    # The historical false positive also lacks the proof required by the current protocol.
    with pytest.raises(
        AlignmentProtocolError, match=r"U7\].parts must cover its exact text"
    ) as error:
        validate_alignment(parsed, data["review_units"], bank, "fact")
    assert "units[U7].relations must assess every relation exactly once" in str(error.value)


def test_prompt_requests_compact_evidence_first_units_without_duplicate_aggregate():
    assert 'Return exactly {"units":[...]}' in ALIGNMENT_INSTRUCTIONS
    assert "{id,evidence,reason,verdict}" in ALIGNMENT_INSTRUCTIONS
    assert "Do not repeat fact_fragment for a positive unit" in ALIGNMENT_INSTRUCTIONS
