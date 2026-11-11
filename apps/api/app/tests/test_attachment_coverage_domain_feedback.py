"""Existing coverage DTO errors must reach the one protocol repair, safely."""

import hashlib
import json
from pathlib import Path

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_semantic_entailment_verifier import (
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_request_coverage_runtime import handoff, draft, covered_comparisons


def task(request):
    return json.loads(
        request.prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )


def context(query, contents=None):
    analysis = AnalysisHandoffServiceV2().prepare(handoff(query)).analysis_input
    candidates = AttachmentDraftStrategy(draft()).propose(analysis)
    visible = [
        c
        for c in candidates.claims
        if c.verification_mode in {"semantic_entailment", "premise_bound_interpretation"}
    ]
    if contents:
        # Exact captured candidate text/kind, controlled Evidence fixture: this tests
        # the coverage parser seam, not model quality, source retrieval or Delivery.
        base = visible[0]
        candidates = candidates.model_copy(
            update={
                "claims": tuple(
                    base.model_copy(
                        update={
                            "claim_id": f"private-claim-{index}",
                            "text": AttachmentDocumentContentV2.model_validate(
                                c["content"]
                            ).claim_text,
                            "statement_kind": c["statement_kind"],
                        }
                    )
                    for index, c in enumerate(contents, 1)
                )
            }
        )
    return analysis, candidates


def test_coverage_candidate_changes_follow_the_shared_evidence_prefix():
    analysis, candidates = context("Describe the recorded arrangement.")
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            data = task(request)
            candidate = data["candidates"][0]
            return json.dumps(
                {
                    "units": [
                        {
                            "id": unit["id"],
                            "completion": "answered",
                            "information_state": "determinate",
                            "comparisons": covered_comparisons(
                                candidate["id"], candidate["content"]["body"]
                            ),
                        }
                        for unit in data["request_units"]
                    ]
                }
            )

    first = next(c for c in candidates.claims if c.verification_mode == "semantic_entailment")
    body = AttachmentDocumentContentV2.model_validate_json(first.text)
    revised = first.model_copy(
        update={"text": body.model_copy(update={"body": "Revised arrangement."}).claim_text}
    )
    verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), max_output_tokens=8192)
    for claim in (first, revised):
        result = verifier.review_request_coverage(
            analysis, candidates.model_copy(update={"claims": (claim,)})
        )
        assert result.failure_code is None
    prefix, separator, _ = requests[0].prompt.partition('"candidates":')
    assert separator and '"evidence":' in prefix
    assert requests[1].prompt.startswith(prefix + separator)
    assert task(requests[0])["candidates"] != task(requests[1])["candidates"]


@pytest.mark.parametrize("mode", ["repair", "repeated", "unknown_scope", "quote_only"])
def test_domain_errors_are_aggregated_without_inputs_and_keep_one_repair(mode):
    analysis, candidates = context("Describe the state; explain the next action.")
    before = analysis.model_dump(), candidates.model_dump()
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = task(request)
            first, second = data["candidates"][:2]
            units = []
            for requirement in data["request_units"]:
                comparisons = covered_comparisons(first["id"], first["content"]["body"])
                declared = [first["id"], second["id"]]
                if len(calls) == 2 and mode == "repair":
                    comparisons[1]["answer_quotes"].append(
                        {"claim_id": second["id"], "text": second["content"]["body"]}
                    )
                units.append(
                    {
                        "id": requirement["id"],
                        "completion": "answered",
                        "information_state": "determinate",
                        "claims": declared,
                        "comparisons": comparisons,
                    }
                )
                if mode == "quote_only":
                    units[-1].pop("claims")
            if mode == "unknown_scope":
                units[-1]["claims"].append("C999")
            return json.dumps({"units": units})

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_output_tokens=8192
    ).review_request_coverage(analysis, candidates)
    assert before == (analysis.model_dump(), candidates.model_dump())
    if mode == "quote_only":
        assert len(calls) == 1 and receipt.failure_code is None
        assert all(len(unit.claim_ids) == 1 for unit in receipt.items)
        return
    if mode == "unknown_scope":
        assert receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
        assert len(calls) == 1
        return
    assert len(calls) == 2 and task(calls[0]) == task(calls[1])
    feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
    assert "units[R1]" in feedback and "units[R2]" in feedback
    assert feedback.count("each response claim needs actual answer content") == 2
    assert "declared candidates: C1, C2" in feedback and "quoted candidates: C1" in feedback
    assert all(c.claim_id not in feedback and c.text not in feedback for c in candidates.claims)
    assert "input_value=" not in feedback and "input_type=" not in feedback
    assert (receipt.failure_code is None) == (mode == "repair")
    assert bool(receipt.items) == (mode == "repair")


@pytest.mark.parametrize("record_index", [2, 3])
def test_saved_coverage_missing_quotes_names_both_requirements_without_changing_response(
    tmp_path, record_index
):
    root = Path(__file__).resolve().parents[4]
    wire = root / "tests/dsh_comparison_runtime/model-wire.jsonl"
    run_id = "83ef4bb9497cee46896db868c94b40ba7416a48e0f9f3657691fb5fa433920b5"
    if not wire.is_file():
        pytest.skip("Requires retained seams53 wire; generic feedback tests do not skip.")
    lines = [
        line for line in wire.read_bytes().splitlines(keepends=True) if run_id.encode() in line
    ]
    if len(lines) <= record_index:
        pytest.skip("This checkout has no retained seams53 batch-feedback natural run.")
    row = json.loads(lines[record_index])
    original_prompt = row["request"]["messages"][0]["content"]
    original = json.loads(
        original_prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    response = row["response"]["choices"][0]["message"]["content"]
    public = json.loads(response)
    analysis, candidates = context(original["request"], original["candidates"])
    before = analysis.model_dump(), candidates.model_dump()
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = task(request)
            assert data["request_units"] == original["request_units"]
            assert [(c["id"], c["content"], c["statement_kind"]) for c in data["candidates"]] == [
                (c["id"], c["content"], c["statement_kind"]) for c in original["candidates"]
            ]
            return response  # Never fabricate an improved model decision.

    receipt = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_input_tokens=131072, max_output_tokens=32768
    ).review_request_coverage(analysis, candidates)
    assert before == (analysis.model_dump(), candidates.model_dump())
    assert len(calls) == 2 and task(calls[0]) == task(calls[1])
    assert (
        receipt.failure_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
        and not receipt.items
    )
    feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
    assert "units[R3]" in feedback and "units[R4]" in feedback
    assert feedback.count("each response claim needs actual answer content") == 2
    assert all(c.claim_id not in feedback for c in candidates.claims)
    prior = json.loads(
        calls[1]
        .prompt.split("PREVIOUS_RESPONSE_JSON\n", 1)[1]
        .split("\nEND_PREVIOUS_RESPONSE_JSON", 1)[0]
    )
    for prior_unit, original_unit in zip(prior["units"], public["units"], strict=True):
        assert prior_unit["claims"] == original_unit["claims"]
        assert prior_unit["comparisons"] == original_unit["comparisons"]
    quote_gaps = {}
    for unit in public["units"]:
        quoted = {q["claim_id"] for c in unit.get("comparisons", []) for q in c["answer_quotes"]}
        absent = [cid for cid in unit["claims"] if cid not in quoted]
        if absent:
            quote_gaps[unit["id"]] = absent
    assert quote_gaps == {
        "R3": ["C4", "C5", "C6", "C8", "C9", "C10", "C11", "C12"],
        "R4": ["C8", "C9", "C10", "C11", "C12"],
    }
    (tmp_path / f"coverage-domain-{record_index}.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "run_record_index_0based": record_index,
                "raw_line_sha256_including_terminator": hashlib.sha256(
                    lines[record_index]
                ).hexdigest(),
                "raw_response_sha256": hashlib.sha256(response.encode()).hexdigest(),
                "offline_parser_replay": True,
                "model_accuracy_improved": False,
                "source_fixture": "controlled evidence; exact original candidate content/kind and request",
                "task_data_unchanged_during_repair": True,
                "outbound_calls": 0,
                "missing_quote_candidates": quote_gaps,
                "new_feedback": feedback,
                "original_repair_feedback": original_prompt.split("PREVIOUS_RESPONSE_JSON", 1)[0]
                if record_index == 3
                else None,
                "failure_code": receipt.failure_code,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
