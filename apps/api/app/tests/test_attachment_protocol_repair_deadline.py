"""A published per-call timeout is not an implicit two-call task deadline."""

import json

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.attachment_verification_alignment import minimum_response
from app.domain.network_policy.errors import EgressPolicyDenied
from app.tests.test_attachment_coverage_domain_feedback import context, task
from app.tests.test_attachment_request_coverage_runtime import covered_comparisons
from app.tests.test_attachment_semantic_entailment_verifier import _claim


@pytest.mark.parametrize("path", ["single", "batch", "coverage"])
@pytest.mark.parametrize("budget,expected_second", [(None, 60_000), (70_000, 27_000)])
def test_protocol_repair_gets_per_call_timeout_clipped_only_by_task_deadline(
    path, budget, expected_second
):
    clock = [0]
    calls = []

    class Completion:
        def verification_limits(self):
            return 32_000, 8192, 60_000

        def verification_uses_shared_reasoning(self):
            return False

        def complete(self, request):
            calls.append(request)
            payload = task(request)
            # Captured R53 timing: first malformed response consumed ~43 seconds.
            clock[0] += (43_000 if len(calls) == 1 else 20_000) * 1_000_000
            if len(calls) == 1:
                return '{"units": "not-an-array"}'
            if path == "coverage":
                candidate = payload["candidates"][0]
                return json.dumps(
                    {
                        "units": [
                            {
                                "id": unit["id"],
                                "completion": "answered",
                                "information_state": "determinate",
                                "claims": [candidate["id"]],
                                "comparisons": covered_comparisons(
                                    candidate["id"], candidate["content"]["body"]
                                ),
                            }
                            for unit in payload["request_units"]
                        ]
                    }
                )
            return minimum_response(payload["review_units"], "fact")

    verifier = BatchAttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=None,
        max_output_tokens=None,
        max_duration_ms=None,
        repair_protocol=True,
        monotonic_clock_ns=lambda: clock[0],
    )
    if path == "coverage":
        source, candidates = context("Describe the recorded arrangement.")
        result = verifier.review_request_coverage(source, candidates, timeout_ms=budget)
        assert result.failure_code is None and result.items
    else:
        source, claim = _claim(
            text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred."
        )
        if path == "batch":
            beta = claim.model_copy(update={"claim_id": "beta", "text": "Beta is deferred."})
            results = verifier.verify_many((claim, beta), source.evidence, timeout_ms=budget)
        else:
            results = (verifier.verify(claim, source.evidence, timeout_ms=budget),)
        assert all(result.outcome == "supported" for result in results)
    assert [r.operation for r in calls] == ["verification_reduce", "verification_repair"]
    assert [r.timeout_ms for r in calls] == [60_000, expected_second]
    assert task(calls[0]) == task(calls[1])
    assert calls[1].prompt.startswith(calls[0].prompt + "\n\nPrior verification response")
    assert all(0 < r.max_output_tokens < 8192 for r in calls)


@pytest.mark.parametrize("published", [False, True])
def test_explicit_task_deadline_is_not_reset_by_protocol_repair(published):
    clock = [0]
    calls = []

    class Completion:
        def verification_limits(self):
            return 32_000, 8192, 60_000

        def complete(self, request):
            calls.append(request)
            clock[0] += (43_000 if len(calls) == 1 else 20_000) * 1_000_000
            return (
                '{"units": "not-an-array"}'
                if len(calls) == 1
                else minimum_response(task(request)["review_units"], "fact")
            )

    source, claim = _claim(text="Alpha is approved.", evidence_text="Alpha is approved.")
    verifier = AttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=32_000,
        max_output_tokens=8192,
        max_duration_ms=None if published else 60_000,
        repair_protocol=True,
        monotonic_clock_ns=lambda: clock[0],
    )
    result = verifier.verify(claim, source.evidence, timeout_ms=60_000 if published else None)
    assert result.outcome == "unsupported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED"
    assert [r.timeout_ms for r in calls] == [60_000, 17_000]


@pytest.mark.parametrize("failure", ["negative", "cancelled", "timeout"])
def test_no_extra_retry_for_content_cancellation_or_provider_failure(failure):
    calls = []

    class Completion:
        def verification_limits(self):
            return 32_000, 8192, 60_000

        def complete(self, request):
            calls.append(request)
            if failure == "cancelled":
                raise EgressPolicyDenied("network_permission_denied")
            if failure == "timeout":
                raise TimeoutError("provider deadline")
            return json.dumps(
                {
                    "units": [
                        {
                            "id": unit["id"],
                            "verdict": "unsupported",
                            "reason": "insufficient",
                            "evidence": [],
                            "gap": "The source does not establish this.",
                        }
                        for unit in task(request)["review_units"]
                    ]
                }
            )

    source, claim = _claim()
    verifier = AttachmentSemanticEntailmentVerifier(
        Completion(),
        max_input_tokens=None,
        max_output_tokens=None,
        max_duration_ms=None,
        repair_protocol=True,
    )
    if failure == "cancelled":
        with pytest.raises(EgressPolicyDenied):
            verifier.verify(claim, source.evidence)
    else:
        result = verifier.verify(claim, source.evidence)
        assert result.reason_code == (
            "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
            if failure == "negative"
            else "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT"
        )
    assert len(calls) == 1
