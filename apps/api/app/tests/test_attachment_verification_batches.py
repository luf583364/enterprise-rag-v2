"""Batch source sharing must not merge scope or individual decisions."""
import json

import pytest

from app.application.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.tests.test_attachment_semantic_entailment_verifier import _claim
from app.tests.test_verification_alignment_v3 import data


@pytest.mark.parametrize('batch', [False, True])
@pytest.mark.parametrize('response', ['recovered', 'still_invalid', 'semantic_rejection'])
def test_alignment_repair_sends_only_the_fixed_protocol_error(batch, response):
    source, alpha = _claim(text='Alpha is approved.', evidence_text='Alpha is approved. Beta is deferred.')
    beta = alpha.model_copy(update={'claim_id': 'beta-claim', 'text': 'Beta is deferred.'})
    requests = []
    model_text = 'Untrusted text supplied by the completion.'

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            quote = payload['evidence'][0]['quotes'][0]['id']
            units = [{'id': unit['id'], 'verdict': 'supported', 'reason': 'source_support',
                      'evidence': [quote]} for unit in payload['review_units']]
            assert len(units) == (2 if batch else 1)
            if response == 'semantic_rejection':
                units[0].update(verdict='unsupported', reason='insufficient', evidence=[], gap=model_text)
            elif len(requests) == 1 or response == 'still_invalid':
                units[0].update(evidence=[], gap=model_text)
            return json.dumps({'units': units})

    if batch:
        verifier = BatchAttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
        result = verifier.verify_many((alpha, beta), source.evidence)[0]
    else:
        verifier = AttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True)
        result = verifier.verify(alpha, source.evidence)

    if response == 'semantic_rejection':
        assert len(requests) == 1
        assert result.reason_code == 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'
        assert result.unsupported_summary == model_text
    else:
        assert [request.operation for request in requests] == ['verification_reduce', 'verification_repair']
        assert 'every positive unit requires a selected quote' in requests[1].prompt
        assert model_text not in requests[1].prompt
        assert data(requests[0]) == data(requests[1])
        if response == 'still_invalid':
            assert result.reason_code == 'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'
            assert not result.evidence_ids
        else:
            assert result.outcome == 'supported'


def test_shared_source_is_sent_once_with_independent_claim_results():
    source, alpha = _claim(text="Alpha is approved.", evidence_text="Alpha is approved. Beta is deferred.")
    beta = alpha.model_copy(update={"claim_id": "beta-claim", "text": "Beta is approved."})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            payload = data(request)
            assert len(payload["evidence"]) == 1
            assert len(payload["review_units"]) == 2
            quote = payload["evidence"][0]["quotes"][0]["id"]
            return json.dumps({"units": [
                {
                    "id": unit["id"], "evidence": [quote],
                    **({"verdict": "supported", "reason": "source_support"}
                       if unit["text"] == alpha.text else
                       {"verdict": "unsupported", "reason": "contradiction",
                        "gap": "Beta is deferred."}),
                } for unit in payload["review_units"]
            ]})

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
            return json.dumps({"units": [{
                "id": unit["id"], "evidence": [payload["evidence"][0]["quotes"][0]["id"]],
                "verdict": "supported", "reason": "source_support",
            } for unit in payload["review_units"]]})

    result = BatchAttachmentSemanticEntailmentVerifier(Completion()).verify_many(
        (bad, alpha), source.evidence,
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
            return json.dumps({"units": [{
                "id": unit["id"], "evidence": [payload["evidence"][0]["quotes"][0]["id"]],
                "verdict": "supported", "reason": "source_support",
            } for unit in payload["review_units"]]})

    verifier = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), max_input_tokens=None, max_output_tokens=None, max_duration_ms=None,
    )
    decisions = verifier.verify_many((alpha, beta), source.evidence)
    assert all(decision.outcome == "supported" for decision in decisions)
    assert len(requests) == 1
    assert requests[0].max_output_tokens == 8192
    assert 60_000 < requests[0].timeout_ms <= 75_000
