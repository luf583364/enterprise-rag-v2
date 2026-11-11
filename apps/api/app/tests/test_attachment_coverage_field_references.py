"""Private field references bind existing candidate content, never infer coverage."""

import json

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.tests.test_attachment_coverage_domain_feedback import context, task
from app.tests.test_attachment_request_coverage_runtime import covered_comparisons


@pytest.mark.parametrize(
    "mode",
    [
        "field",
        "legacy",
        "repair_field",
        "missing_claim",
        "missing_outcome",
        "unknown_field",
        "cross_candidate",
        "both_forms",
        "unknown_anchor",
        "unknown_valid",
    ],
)
def test_actual_coverage_payload_and_binding_preserve_existing_contract(mode):
    contents = [
        {
            "content": {
                "slot": "finding",
                "title": "Presentation heading",
                "body": "The record describes May, not June.",
                "items": [
                    {"text": "June status cannot be confirmed."},
                    {"text": "Obtain the June inspection record."},
                ],
            },
            "statement_kind": "fact",
        },
        {
            "content": {"slot": "finding", "body": "The second recorded task is pending."},
            "statement_kind": "fact",
        },
    ]
    analysis, candidates = context("Explain the current state.", contents)
    before = analysis.model_dump(), candidates.model_dump()
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = task(request)
            first, second = data["candidates"]
            assert first["answer_fields"] == [
                {"id": "C1.F1", "text": "The record describes May, not June."},
                {"id": "C1.F2", "text": "June status cannot be confirmed."},
                {"id": "C1.F3", "text": "Obtain the June inspection record."},
            ]
            assert second["answer_fields"] == [
                {"id": "C2.F1", "text": "The second recorded task is pending."}
            ]
            assert all(f["text"] != "Presentation heading" for f in first["answer_fields"])
            comparison = covered_comparisons("C1", first["answer_fields"][0]["text"])
            quote = {"claim_id": "C1", "field_id": "C1.F1"}
            if mode == "legacy":
                quote = {"claim_id": "C1", "text": first["answer_fields"][0]["text"]}
            elif mode == "repair_field" and len(calls) == 1:
                quote = {"claim_id": "C1", "text": "The record describes May."}
            elif mode == "unknown_field":
                quote["field_id"] = "C1.F999"
            elif mode == "cross_candidate":
                quote["field_id"] = "C2.F1"
            elif mode == "both_forms":
                quote["text"] = first["answer_fields"][0]["text"]
            comparison[1]["answer_quotes"] = [quote]
            unit = {
                "id": "R1",
                "completion": "answered",
                "information_state": "determinate",
                "claims": ["C1", "C2"] if mode == "missing_claim" else ["C1"],
                "comparisons": comparison,
            }
            if mode == "missing_outcome":
                comparison[1].update(
                    outcome="missing", answer_quotes=[], reason="No substantive answer."
                )
            if mode in {"unknown_anchor", "unknown_valid"}:
                unit.update(
                    information_state="bounded_unknown",
                    explanation="The current record is missing.",
                    uncertainty={"claim_id": "C1", "text": "June status cannot be confirmed."},
                    resolution={"claim_id": "C1", "text": "Obtain the June inspection record."},
                )
                comparison[1].update(
                    outcome="unknown", answer_quotes=[{"claim_id": "C1", "field_id": "C1.F2"}]
                )
                if mode == "unknown_anchor":
                    unit["uncertainty"] = {"claim_id": "C1", "field_id": "C1.F2"}
            return json.dumps({"units": [unit]})

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_output_tokens=8192
    ).review_request_coverage(analysis, candidates)
    assert before == (analysis.model_dump(), candidates.model_dump())
    if mode in {"field", "legacy", "repair_field", "unknown_valid", "missing_outcome"}:
        assert receipt.failure_code is None and len(calls) == (2 if mode == "repair_field" else 1)
        if mode == "repair_field":
            assert task(calls[0]) == task(calls[1])
            feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
            assert "answer quote must occur in substantive candidate content" in feedback
        unit = receipt.items[0]
        if mode == "missing_outcome":
            assert unit.completion == "unanswered" and unit.information_state == "not_assessed"
        else:
            assert unit.completion == "answered"
            expected = (
                "June status cannot be confirmed."
                if mode == "unknown_valid"
                else "The record describes May, not June."
            )
            assert unit.comparisons[1].answer_quotes[0].text == expected
            assert unit.information_state == (
                "bounded_unknown" if mode == "unknown_valid" else "determinate"
            )
        assert "field_id" not in json.dumps(receipt.model_dump(mode="json"))
    else:
        assert (
            receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
            and not receipt.items
        )
        assert len(calls) == 2 and task(calls[0]) == task(calls[1])
        feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
        if mode in {"unknown_field", "cross_candidate"}:
            assert "field_id must reference a listed answer field of candidate C1" in feedback
        elif mode == "missing_claim":
            assert "each response claim needs actual answer content" in feedback
            assert "declared candidates: C1, C2" in feedback and "quoted candidates: C1" in feedback
        else:
            assert "Invalid response fields:" in feedback
