"""Existing batch repair uses all candidate errors and original public unit IDs."""

import json
import re
from pathlib import Path

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.attachment_verification_alignment import minimum_response
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_semantic_entailment_verifier import _claim


def task(request):
    return json.loads(
        request.prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )


@pytest.mark.parametrize("record_index", [13, 25])
def test_actual_six_candidate_responses_report_all_global_locations_before_same_timeout(
    tmp_path, record_index
):
    root = Path(__file__).resolve().parents[4]
    wire_path = root / "tests/dsh_comparison_runtime/model-wire.jsonl"
    if not wire_path.is_file():
        pytest.skip(
            "Requires the retained seams53 natural-run public wire capture; generic batch tests do not skip."
        )
    rows = [
        json.loads(line)
        for line in wire_path.read_text(encoding="utf-8").splitlines()
        if "0b72f953b8c86ba6e9b40dd85f69e6a91cdd7ec3d2dd5b30fc13db854f6804ca" in line
    ]
    if len(rows) <= record_index + 1:
        pytest.skip(
            "The retained seams53 natural-run batch capture is not present in this checkout."
        )
    row = rows[record_index]
    prompt = row["request"]["messages"][0]["content"]
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    assert (
        len(data["candidates"]) == 6 and rows[record_index + 1]["error"] == "ProviderRequestFailed"
    )
    source, base = _claim()
    layouts, entries, minimal = [], [], []
    for index, candidate in enumerate(data["candidates"]):
        prefix = candidate["id"] + "."
        original_units = [
            unit for unit in data["review_units"] if unit["candidate_id"] == candidate["id"]
        ]
        local_units = [{**unit, "id": unit["id"].removeprefix(prefix)} for unit in original_units]
        mapping = {unit["id"]: unit["id"].removeprefix(prefix) for unit in original_units}
        document = AttachmentDocumentContentV2.model_validate(candidate["claim"]["content"])
        claim = base.model_copy(
            update={
                "claim_id": candidate["id"],
                "text": document.claim_text,
                "statement_kind": candidate["claim"]["statement_kind"],
            }
        )
        layouts.append((claim, local_units, mapping))
        entries.append((index, claim, source.evidence.items))
        minimal.extend(json.loads(minimum_response(original_units, claim.statement_kind))["units"])
    bank = {
        q["id"]: (item["evidence_id"], q["text"])
        for item in data["evidence"]
        for q in item["quotes"]
    }
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            assert task(request) == data
            if len(calls) == 1:
                return row["response"]["choices"][0]["message"]["content"]
            raise TimeoutError("Recorded next transport had no response bytes.")

    class SavedContextVerifier(BatchAttachmentSemanticEntailmentVerifier):
        def _batch_context(self, entries_, evidence):
            # Replay the exact existing job boundary, not source retrieval or semantic quality.
            assert entries_ == entries
            return prompt, json.dumps({"units": minimal}), layouts, [bank] * len(layouts)

    verifier = SavedContextVerifier(
        Completion(),
        repair_protocol=True,
        max_input_tokens=131072,
        max_output_tokens=row["request"]["max_tokens"],
        max_duration_ms=60000,
    )
    results = verifier._verify_job(entries, source.evidence, 60000)
    assert len(calls) == 2
    assert all(result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT" for result in results)
    feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
    for candidate in data["candidates"]:
        assert f"units[{candidate['id']}.U1].parts" in feedback
        assert f"units[{candidate['id']}.U1].relations" in feedback
    assert not re.search(r"units\[U\d+\]|(?<![.\w])U\d+\.parts", feedback)
    assert calls[1].timeout_ms <= calls[0].timeout_ms
    prior = json.loads(
        calls[1]
        .prompt.split("PREVIOUS_RESPONSE_JSON\n", 1)[1]
        .split("\nEND_PREVIOUS_RESPONSE_JSON", 1)[0]
    )
    assert [u["id"] for u in prior["units"]] == [
        u["id"] for u in json.loads(row["response"]["choices"][0]["message"]["content"])["units"]
    ]
    (tmp_path / f"batch-{record_index}-feedback.json").write_text(
        json.dumps(
            {
                "kind": "offline_existing_job_replay",
                "run_record_index_0based": record_index,
                "outbound_calls": 0,
                "candidate_count": 6,
                "replayed_transports": 2,
                "repair_task_data_unchanged": task(calls[0]) == task(calls[1]),
                "original_feedback": rows[record_index + 1]["request"]["messages"][0][
                    "content"
                ].split("PREVIOUS_RESPONSE_JSON", 1)[0],
                "repaired_feedback": feedback,
                "final_reasons": [r.reason_code for r in results],
                "business_passed": False,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("mode", ["valid", "recover", "scope", "bad_ids"])
def test_actual_batch_context_preserves_results_and_global_failure_boundaries(mode):
    source, first = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved; Beta is approved."
    )
    second = first.model_copy(update={"claim_id": "beta", "text": "Beta is approved."})
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = task(request)
            value = json.loads(minimum_response(data["review_units"], "fact"))
            if mode == "bad_ids":
                value["units"][1]["id"] = value["units"][0]["id"]
            elif mode in {"recover", "scope"} and len(calls) == 1:
                value["units"][0]["parts"] = []
                if mode == "scope":
                    value["units"][1]["evidence"] = ["UNKNOWN_Q"]
                else:
                    value["units"][1]["relations"] = []
            return json.dumps(value)

    results = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_output_tokens=8192
    ).verify_many((first, second), source.evidence)
    if mode in {"valid", "recover"}:
        assert all(result.outcome == "supported" for result in results)
        assert len(calls) == (1 if mode == "valid" else 2)
        if mode == "recover":
            feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
            assert "C1.U1].parts" in feedback and "C2.U1].relations" in feedback
            assert task(calls[0]) == task(calls[1])
    elif mode == "scope":
        repaired, rejected = results
        assert repaired.outcome == "supported" and repaired.evidence_ids == first.evidence_ids
        assert rejected.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
        assert not rejected.evidence_ids
        assert len(calls) == 2
        feedback = calls[1].prompt[len(calls[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
        assert "C1.U1].parts" in feedback and "C2.U1" not in feedback
        assert task(calls[0]) == task(calls[1])
    else:
        assert all(
            result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
            and not result.evidence_ids
            for result in results
        )
        assert len(calls) == 2
