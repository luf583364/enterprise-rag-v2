"""v5 part/relationship contract; scripted decisions do not establish model accuracy."""

import copy
import json
from pathlib import Path

import pytest

from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    review_units,
    validate_alignment,
)
from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptScopeError
from app.tests._retained_artifacts import retained_artifact


def fixture(text="Inspect the pump in May and June.", kind="fact"):
    units = review_units(None, text, kind)
    return (
        units,
        json.loads(minimum_response(units, kind)),
        {"Q1": ("E1", "Inspect the pump in May.")},
    )


def test_partial_support_cannot_become_whole_sentence_support():
    units, raw, bank = fixture()
    good = {"verdict": "supported", "reason": "source_support", "evidence": ["Q1"]}
    raw["units"][0]["parts"] = [
        dict(fragment="Inspect the pump in May ", **good),
        dict(
            fragment="and June.",
            verdict="unsupported",
            reason="insufficient",
            evidence=[],
            gap="June is not recorded.",
        ),
    ]
    parsed = AlignmentPayload.model_validate(raw)
    assert parsed.outcome == "unsupported" and parsed.units[0].verdict == "supported"
    assert validate_alignment(parsed, units, bank, "fact") == "U1.parts[1]: June is not recorded."


@pytest.mark.parametrize("aspect", ["action_object", "time_scope", "polarity_condition"])
def test_relationship_failure_overrides_all_positive_parts(aspect):
    units, raw, bank = fixture()
    relation = next(r for r in raw["units"][0]["relations"] if r["relation"] == aspect)
    relation.update(
        verdict="uncertain", reason="uncertain", evidence=[], gap="This relationship is unresolved."
    )
    parsed = AlignmentPayload.model_validate(raw)
    assert parsed.outcome == "unsupported"
    assert aspect in validate_alignment(parsed, units, bank, "fact")


@pytest.mark.parametrize(
    "damage",
    [
        "no_parts",
        "drop",
        "repeat",
        "invent",
        "missing_relation",
        "duplicate_relation",
        "unjustified_na",
    ],
)
def test_incomplete_or_fabricated_positive_proof_is_protocol_failure(damage):
    units, raw, bank = fixture()
    unit = raw["units"][0]
    if damage == "no_parts":
        unit.pop("parts")
    elif damage == "drop":
        unit["parts"][0]["fragment"] = "Inspect the pump in May."
    elif damage == "repeat":
        unit["parts"] *= 2
    elif damage == "invent":
        unit["parts"][0]["fragment"] = "All inspections completed."
    elif damage == "missing_relation":
        unit["relations"].pop()
    elif damage == "duplicate_relation":
        unit["relations"][0] = copy.deepcopy(unit["relations"][1])
    else:
        unit["relations"][0].update(verdict="not_applicable", reason="not_applicable", evidence=[])
    with pytest.raises(AlignmentProtocolError):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")


def test_paraphrase_proposal_and_reasoned_nonapplicability_preserve_existing_semantics():
    for text, kind in [
        ("The valve was examined.", "fact"),
        ("Propose examining the west wing.", "recommendation"),
    ]:
        units, raw, bank = fixture(text, kind)
        raw["units"][0]["relations"][1].update(
            verdict="not_applicable",
            reason="not_applicable",
            evidence=[],
            gap="No time is asserted by this candidate.",
        )
        assert validate_alignment(AlignmentPayload.model_validate(raw), units, bank, kind) is None


def test_proposal_does_not_hide_unsupported_factual_premise():
    text = "After June completion, propose a review."
    units, raw, bank = fixture(text, "recommendation")
    raw["units"][0]["parts"] = [
        dict(
            fragment="After June completion, ",
            verdict="unsupported",
            reason="insufficient",
            evidence=[],
            gap="Completion is unrecorded.",
            fact_fragment="June completion",
        ),
        dict(fragment="propose a review.", verdict="supported", reason="proposal", evidence=["Q1"]),
    ]
    parsed = AlignmentPayload.model_validate(raw)
    assert parsed.outcome == "unsupported"
    assert "Completion is unrecorded" in validate_alignment(parsed, units, bank, "recommendation")


def test_child_quote_scope_and_role_checks_are_not_weaker_than_whole_unit():
    units, raw, bank = fixture()
    raw["units"][0]["parts"][0]["evidence"] = ["outside"]
    with pytest.raises(EvidencePromptScopeError):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")
    raw["units"][0]["parts"][0].update(evidence=["Q1"], reason="proposal")
    with pytest.raises(AlignmentProtocolError, match="only recommendations"):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")


def test_concise_negative_receipt_needs_no_positive_proof():
    units, _, bank = fixture()
    raw = {
        "units": [
            dict(
                id="U1",
                verdict="uncertain",
                reason="uncertain",
                evidence=[],
                gap="June status unknown.",
            )
        ]
    }
    assert (
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")
        == "June status unknown."
    )


def test_explicit_positive_aggregate_cannot_override_part_rejection():
    _, raw, _ = fixture()
    raw["outcome"] = "supported"
    raw["units"][0]["parts"][0].update(
        verdict="unsupported", reason="insufficient", gap="Not supported."
    )
    assert AlignmentPayload.model_validate(raw).outcome == "unsupported"


def test_one_feedback_contains_all_independent_structure_quote_and_role_failures():
    units, raw, bank = fixture("First;Second")
    first, second = raw["units"]
    first.pop("parts")
    first.pop("relations")
    first.update(evidence=[], reason="proposal")
    second["parts"][0]["evidence"] = []
    second["relations"][0].update(verdict="not_applicable", reason="not_applicable", evidence=[])
    with pytest.raises(AlignmentProtocolError) as exc:
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")
    feedback = str(exc.value)
    assert "units[U1].parts" in feedback and "units[U1].relations" in feedback
    assert "units[U1] (claim.text): evidence:" in feedback
    assert "only recommendations" in feedback
    assert "U2.parts[0]: evidence:" in feedback
    assert "U2.relations[action_object]: not_applicable needs" in feedback


def test_later_scope_fault_stops_repair_despite_earlier_structure_errors():
    units, raw, bank = fixture("First;Second")
    raw["units"][0].pop("parts")
    raw["units"][1]["relations"][0]["evidence"] = ["OUTSIDE"]
    with pytest.raises(EvidencePromptScopeError):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "fact")


def test_saved_r46_first_response_reports_missing_proofs_and_empty_quote_together():
    run = Path(__file__).resolve().parents[4] / "tests/dsh_comparison_runtime/seams52-fixed"
    records = [
        json.loads(line)
        for line in retained_artifact((run / "R46_actual_added_future.jsonl"))
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    raw = next(
        row["raw_public_response"] for row in records if row.get("status") == "call_returned"
    )
    rid = records[0]["request_id"]
    wire = next(
        json.loads(line)
        for line in retained_artifact((run / "model-wire.jsonl"))
        .read_text(encoding="utf-8")
        .splitlines()
        if json.loads(line)["request_id"] == rid
    )
    prompt = wire["request"]["messages"][-1]["content"]
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    bank = {q["id"]: (e["evidence_id"], q["text"]) for e in data["evidence"] for q in e["quotes"]}
    with pytest.raises(AlignmentProtocolError) as exc:
        validate_alignment(
            AlignmentPayload.model_validate_json(raw), data["review_units"], bank, "fact"
        )
    feedback = str(exc.value)
    assert "units[U1].parts" in feedback and "units[U1].relations" in feedback
    assert "units[U1] (claim.content.title): evidence:" in feedback
    # Replaying structural validation cannot establish whether U7's model verdict improves.
