"""Request-contract wiring; saved responses remain failures, not quality claims."""

import json
from pathlib import Path

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
    _CoveragePayload,
    _VerificationProviderFailure,
    _VerificationBudgetExceeded,
    _response_schema,
    _response_instructions,
)
from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    validate_alignment,
)
from app.tests.test_attachment_semantic_entailment_verifier import _claim
from app.domain.tokens.estimator import estimate_tokens


def task(prompt):
    return json.loads(
        prompt.split("VERIFICATION_DATA_START\n", 1)[1].split("\nVERIFICATION_DATA_END", 1)[0]
    )


def schema(prompt):
    assert prompt.count("RESPONSE_SCHEMA_JSON\n") == 2  # start and END marker
    return json.loads(
        prompt.split("\nRESPONSE_SCHEMA_JSON\n", 1)[1].split("\nEND_RESPONSE_SCHEMA_JSON", 1)[0]
    )


@pytest.mark.parametrize("batch", [False, True])
def test_first_and_repair_requests_have_same_parser_schema_and_preserve_scope(batch):
    source, claim = _claim(text="The pump is ready.", evidence_text="The pump is ready.")
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            contract = schema(request.prompt)
            assert contract == _response_schema(AlignmentPayload)
            assert "outcome" not in contract["properties"]
            assert "part_role" not in contract["$defs"]["_PartDecision"]["properties"]
            assert (
                "part_role"
                in _response_schema(AlignmentPayload, audience=True)["$defs"]["_PartDecision"][
                    "properties"
                ]
            )
            assert contract["$defs"]["_UnitDecision"]["properties"]["relations"]["type"] == "array"
            assert (
                "source_support"
                in contract["$defs"]["_PartDecision"]["properties"]["reason"]["enum"]
            )
            assert "presentation_allowed is not an exemption" in request.prompt
            data = task(request.prompt)
            value = json.loads(minimum_response(data["review_units"], "fact"))
            if len(calls) == 1:
                # Valid DTO, invalid positive proof: exercise alignment feedback,
                # which previously never supplied the DTO schema on repair.
                value["units"][0]["parts"] = []
            return json.dumps(value)

    cls = (
        BatchAttachmentSemanticEntailmentVerifier if batch else AttachmentSemanticEntailmentVerifier
    )
    verifier = cls(Completion(), repair_protocol=True, max_output_tokens=8192)
    if batch:
        other = claim.model_copy(update={"claim_id": "other"})
        decisions = verifier.verify_many((claim, other), source.evidence)
    else:
        decisions = (verifier.verify(claim, source.evidence),)
    assert all(d.outcome == "supported" for d in decisions)
    assert len(calls) == 2
    assert task(calls[0].prompt) == task(calls[1].prompt)
    assert "parts must cover" in calls[1].prompt


def test_coverage_schema_keeps_explanatory_reason_instead_of_alignment_enum():
    source, claim = _claim()
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            contract = schema(request.prompt)
            assert contract == _response_schema(_CoveragePayload)
            assert (
                contract["$defs"]["_CoverageComparison"]["properties"]["reason"]["type"] == "string"
            )
            assert "enum" not in contract["$defs"]["_CoverageComparison"]["properties"]["reason"]
            assert "never explanatory prose" not in request.prompt
            return json.dumps(
                {
                    "units": [
                        {
                            "id": "R1",
                            "completion": "unanswered",
                            "information_state": "not_assessed",
                            "explanation": "Candidate omits the requested result.",
                        }
                    ]
                }
            )

    verifier = AttachmentSemanticEntailmentVerifier(Completion(), max_output_tokens=8192)
    result = verifier._complete(
        verifier._clock(),
        request_id=source.evidence.request_ref.request_id,
        prompt="Return JSON request coverage.",
        max_duration_ms=60000,
        minimum_output='{"units":[]}',
        response_model=_CoveragePayload,
    )
    assert result.units[0].completion == "unanswered"
    assert len(calls) == 1


def test_schema_counts_toward_input_capacity_before_completion():
    class NoCompletion:
        def complete(self, request):
            pytest.fail("Over-capacity request must not dispatch.")

    prompt = "Return JSON. " * 100
    verifier = AttachmentSemanticEntailmentVerifier(
        NoCompletion(), max_input_tokens=estimate_tokens(prompt), max_output_tokens=8192
    )
    with pytest.raises(_VerificationBudgetExceeded) as exc:
        verifier._complete(
            verifier._clock(),
            request_id="local-schema-capacity",
            prompt=prompt,
            max_duration_ms=60000,
            minimum_output='{"units":[]}',
        )
    assert exc.value.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED"


def test_large_same_source_review_is_split_without_losing_candidate_positions():
    source, first = _claim(text="甲。乙。丙。丁。", evidence_text="甲。乙。丙。丁。")
    jobs = []

    class MeasuredVerifier(BatchAttachmentSemanticEntailmentVerifier):
        def _verify_job(self, entries, evidence, remaining_ms):
            jobs.append(len(entries))
            return tuple(self._unsupported("TEST_NO_PROVIDER") for _ in entries)

    verifier = MeasuredVerifier(None, max_input_tokens=131072, max_output_tokens=131072)
    claims = [first.model_copy(update={"claim_id": f"claim-{i}"}) for i in range(14)]
    decisions = verifier.verify_many(claims, source.evidence)
    assert len(decisions) == len(claims) and sorted(jobs) == [6, 8]


def test_batch_packing_counts_same_schema_before_selecting_job_boundaries():
    source, first = _claim(text="Alpha " * 1600, evidence_text="Alpha and Beta are recorded.")
    second = first.model_copy(update={"claim_id": "other", "text": "Beta " * 1600})
    calls = []

    class PackingVerifier(BatchAttachmentSemanticEntailmentVerifier):
        def verify(self, claim, evidence, **kwargs):
            calls.append(claim.claim_id)
            return self._unsupported("TEST_NO_PROVIDER")

        def _verify_job(self, entries, evidence, remaining_ms):
            pytest.fail("Combined prompt fits only when its schema is incorrectly omitted.")

    verifier = PackingVerifier(None, max_input_tokens=131072, max_output_tokens=131072)
    selected = verifier._selected_evidence(first, source.evidence)
    entries = [(0, first, selected), (1, second, selected)]
    combined = verifier._batch_context(entries, source.evidence)[0]
    contract = _response_instructions(AlignmentPayload)
    capacity = estimate_tokens(combined)
    assert estimate_tokens(combined + contract) > capacity
    assert all(
        estimate_tokens(verifier._batch_context([entry], source.evidence)[0] + contract) < capacity
        for entry in entries
    )
    verifier._max_input_tokens = capacity
    result = verifier._verify_groups({"same-source": entries}, source.evidence, None, [None, None])
    assert sorted(calls) == sorted([first.claim_id, second.claim_id])
    assert all(d.reason_code == "TEST_NO_PROVIDER" for d in result)


@pytest.mark.parametrize(
    "wire_line,expected",
    [
        (1261, "title"),
        (1267, "relations"),
        (1272, "reason"),
    ],
)
def test_saved53_protocol_failures_stay_rejected_with_complete_first_request(wire_line, expected):
    root = Path(__file__).resolve().parents[4]
    path = (
        root
        / "docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-seams53-fields-roles-1-independent-wire.jsonl"
    )
    if not path.exists():
        pytest.skip("Retained real run evidence is absent; generic request tests still run.")
    row = next(
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["wire_line"] == wire_line
    )
    original = row["request"]["messages"][-1]["content"]
    data = task(original)
    raw = row["response"]["choices"][0]["message"]["content"]
    assert "RESPONSE_SCHEMA_JSON" not in original
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            assert task(request.prompt) == data
            assert schema(request.prompt) == _response_schema(AlignmentPayload)
            return raw  # Exact old output; never corrected into an invented positive.

    verifier = AttachmentSemanticEntailmentVerifier(
        Completion(), max_input_tokens=131072, max_output_tokens=32768
    )
    try:
        parsed = verifier._complete(
            verifier._clock(),
            request_id=row["request_id"],
            prompt=original,
            max_duration_ms=60000,
            minimum_output='{"units":[]}',
        )
        bank = {
            q["id"]: (e["evidence_id"], q["text"]) for e in data["evidence"] for q in e["quotes"]
        }
        with pytest.raises(AlignmentProtocolError, match=expected):
            validate_alignment(parsed, data["review_units"], bank, data["claim"]["statement_kind"])
    except _VerificationProviderFailure as exc:
        assert expected in exc.repair_detail
        assert exc.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
        assert exc.previous_response == json.loads(raw)
    assert len(calls) == 1
