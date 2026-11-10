"""Retired v1/v2 private responses must not bypass v3 localized verification.

Actual saved replies are protocol replays only, not evidence of repaired semantics.
Full current-protocol coverage lives in test_verification_alignment_v3.py.
"""

import json
from pathlib import Path

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_semantic_entailment_verifier import _claim
from app.tests._retained_artifacts import retained_artifact


EVIDENCE = (
    Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
)


class SavedReply:
    def __init__(self, raw):
        self.raw, self.requests = raw, []

    def complete(self, request):
        self.requests.append(request)
        return self.raw


def assert_rejected(raw, *, text="A fact.", source_text="A fact."):
    source, claim = _claim(text=text, evidence_text=source_text)
    completion = SavedReply(raw)
    result = AttachmentSemanticEntailmentVerifier(completion).verify(claim, source.evidence)
    assert result.reason_code == "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID"
    assert result.outcome == "unsupported" and result.evidence_ids == ()
    assert len(completion.requests) == 1  # No retry or semantic correction performed here.


@pytest.mark.parametrize("check_index", [0, 1])
def test_actual_integrated40_bare_positive_reply_is_protocol_rejected(check_index):
    proof = json.loads(
        retained_artifact(
            (EVIDENCE / "dsh-comparison-integrated40-1-independent-review.json")
        ).read_text(encoding="utf-8")
    )
    check = proof["semantic_checks"][check_index]
    document = AttachmentDocumentContentV2.model_validate(check["candidate_content"])
    # Saved excerpt fixture is not claimed to reconstruct the entire original Evidence bundle.
    assert_rejected(
        check["raw_verifier_response"],
        text=document.claim_text,
        source_text=check["source_excerpt"],
    )


@pytest.mark.parametrize("wire_index", [3, 22])
def test_actual_integrated41_four_p_receipts_are_protocol_rejected(wire_index):
    wire = json.loads(
        retained_artifact((EVIDENCE / "dsh-comparison-integrated41-1-model-wire.json")).read_text(
            encoding="utf-8"
        )
    )
    call = wire[wire_index]
    raw = call["response"]["choices"][0]["message"]["content"]
    assert json.loads(raw)["checks"] == ["PPPP", "PPPP"]
    prompt = "\n".join(str(m.get("content", "")) for m in call["request"]["messages"])
    data = json.loads(
        prompt.split("VERIFICATION_DATA_START\n")[1].split("\nVERIFICATION_DATA_END")[0]
    )
    document = AttachmentDocumentContentV2.model_validate(data["claim"]["content"])
    assert_rejected(
        raw,
        text=document.claim_text,
        source_text="\n".join(item["text"] for item in data["evidence"]),
    )
    # The same words were misjudged previously; rejecting an obsolete shape does not fix that judgment.


@pytest.mark.parametrize(
    "payload",
    [
        {"outcome": "supported", "evidence_scope": "supplied_group"},
        {"outcome": "supported", "evidence_ids": ["E1"]},
        {"outcome": "supported", "evidence_ids": ["E1"], "checks": ["PPPP"]},
        {"outcome": "supported", "evidence_scope": "supplied_group", "checks": ["PPPP"]},
        {"outcome": "supported", "evidence_scope": "supplied_group", "checks": ["PPPP", "PPPP"]},
        {
            "outcome": "unsupported",
            "evidence_scope": "supplied_group",
            "unsupported_summary": "Missing support.",
        },
        {"outcome": "unsupported", "evidence_ids": [], "unsupported_summary": "Missing support."},
        {"outcome": "unsupported", "unsupported_summary": "Missing support."},
    ],
)
def test_legacy_group_ids_or_negative_summary_without_units_cannot_bypass_v3(payload):
    assert_rejected(json.dumps(payload))
