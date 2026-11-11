"""Typed proposed recipients keep factual checks; no recipient-name whitelist."""

import copy
import json
from pathlib import Path

import pytest

from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
    BatchAttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.attachment_verification_alignment import (
    AlignmentPayload,
    AlignmentProtocolError,
    minimum_response,
    review_units,
    validate_alignment,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_semantic_entailment_verifier import _claim
from app.tests._retained_artifacts import retained_artifact


def fixture(audience="Document editors"):
    document = AttachmentDocumentContentV2(
        slot="recommendation",
        audience=audience,
        body="Consider recording the next inspection results.",
    )
    units = review_units(document, document.claim_text, "recommendation")
    raw = json.loads(minimum_response(units, "recommendation"))
    target = next(u for u in units if u["position"] == "audience")
    decision = next(u for u in raw["units"] if u["id"] == target["id"])
    return (
        document,
        units,
        raw,
        target,
        decision,
        {"Q1": ("E1", "The notice describes equipment inspections.")},
    )


@pytest.mark.parametrize(
    "audience",
    [
        "文档读者",
        "活动组织者",
        "内容整理者",
        "Night-shift maintainers",
        "患者照护者",
        "负责现场维护，且已获得资格的人员",
    ],
)
def test_recipient_role_uses_typed_position_not_a_word_list(audience):
    document, units, raw, target, decision, bank = fixture(audience)
    assert target["review_role"] == "proposed_recipient_with_embedded_facts"
    assert target["text"] == audience and target["start"] == 0 and target["end"] == len(audience)
    assert not target["presentation_allowed"] and not target.get("neutral_label")
    assert target["proposed_action_unit_ids"] == [
        u["id"] for u in units if u["path"] == "claim.content.body"
    ]
    assert decision["parts"][0]["part_role"] == "proposed_recipient"
    assert (
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")
        is None
    )
    decision["parts"][0]["evidence"] = []
    with pytest.raises(AlignmentProtocolError, match="every positive unit requires"):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")


@pytest.mark.parametrize("wire_line", [1268, 1271, 1292])
def test_saved_audience_negative_enters_protocol_repair_without_relabeling_it_supported(wire_line):
    evidence = (
        Path(__file__).resolve().parents[4] / "docs/reports/agent-comprehensive-20261102/evidence"
    )
    cases = json.loads(
        retained_artifact((evidence / "seams54-audience-original-failures.json")).read_text(
            encoding="utf8"
        )
    )["cases"]
    case = next(c for c in cases if c["wire_line"] == wire_line)
    data, raw = case["input"], copy.deepcopy(case["raw_response"])
    document = AttachmentDocumentContentV2.model_validate(data["claim"]["content"])
    units = review_units(document, document.claim_text, "recommendation")
    target = next(u for u in units if u["position"] == "audience")
    old = next(u for u in raw["units"] if u["id"] == target["id"])
    assert old["verdict"] == "unsupported" and old["reason"] == "insufficient"
    bank = {q["id"]: (e["evidence_id"], q["text"]) for e in data["evidence"] for q in e["quotes"]}
    with pytest.raises(AlignmentProtocolError) as error:
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")
    assert target["path"] in str(error.value) and "part_role" in str(error.value)
    assert "absence of a proposed role from the source is not a factual gap" in str(error.value)
    assert raw == case["raw_response"]  # The actual old judgement is never upgraded.
    # Controlled protocol correction, not a new model result. Two old responses
    # already contain valid body proofs, so preserve those exact proofs.
    corrected = copy.deepcopy(raw)
    if wire_line != 1292:
        good = json.loads(minimum_response(units, "recommendation"))
        corrected["units"][-1] = next(u for u in good["units"] if u["id"] == target["id"])
        assert corrected["units"][:-1] == raw["units"][:-1]
        assert (
            validate_alignment(
                AlignmentPayload.model_validate(corrected), units, bank, "recommendation"
            )
            is None
        )


@pytest.mark.parametrize("incorrect_reason", ["proposal", "presentation", "justified_inference"])
def test_mixed_recipient_fact_reduces_negative_and_cannot_use_proposal_to_skip_it(incorrect_reason):
    _, units, raw, target, decision, bank = fixture("Previously certified inspectors")
    decision["parts"] = [
        {
            "fragment": "Previously certified ",
            "part_role": "asserted_fact",
            "verdict": "unsupported",
            "reason": "insufficient",
            "evidence": [],
            "fact_fragment": "Previously certified ",
            "gap": "No certification record supports this existing qualification.",
        },
        {
            "fragment": "inspectors",
            "part_role": "proposed_recipient",
            "verdict": "supported",
            "reason": "proposal",
            "evidence": ["Q1"],
        },
    ]
    payload = AlignmentPayload.model_validate(raw)
    assert payload.outcome == "unsupported" and decision["verdict"] == "supported"
    assert "No certification record" in validate_alignment(payload, units, bank, "recommendation")
    decision["parts"][0].update(verdict="supported", reason=incorrect_reason, evidence=["Q1"])
    decision["parts"][0].pop("gap")
    with pytest.raises(AlignmentProtocolError, match="asserted_fact part cannot bypass"):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")


@pytest.mark.parametrize(
    "verdict,reason", [("unsupported", "irrelevant_proposal"), ("uncertain", "uncertain")]
)
def test_recipient_fit_rejection_or_uncertainty_is_not_forced_into_a_fake_fact(verdict, reason):
    _, units, raw, target, decision, bank = fixture()
    fit = next(r for r in decision["relations"] if r["relation"] == "action_object")
    fit.update(
        verdict=verdict,
        reason=reason,
        evidence=[],
        gap="The available action context does not establish suitability.",
    )
    assert AlignmentPayload.model_validate(raw).outcome == "unsupported"
    assert "does not establish suitability" in validate_alignment(
        AlignmentPayload.model_validate(raw), units, bank, "recommendation"
    )


def test_recipient_metadata_cannot_reclassify_a_factual_claim_or_skip_fit_relation():
    document, units, raw, target, decision, bank = fixture()
    fact_units = review_units(document, document.claim_text, "fact")
    assert all(u["review_role"] == "source_fact" for u in fact_units)
    with pytest.raises(
        AlignmentProtocolError, match="only valid for a typed recommendation audience"
    ):
        validate_alignment(AlignmentPayload.model_validate(raw), fact_units, bank, "fact")
    fit = next(r for r in decision["relations"] if r["relation"] == "action_object")
    fit.update(verdict="not_applicable", reason="not_applicable", evidence=[], gap="Only a label.")
    with pytest.raises(AlignmentProtocolError, match="assess recipient fit"):
        validate_alignment(AlignmentPayload.model_validate(raw), units, bank, "recommendation")


def test_actual_verifier_repairs_inapplicable_audience_fact_rejection_once():
    document, _, _, _, _, _ = fixture()
    source, claim = _claim(
        text=document.claim_text, evidence_text="The notice describes equipment inspections."
    )
    claim = claim.model_copy(update={"statement_kind": "recommendation"})
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            raw = json.loads(minimum_response(data["review_units"], "recommendation"))
            if len(calls) == 1:
                target = next(u for u in data["review_units"] if u["position"] == "audience")
                raw["units"][-1] = {
                    "id": target["id"],
                    "verdict": "unsupported",
                    "reason": "insufficient",
                    "evidence": [],
                    "fact_fragment": target["text"],
                    "gap": "This role is not named in the source.",
                }
            else:
                assert "recipient parts require part_role" in request.prompt
                assert "not whether the source names the proposed recipient" in request.prompt
            return json.dumps(raw)

    receipt = AttachmentSemanticEntailmentVerifier(
        Completion(), repair_protocol=True, max_output_tokens=8192
    ).verify(claim, source.evidence)
    assert receipt.outcome == "supported" and len(calls) == 2
    assert [c.operation for c in calls] == ["verification_reduce", "verification_repair"]


def test_batch_recipient_links_only_its_own_action_and_preserves_local_negative():
    document, _, _, _, _, _ = fixture()
    source, claim = _claim(
        text=document.claim_text, evidence_text="The notice describes equipment inspections."
    )
    claim = claim.model_copy(update={"statement_kind": "recommendation"})
    other = claim.model_copy(update={"claim_id": "other"})
    calls = []

    class Completion:
        def complete(self, request):
            calls.append(request)
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            assert len(data["candidates"]) == 2
            raw = json.loads(minimum_response(data["review_units"], "recommendation"))
            for unit in data["review_units"]:
                if unit["position"] != "audience":
                    continue
                own_actions = [
                    u["id"]
                    for u in data["review_units"]
                    if u["candidate_id"] == unit["candidate_id"]
                    and u["path"] == "claim.content.body"
                ]
                assert unit["proposed_action_unit_ids"] == own_actions
                assert all(ref.startswith(unit["candidate_id"] + ".") for ref in own_actions)
                if unit["candidate_id"] == "C2":
                    decision = next(d for d in raw["units"] if d["id"] == unit["id"])
                    fit = next(r for r in decision["relations"] if r["relation"] == "action_object")
                    fit.update(
                        verdict="unsupported",
                        reason="irrelevant_proposal",
                        evidence=[],
                        gap="This target cannot perform the proposed operation.",
                    )
            return json.dumps(raw)

    receipts = BatchAttachmentSemanticEntailmentVerifier(
        Completion(), max_output_tokens=8192
    ).verify_many((claim, other), source.evidence)
    assert [r.outcome for r in receipts] == ["supported", "unsupported"]
    assert len(calls) == 1 and "cannot perform" in receipts[1].unsupported_summary
