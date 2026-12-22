"""Batch source sharing must not merge scope or individual decisions."""

import json

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
    attachment_revision_verification,
)
from app.domain.network_policy.errors import EgressPolicyDenied
from app.tests.test_attachment_semantic_entailment_verifier import _claim
from app.tests.test_verification_alignment_v3 import data
from app.application.analysis.attachment_verification_alignment import minimum_response


def supported_units(payload):
    return json.loads(minimum_response(payload["review_units"], "fact"))["units"]


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("position", ["unit", "part", "relation"])
@pytest.mark.parametrize("alias", ["E1", "E999"])
def test_only_selected_source_aliases_enter_bounded_quote_protocol_repair(batch, position, alias):
    source, alpha = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
    )
    beta = alpha.model_copy(update={"claim_id": "beta", "text": "Beta is deferred."})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            units = supported_units(data(request))
            if len(requests) == 1:
                target = {
                    "unit": units[0],
                    "part": units[0]["parts"][0],
                    "relation": units[0]["relations"][0],
                }
                target[position]["evidence"] = [alias]
            else:
                assert "selected E passage IDs instead of Q quote IDs" in request.prompt
                assert request.operation == "verification_repair"
            return json.dumps({"units": units})

    verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
    results = verifier.verify_many((alpha, beta) if batch else (alpha,), source.evidence)
    if alias == "E1":
        assert len(requests) == 2
        assert all(result.outcome == "supported" for result in results)
    else:
        assert len(requests) == 1
        assert results[0].reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
        if batch:
            assert results[1].outcome == "supported"


def test_scope_rejection_is_not_reapproved_when_neighbor_needs_protocol_repair():
    source, alpha = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
    )
    beta = alpha.model_copy(update={"claim_id": "beta", "text": "Beta is deferred."})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            units = supported_units(data(request))
            if len(requests) == 1:
                units[0]["evidence"] = ["Q999"]
                units[1]["evidence"] = ["E1"]
            return json.dumps({"units": units})

    results = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True
    ).verify_many((alpha, beta), source.evidence)
    assert len(requests) == 2
    assert results[0].reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
    assert results[1].outcome == "supported"


def test_completed_batch_is_observable_before_another_batch_finishes():
    from threading import Event

    source, alpha = _claim(text="Alpha is approved.", evidence_text="Alpha is approved.")
    item = source.evidence.items[0]
    beta_item = item.model_copy(
        update={
            "evidence_id": "beta-evidence",
            "candidate": item.candidate.model_copy(
                update={
                    "content": item.candidate.content.model_copy(
                        update={
                            "chunk_id": "beta-chunk",
                            "text": "Beta is deferred.",
                            "manifest_hash": "b" * 64,
                        }
                    )
                }
            ),
        }
    )
    bundle = source.evidence.model_copy(update={"items": (item, beta_item)})
    beta = alpha.model_copy(
        update={"claim_id": "beta", "text": "Beta is deferred.", "evidence_ids": ("beta-evidence",)}
    )
    release = Event()

    class Completion:
        def complete(self, request):
            payload = data(request)
            if payload["review_units"][0]["text"] == alpha.text:
                assert release.wait(4), "fast batch must be returned before the slow batch finishes"
            return json.dumps({"units": supported_units(payload)})

    verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), max_concurrency=2)
    received = []
    try:
        for index, decision in verifier.verify_many_iter((alpha, beta), bundle):
            assert decision.outcome == "supported"
            received.append(index)
            release.set()
    finally:
        release.set()
    assert received == [1, 0]
    assert [d.evidence_ids for d in verifier.verify_many((alpha, beta), bundle)] == [
        alpha.evidence_ids,
        beta.evidence_ids,
    ]


@pytest.mark.parametrize("wrong_reference", [None, "unit", "part", "relation"])
def test_same_file_distinct_selections_use_separate_calls(wrong_reference, caplog):
    source, alpha = _claim(text="Alpha is approved.", evidence_text="Alpha is approved.")
    item = source.evidence.items[0]
    beta_content = item.candidate.content.model_copy(
        update={"chunk_id": "beta-chunk", "text": "Beta is deferred."}
    )
    beta_item = item.model_copy(
        update={
            "evidence_id": "beta-evidence",
            "candidate": item.candidate.model_copy(update={"content": beta_content}),
        }
    )
    bundle = source.evidence.model_copy(update={"items": (item, beta_item)})
    beta = alpha.model_copy(
        update={
            "claim_id": "beta",
            "text": "Beta is deferred.",
            "evidence_ids": (*alpha.evidence_ids, beta_item.evidence_id),
        }
    )
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            assert "candidates" not in payload
            first = payload["claim"]["text"] == alpha.text
            assert len(payload["evidence"]) == (1 if first else 2)
            assert payload["coverage"][0]["selected_chunks"] == (1 if first else 2)
            assert payload["coverage"][0]["unselected_available_chunks"] == (1 if first else 0)
            quotes = {
                item["text"]: item["id"] for row in payload["evidence"] for item in row["quotes"]
            }
            units = supported_units(payload)
            assert len(units) == 1
            for decision in (units[0], *units[0]["parts"], *units[0]["relations"]):
                decision["evidence"] = [quotes[alpha.text if first else beta.text]]
            if wrong_reference and first:
                target = {
                    "unit": units[0],
                    "part": units[0]["parts"][0],
                    "relation": units[0]["relations"][0],
                }
                target[wrong_reference]["evidence"] = ["Q2"]
            return json.dumps({"units": units})

    verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
    results = verifier.verify_many((alpha, beta), bundle)
    assert len(requests) == 2
    if wrong_reference:
        assert results[0].reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH"
        assert "invalid=['Q2'] allowed=['Q1']" in caplog.text
        assert beta.text not in caplog.text
        assert not results[0].evidence_ids
        assert results[1].outcome == "supported"
        assert set(results[1].evidence_ids) == set(beta.evidence_ids)
    else:
        assert [set(r.evidence_ids) for r in results] == [
            set(alpha.evidence_ids),
            set(beta.evidence_ids),
        ]


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("response", ["recovered", "still_invalid", "semantic_rejection"])
def test_alignment_repair_sends_only_the_fixed_protocol_error(batch, response):
    source, alpha = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
    )
    beta = alpha.model_copy(update={"claim_id": "beta-claim", "text": "Beta is deferred."})
    requests = []
    model_text = "Untrusted text supplied by the completion."

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            units = supported_units(payload)
            assert len(units) == (2 if batch else 1)
            if response == "semantic_rejection":
                units[0].update(
                    verdict="unsupported",
                    reason="insufficient",
                    evidence=[],
                    gap=model_text,
                    parts=[],
                    relations=[],
                )
            elif len(requests) == 1 or response == "still_invalid":
                units[0].update(evidence=[], gap=model_text)
            return json.dumps({"units": units})

    if batch:
        verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
        result = verifier.verify_many((alpha, beta), source.evidence)[0]
    else:
        verifier = AttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
        result = verifier.verify(alpha, source.evidence)

    if response == "semantic_rejection":
        assert len(requests) == 1
        assert result.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        assert result.unsupported_summary == model_text
    else:
        assert [request.operation for request in requests] == [
            "verification_reduce",
            "verification_repair",
        ]
        assert "every positive unit requires a selected quote" in requests[1].prompt
        feedback = (
            requests[1].prompt[len(requests[0].prompt) :].split("PREVIOUS_RESPONSE_JSON", 1)[0]
        )
        assert model_text not in feedback
        assert data(requests[0]) == data(requests[1])
        if response == "still_invalid":
            assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
            assert not result.evidence_ids
        else:
            assert result.outcome == "supported"


def test_shared_source_is_sent_once_with_independent_claim_results():
    source, alpha = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
    )
    beta = alpha.model_copy(update={"claim_id": "beta-claim", "text": "Beta is approved."})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            assert len(payload["evidence"]) == 1
            assert len(payload["review_units"]) == 2
            quote = payload["evidence"][0]["quotes"][0]["id"]
            units = supported_units(payload)
            for decision, unit in zip(units, payload["review_units"], strict=True):
                if unit["text"] != alpha.text:
                    decision.update(
                        evidence=[quote],
                        verdict="unsupported",
                        reason="contradiction",
                        gap="Beta is deferred.",
                        parts=[],
                        relations=[],
                    )
            return json.dumps({"units": units})

    verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
    results = verifier.verify_many((alpha, beta), source.evidence, timeout_ms=2000)
    assert len(requests) == 1
    assert results[0].outcome == "supported"
    assert results[0].evidence_ids == alpha.evidence_ids
    assert results[1].reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
    assert results[1].unsupported_summary == "Beta is deferred."
    assert results[1].evidence_ids == ()


def test_batch_refuses_to_borrow_evidence_from_another_claim():
    source, alpha = _claim()
    bad = alpha.model_copy(update={"claim_id": "bad", "evidence_ids": ("unknown-evidence",)})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            assert all(unit["text"] == alpha.text for unit in payload["review_units"])
            return json.dumps({"units": supported_units(payload)})

    result = BatchAttachmentSemanticEntailmentVerifier(Completion()).verify_many(
        (bad, alpha),
        source.evidence,
    )
    assert len(requests) == 1
    assert result[0].reason_code == "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH"
    assert result[1].outcome == "supported"


def test_no_extra_verifier_ceiling_over_the_published_binding():
    source, alpha = _claim()
    beta = alpha.model_copy(update={"claim_id": "beta", "text": "Alpha is approved by the source."})
    requests = []

    class Completion:
        def verification_limits(self):
            return (24_000, 8192, 75_000)

        def complete(self, request):
            requests.append(request)
            payload = data(request)
            return json.dumps({"units": supported_units(payload)})

    verifier = BatchAttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=None,
        max_output_tokens=None,
        max_duration_ms=None,
    )
    decisions = verifier.verify_many((alpha, beta), source.evidence)
    assert all(decision.outcome == "supported" for decision in decisions)
    assert len(requests) == 1
    assert requests[0].max_output_tokens == 8192
    assert 60_000 < requests[0].timeout_ms <= 75_000


@pytest.mark.parametrize("thinking", [False, True])
def test_batch_budget_grows_with_units_without_trimming_them(thinking):
    source, claim = _claim()
    calls = []

    class Completion:
        def verification_limits(self):
            return 24_000, 12_000, 60_000

        def verification_uses_shared_reasoning(self):
            return thinking

        def complete(self, request):
            calls.append(request)
            return json.dumps({"units": supported_units(data(request))})

    verifier = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), max_input_tokens=None, max_output_tokens=None, max_duration_ms=None
    )
    assert verifier.verify(claim, source.evidence).outcome == "supported"
    claims = tuple(claim.model_copy(update={"claim_id": f"claim-{i}"}) for i in range(15))
    assert all(
        decision.outcome == "supported"
        for decision in verifier.verify_many(claims, source.evidence)
    )
    assert len(calls) == 2 and len(data(calls[1])["review_units"]) == 15
    small, large = (request.max_output_tokens for request in calls)
    if thinking:
        assert small == large == 12_000
    else:
        assert small < large < 12_000


@pytest.mark.parametrize(
    "mode", ["context_too_small", "truncated_then_recovered", "long_diagnostic", "task_budget"]
)
def test_budget_distinguishes_context_rejection_truncation_and_semantic_gap(mode):
    from app.infrastructure.llm.generator import LLMGenerationError

    source, claim = _claim()
    calls = []
    gap = "现有材料不能确认这个结论。" * 60

    class Completion:
        def verification_limits(self):
            return (1500 if mode == "context_too_small" else 24_000), 8192, 60_000

        def verification_uses_shared_reasoning(self):
            return False

        def complete(self, request):
            calls.append(request)
            if mode == "truncated_then_recovered" and len(calls) == 1:
                raise LLMGenerationError("MODEL_OUTPUT_TRUNCATED")
            if mode == "task_budget":
                raise LLMGenerationError("MODEL_REQUEST_BUDGET_EXCEEDED")
            units = supported_units(data(request))
            if mode == "long_diagnostic":
                units[0].update(
                    verdict="unsupported",
                    reason="insufficient",
                    evidence=[],
                    gap=gap,
                    parts=[],
                    relations=[],
                )
            return json.dumps({"units": units}, ensure_ascii=False)

    verifier = AttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=None,
        max_output_tokens=None,
        max_duration_ms=None,
        repair_protocol=True,
    )
    result = verifier.verify(claim, source.evidence)
    if mode == "context_too_small":
        assert (
            not calls and result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED"
        )
    elif mode == "truncated_then_recovered":
        assert result.outcome == "supported"
        assert [request.operation for request in calls] == [
            "verification_reduce",
            "verification_repair",
        ]
        assert calls[0].max_output_tokens < calls[1].max_output_tokens < 8192
        assert data(calls[0]) == data(calls[1])
    elif mode == "long_diagnostic":
        assert len(calls) == 1 and result.unsupported_summary == gap
    else:
        assert (
            len(calls) == 1
            and result.reason_code == "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED"
        )


@pytest.mark.parametrize(
    "change",
    [
        "ids_only",
        "source_version",
        "authorization",
        "denied",
        "different_task",
        "another_revision",
        "unrelated_source",
        "same_source_coverage",
    ],
)
def test_revision_reuses_only_current_supported_receipts(change):
    source, alpha = _claim(
        text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
    )
    beta = alpha.model_copy(update={"claim_id": "beta", "text": "Beta is deferred."})
    calls = []
    denied = False

    class Completion:
        def verification_limits(self):
            if denied:
                raise EgressPolicyDenied("egress_source_denied")
            return 24_000, 8_192, 60_000

        def complete(self, request):
            calls.append(request)
            return json.dumps({"units": supported_units(data(request))})

    verifier = BatchAttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=None,
        max_output_tokens=None,
        max_duration_ms=None,
    )
    receipts = set()
    with attachment_revision_verification(receipts, revised=False):
        assert all(
            r.outcome == "supported" for r in verifier.verify_many((alpha, beta), source.evidence)
        )

    evidence = source.evidence
    item = evidence.items[0]
    candidate = item.candidate
    if change == "source_version":
        content = candidate.content.model_copy(update={"manifest_hash": "a" * 64})
        assert content.manifest_hash != candidate.content.manifest_hash
        candidate = candidate.model_copy(update={"content": content})
    item = item.model_copy(update={"evidence_id": "new-evidence", "candidate": candidate})
    evidence = evidence.model_copy(update={"items": (item,)})
    if change in {"unrelated_source", "same_source_coverage"}:
        extra_content = candidate.content.model_copy(
            update={
                "attachment_ref": "other-file"
                if change == "unrelated_source"
                else candidate.content.attachment_ref,
                "chunk_id": "extra-chunk",
                "text": "A newly admitted passage.",
            }
        )
        extra = item.model_copy(
            update={
                "evidence_id": "extra-evidence",
                "candidate": candidate.model_copy(update={"content": extra_content}),
            }
        )
        evidence = evidence.model_copy(update={"items": (item, extra)})
    if change == "authorization":
        evidence = evidence.model_copy(
            update={
                "scope_grant_ref": evidence.scope_grant_ref.model_copy(
                    update={
                        "authorization_revision": evidence.scope_grant_ref.authorization_revision
                        + 1
                    }
                )
            }
        )
    if change == "different_task":
        evidence = evidence.model_copy(
            update={
                "request_ref": evidence.request_ref.model_copy(
                    update={"request_id": "different-request"}
                )
            }
        )
    updated = tuple(
        claim.model_copy(update={"evidence_ids": ("new-evidence",)}) for claim in (alpha, beta)
    )
    denied = change == "denied"
    with attachment_revision_verification(receipts, revised=True):
        if denied:
            with pytest.raises(EgressPolicyDenied):
                verifier.verify_many(updated, evidence)
            assert len(calls) == 1
            return
        results = verifier.verify_many(updated, evidence)
    assert all(result.evidence_ids == ("new-evidence",) for result in results)
    assert len(calls) == (
        1 if change in {"ids_only", "another_revision", "unrelated_source"} else 2
    )
    if change == "another_revision":
        gamma = updated[0].model_copy(update={"claim_id": "gamma", "text": "Alpha was approved."})
        with attachment_revision_verification(receipts, revised=True):
            assert verifier.verify_many((gamma,), evidence)[0].outcome == "supported"
            assert len(calls) == 2
            assert all(
                r.outcome == "supported" for r in verifier.verify_many((*updated, gamma), evidence)
            )
        assert len(calls) == 2
