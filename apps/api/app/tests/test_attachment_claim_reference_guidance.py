"""Generic counterexamples for per-claim references; no user document fixtures."""

import json
from app.tests.test_attachment_semantic_entailment_verifier import checklist_response, _quote_text

import pytest

from app.application.analysis.attachment_semantic_analysis_strategy import (
    _map_prompt,
    _reduce_prompt,
    _repair_prompt,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests.test_attachment_semantic_entailment_verifier import _claim


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("stage", ["map", "reduce", "repair"])
def test_each_candidate_stage_explains_the_same_reference_boundary(typed, stage):
    prompt = {
        "map": lambda: _map_prompt("Analyze", (), document_template=typed),
        "reduce": lambda: _reduce_prompt("Analyze", (), document_template=typed),
        "repair": lambda: _repair_prompt('{"claims":[]}', document_template=typed),
    }[stage]()
    assert "only that claim's evidence_ids" in prompt
    assert "no automatic access to other rows or the whole file" in prompt
    assert "A title is not a proxy for the body" in prompt
    assert "frequency or units" in prompt
    assert "a title, a header defining checks per period" in prompt
    assert "sources containing the header and both rows" in prompt
    assert "actual selectable source IDs supplied for this call" in prompt
    assert (
        "does not acquire new configuration, approval or business-rule decision authority" in prompt
    )
    assert "Do not promise unverified outcomes" in prompt
    assert "workload or severity ratings require an evidenced basis" in prompt
    if stage == "repair":
        assert "Do not expand references during schema repair" in prompt
    if typed:
        assert "e.g. evidence-supported 员工端 or HR端" not in prompt
        assert "evidence-supported actual person or role" in prompt
        assert "without asserting an assignment" in prompt
        assert "errors or ambiguous values" in prompt
        assert "summarize themes; do not enumerate every row" in prompt
        assert "complete checklist or item-by-item review is explicitly requested" in prompt


@pytest.mark.parametrize("slot", ["conclusion", "finding"])
@pytest.mark.parametrize("complete_references", [False, True])
def test_title_does_not_implicitly_supply_uncited_periods_or_header(slot, complete_references):
    body = "The plan sets two checks per quarter and four per year."
    text = AttachmentDocumentContentV2(
        slot=slot,
        body=body,
        **({"title": "Check schedule"} if slot == "finding" else {}),
    ).claim_text
    analysis_input, claim = _claim(text=text, evidence_text="Check plan")
    base = analysis_input.evidence.items[0]
    rows = ("Check plan", "Frequency: checks per period", "Quarter: 2", "Year: 4")
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"evidence-reference-{i}",
                "candidate": base.candidate.model_copy(
                    update={"content": base.candidate.content.model_copy(update={"text": row})}
                ),
            }
        )
        for i, row in enumerate(rows)
    )
    selected = items[1:] if complete_references else items[:1]
    claim = claim.model_copy(
        update={
            "evidence_ids": tuple(item.evidence_id for item in selected),
            "statement_kind": "inference" if slot == "conclusion" else "fact",
            "verification_mode": "premise_bound_interpretation"
            if slot == "conclusion"
            else "semantic_entailment",
        }
    )

    class InspectActualVerifierInput:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            supplied = [_quote_text(item) for item in data["evidence"]]
            # The real verifier must neither append the unselected same-file rows,
            # nor strip the unsupported factual assertion from the candidate.
            assert supplied == [item.candidate.content.text for item in selected]
            assert (
                json.dumps(
                    data["claim"]["content"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                == text
            )
            supported = set(rows[1:]) <= set(supplied)
            return checklist_response(
                json.dumps(
                    {
                        "outcome": "supported" if supported else "unsupported",
                        "evidence_scope": "supplied_group",
                    }
                ),
                request,
            )

    result = AttachmentSemanticEntailmentVerifier(InspectActualVerifierInput()).verify(
        claim,
        analysis_input.evidence.model_copy(update={"items": items}),
    )
    assert result.outcome == ("supported" if complete_references else "unsupported")
    assert result.evidence_ids == (
        tuple(sorted(item.evidence_id for item in selected)) if complete_references else ()
    )


@pytest.mark.parametrize(
    "body",
    [
        "Define the alert threshold and approve the configuration.",
        "Review the alert to guarantee perfect accuracy and eliminate every false alarm.",
    ],
)
def test_existing_recipient_does_not_authorize_new_decision_rights_or_guarantees(body):
    source = "The warehouse clerk receives stock alerts. Threshold ownership is not specified."
    document = AttachmentDocumentContentV2(
        slot="recommendation", body=body, audience="Warehouse clerk"
    )
    analysis_input, claim = _claim(text=document.claim_text, evidence_text=source)
    claim = claim.model_copy(
        update={
            "statement_kind": "recommendation",
            "verification_mode": "premise_bound_interpretation",
        }
    )

    class InspectIndependentRejection:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            assert data["claim"]["content"]["body"] == body
            assert data["claim"]["content"]["audience"] == "Warehouse clerk"
            assert [_quote_text(item) for item in data["evidence"]] == [source]
            # This fake supplies the independent decision, not a production
            # keyword rule or a claim that a real model has passed this case.
            return checklist_response('{"outcome":"unsupported","evidence_ids":[]}', request)

    result = AttachmentSemanticEntailmentVerifier(InspectIndependentRejection()).verify(
        claim, analysis_input.evidence
    )
    assert result.outcome == "unsupported"
    assert result.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
