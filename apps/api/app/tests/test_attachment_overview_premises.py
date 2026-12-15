"""Introduction-only summaries use complete, same-source facts without new permissions."""

from datetime import timedelta
import hashlib
import json
from app.tests.test_attachment_semantic_entailment_verifier import checklist_response, _quote_text

import pytest

from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_full_text_analysis import _covered_response, _request
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_semantic_analysis_strategy import QueueCompletion


INTRO = "本需求文档描述企业知识助手的建设目标，供员工和管理员讨论需求。"
DETAILS = "\n".join(f"功能{i}需提供查询和权限管理。" for i in range(8))


class CapturedStrategy(AttachmentSemanticAnalysisStrategy):
    def propose_document(self, analysis_input):
        self.analysis_input = analysis_input
        result = super().propose_document(analysis_input)
        self.candidates = result.candidates
        return result


class VerificationCompletion:
    provider_id = "synthetic-independent-verifier"
    provider_version = "v1"

    def __init__(
        self,
        *,
        reject_summary=False,
        narrow_facts=False,
        reject_action=False,
        reject_broad_finding=False,
    ):
        self.payloads = []
        self.reject_summary = reject_summary
        self.narrow_facts = narrow_facts
        self.reject_action = reject_action
        self.reject_broad_finding = reject_broad_finding

    def complete(self, request):
        raw = request.prompt.split("VERIFICATION_DATA_START\n", 1)[1].split(
            "\nVERIFICATION_DATA_END", 1
        )[0]
        payload = json.loads(raw)
        if payload.get("task") == "request_coverage":
            return _covered_response(payload)
        self.payloads.append(payload)
        rejected = self.reject_summary and payload["claim"]["statement_kind"] == "inference"
        rejected |= self.reject_action and payload["claim"]["statement_kind"] == "recommendation"
        rejected |= (
            self.reject_broad_finding
            and payload["claim"]["statement_kind"] == "fact"
            and len(payload["evidence"]) > 1
        )
        support = payload["evidence"]
        if self.narrow_facts and payload["claim"]["statement_kind"] == "fact":
            support = [item for item in support if _quote_text(item) == DETAILS]
        return checklist_response(
            json.dumps(
                {
                    "outcome": "unsupported" if rejected else "supported",
                    "evidence_ids": [] if rejected else [item["evidence_id"] for item in support],
                }
            ),
            request,
        )


def _run(
    *,
    intro=INTRO,
    summary_source="intro",
    action=False,
    reject_summary=False,
    broad_finding=False,
    narrow_facts=False,
    reject_action=False,
    action_override=None,
    reject_broad_finding=False,
):
    payload = _payload()
    base = payload.excerpts[0]
    excerpts = tuple(
        base.model_copy(
            update={
                "chunk_id": f"att-a:chunk:{index + 1}:synthetic",
                "segment_id": f"paragraph:{index}",
                "source_span": f"paragraph:{index}",
                "text": text,
                "heading_path": (f"Section {index + 1}",),
                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                "char_start": 0,
                "char_end": len(text),
            }
        )
        for index, text in enumerate((intro, DETAILS))
    )
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": excerpts,
                "total_chunks": 2,
                "processed_chunks": 2,
            }
        )
    )
    evidence = {item.candidate.content.text: item.evidence_id for item in request.evidence.items}
    intro_id, details_id = evidence[intro], evidence[DETAILS]
    refs = (
        [intro_id]
        if summary_source == "intro"
        else [details_id]
        if summary_source == "findings"
        else [intro_id, details_id]
    )
    claims = [
        {
            "role": "finding",
            "evidence_ids": [details_id],
            "document": AttachmentDocumentContentV2(
                slot="finding",
                title=f"功能{i}",
                body=f"功能{i}需提供查询和权限管理。",
            ).model_dump(mode="json"),
        }
        for i in range(8)
    ]
    claims.extend(
        {
            "role": "overview",
            "evidence_ids": refs,
            "document": AttachmentDocumentContentV2(slot=slot, body=INTRO).model_dump(mode="json"),
        }
        for slot in ("conclusion", "overview")
    )
    if action:
        claims.append(
            {
                "role": "action",
                "evidence_ids": [intro_id],
                "document": AttachmentDocumentContentV2(
                    slot="recommendation",
                    body="组织需求讨论。",
                    audience="管理员",
                ).model_dump(mode="json"),
            }
        )
        if action_override:
            claims[-1]["document"].update(action_override)
    # Preserve proposal coverage even when only the fact source is used by summaries.
    if summary_source == "findings" or broad_finding:
        claims[0]["evidence_ids"].append(intro_id)
    strategy = CapturedStrategy(
        QueueCompletion(json.dumps({"claims": claims})), document_template_enabled=True
    )
    verification = VerificationCompletion(
        reject_summary=reject_summary,
        narrow_facts=narrow_facts,
        reject_action=reject_action,
        reject_broad_finding=reject_broad_finding,
    )
    result = AttachmentFullTextAnalysisCoordinator(
        strategy=strategy,
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                verification, max_output_tokens=4096
            )
        ),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert result.artifact is not None, result.reason_codes
    strategy.verified_snapshot = result.artifact.snapshot_result.snapshot
    delivery = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        result.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivery.answer_view is not None, delivery.reason_codes
    return strategy, verification, delivery.answer_view, intro_id, details_id


@pytest.mark.parametrize("summary_source", ["intro", "mixed"])
def test_independent_introduction_supports_summary_without_displacing_eight_findings(
    summary_source,
):
    strategy, verifier, view, intro_id, details_id = _run(summary_source=summary_source)
    summaries = [block for block in view.blocks if block.kind == "summary"]
    assert [block.body for block in summaries[:2]] == [INTRO, INTRO]
    assert sum(len(block.items) for block in view.blocks if block.kind == "key_findings") == 8
    summaries = [
        claim for claim in strategy.candidates.claims if claim.statement_kind == "inference"
    ]
    assert len(summaries) == 2
    claims = {claim.claim_id: claim for claim in strategy.candidates.claims}
    for summary in summaries:
        exact = [
            claims[ref]
            for ref in summary.premise_claim_ids
            if claims[ref].verification_mode == "exact_excerpt"
        ]
        expected = {intro_id} if summary_source == "intro" else {intro_id, details_id}
        assert {claim.evidence_ids[0] for claim in exact} == expected
        assert next(claim for claim in exact if claim.evidence_ids == (intro_id,)).text == INTRO
    payloads = [
        item for item in verifier.payloads if item["claim"]["statement_kind"] == "inference"
    ]
    assert len(payloads) == 2  # Existing independent semantic verification is still required.
    assert all(INTRO in [_quote_text(item) for item in payload["evidence"]] for payload in payloads)


def test_truncated_sentinel_does_not_authorize_the_rest_of_a_long_paragraph():
    strategy, verifier, view, _, _ = _run(intro=INTRO + "不得把截断内容当成全文。" * 40)
    assert "ATTACHMENT_SEMANTIC_INTERPRETATION_WITHOUT_PREMISE" in strategy.candidates.limitations
    assert not any(item["claim"]["statement_kind"] == "inference" for item in verifier.payloads)
    assert not any(block.kind == "summary" for block in view.blocks)
    assert sum(len(block.items) for block in view.blocks if block.kind == "key_findings") == 8


def test_complete_source_facts_do_not_depend_on_displayed_finding_support():
    strategy, _, _, _, _ = _run(summary_source="findings")
    claims = {claim.claim_id: claim for claim in strategy.candidates.claims}
    for claim in claims.values():
        if claim.statement_kind == "inference":
            assert all(
                claims[ref].verification_mode == "exact_excerpt" for ref in claim.premise_claim_ids
            )


def test_long_source_still_requires_a_verified_semantic_finding_premise():
    strategy, verifier, view, intro_id, _ = _run(
        intro=INTRO + "完整长段支持。" * 60, broad_finding=True
    )
    assert [b.body for b in view.blocks if b.kind == "summary"][:2] == [INTRO, INTRO]
    claims = {claim.claim_id: claim for claim in strategy.candidates.claims}
    for claim in claims.values():
        if claim.statement_kind == "inference":
            assert all(
                claims[ref].verification_mode == "semantic_entailment"
                for ref in claim.premise_claim_ids
            )
            assert claim.evidence_ids == (intro_id,)
    assert (
        sum(payload["claim"]["statement_kind"] == "inference" for payload in verifier.payloads) == 2
    )


def test_complete_source_action_remains_independently_verified_after_private_quote_narrows():
    strategy, verifier, _, intro_id, _ = _run(action=True, broad_finding=True, narrow_facts=True)
    claims = {claim.claim_id: claim for claim in strategy.candidates.claims}
    action = next(claim for claim in claims.values() if claim.statement_kind == "recommendation")
    assert all(claims[ref].verification_mode == "exact_excerpt" for ref in action.premise_claim_ids)
    assert action.evidence_ids == (intro_id,)
    payload = next(
        item for item in verifier.payloads if item["claim"]["statement_kind"] == "recommendation"
    )
    assert [_quote_text(item) for item in payload["evidence"]] == [INTRO]
    assert any(
        claim.claim_id == action.claim_id for claim in strategy.verified_snapshot.verified_claims
    )


@pytest.mark.parametrize(
    "unsupported",
    [
        {"body": "All planned features have already been implemented; require their use."},
        {"audience": "Department absent from the document"},
    ],
)
def test_complete_exact_premise_does_not_override_action_semantic_rejection(unsupported):
    strategy, verifier, view, _, _ = _run(
        action=True, reject_action=True, action_override=unsupported
    )
    action = next(c for c in strategy.candidates.claims if c.statement_kind == "recommendation")
    payload = next(p for p in verifier.payloads if p["claim"]["statement_kind"] == "recommendation")
    document = payload["claim"]["content"]
    assert all(document[field] == value for field, value in unsupported.items())
    assert [_quote_text(item) for item in payload["evidence"]] == [INTRO]
    assert not any(
        c.claim_id == action.claim_id for c in strategy.verified_snapshot.verified_claims
    )
    assert all(value not in view.model_dump_json() for value in unsupported.values())


@pytest.mark.parametrize("broad_finding", [False, True])
def test_truncated_source_does_not_authorize_action_when_finding_cannot_cover_it(broad_finding):
    # Group support no longer shrinks to a model-selected subset. Explicitly
    # reject the broad semantic finding to preserve this missing-premise case.
    strategy, verifier, _, _, _ = _run(
        action=True,
        intro=INTRO + "Long source context. " * 50,
        broad_finding=broad_finding,
        narrow_facts=True,
        reject_broad_finding=True,
    )
    assert not any(p["claim"]["statement_kind"] == "recommendation" for p in verifier.payloads)
    assert not any(
        c.statement_kind == "recommendation" for c in strategy.verified_snapshot.verified_claims
    )


def test_complete_fact_premise_does_not_override_independent_summary_rejection():
    _, verifier, view, _, _ = _run(reject_summary=True)
    assert sum(item["claim"]["statement_kind"] == "inference" for item in verifier.payloads) == 2
    assert not any(block.kind == "summary" for block in view.blocks)
    assert sum(len(block.items) for block in view.blocks if block.kind == "key_findings") == 8


def test_private_quote_narrowing_preserves_selected_group_and_independent_intro_summary():
    strategy, verifier, view, intro_id, details_id = _run(broad_finding=True, narrow_facts=True)
    assert [b.body for b in view.blocks if b.kind == "summary"][:2] == [INTRO, INTRO]
    first = next(
        claim
        for claim in strategy.candidates.claims
        if claim.verification_mode == "semantic_entailment"
    )
    assert set(first.evidence_ids) == {intro_id, details_id}
    verified = next(
        claim
        for claim in strategy.verified_snapshot.verified_claims
        if claim.claim_id == first.claim_id
    )
    # Private Q selection does not narrow the formal selected-group support.
    assert {ref.evidence_id for ref in verified.evidence_refs} == {intro_id, details_id}
    assert (
        sum(payload["claim"]["statement_kind"] == "inference" for payload in verifier.payloads) == 2
    )


def test_partial_rejections_log_only_safe_claim_identity_and_reason(caplog):
    marker = "https://private.invalid/?token=SECRET_CREDENTIAL"
    strategy, _, _, _, _ = _run(intro=INTRO + marker, reject_summary=True)
    assert "attachment analysis candidates rejected" in caplog.text
    assert strategy.analysis_input.request_ref.request_id in caplog.text
    records = [
        record
        for record in caplog.records
        if "attachment analysis candidates rejected" in record.message
    ]
    assert records and all(
        record.request_id == strategy.analysis_input.request_ref.request_id for record in records
    )
    assert "ATTACHMENT_SEMANTIC_NOT_ENTAILED" in caplog.text
    assert INTRO not in caplog.text and DETAILS not in caplog.text and marker not in caplog.text


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("text", "ANALYSIS_PREMISE_NOT_VERIFIED"),
        ("scope", "ANALYSIS_PREMISE_NOT_VERIFIED"),
        ("unrelated", "ANALYSIS_PREMISE_EVIDENCE_MISMATCH"),
        ("unknown", "ANALYSIS_PREMISE_EVIDENCE_MISMATCH"),
    ],
)
def test_forged_or_unrelated_support_cannot_authorize_interpretations(mutation, reason):
    strategy, _, _, intro_id, details_id = _run(action=True)
    claims = list(strategy.candidates.claims)
    other = next(
        c
        for c in claims
        if c.verification_mode == "exact_excerpt" and c.evidence_ids == (details_id,)
    )
    for index, claim in enumerate(claims):
        if claim.verification_mode == "exact_excerpt" and claim.evidence_ids == (intro_id,):
            if mutation == "text":
                claims[index] = claim.model_copy(
                    update={"text": "A forged statement absent from the source"}
                )
            elif mutation == "scope":
                claims[index] = claim.model_copy(
                    update={
                        "scope": claim.scope.model_copy(update={"subject_refs": ("att_foreign",)})
                    }
                )
        elif claim.statement_kind in {"inference", "recommendation"}:
            if mutation == "unrelated":
                claims[index] = claim.model_copy(update={"premise_claim_ids": (other.claim_id,)})
            elif mutation == "unknown":
                claims[index] = claim.model_copy(
                    update={"evidence_ids": ("evidence-outside-bundle",)}
                )
    candidates = strategy.candidates.model_copy(update={"claims": tuple(claims)})
    completion = VerificationCompletion()
    result = ClaimVerifierV2(
        semantic_verifier=AttachmentSemanticEntailmentVerifier(completion)
    ).verify(
        strategy.analysis_input,
        candidates,
    )
    rejected = [
        claim
        for claim in result.rejected_claims
        if claim.statement_kind in {"inference", "recommendation"}
    ]
    assert len(rejected) == 3 and all(claim.reason_code == reason for claim in rejected)
    assert not any(
        payload["claim"]["statement_kind"] in {"inference", "recommendation"}
        for payload in completion.payloads
    )


def test_other_attachment_fact_cannot_replace_the_original_source_premise():
    from app.tests.test_attachment_semantic_analysis_strategy import multi_attachment_input

    analysis_input = multi_attachment_input()
    first, second = analysis_input.evidence.items
    assert first.candidate.content.attachment_ref != second.candidate.content.attachment_ref
    candidates = AttachmentSemanticAnalysisStrategy(
        QueueCompletion(
            json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": second.candidate.content.text,
                            "evidence_ids": [second.evidence_id],
                        },
                        {
                            "role": "overview",
                            "text": first.candidate.content.text,
                            "evidence_ids": [first.evidence_id],
                        },
                    ]
                }
            )
        )
    ).propose(analysis_input)
    summary = next(claim for claim in candidates.claims if claim.statement_kind == "inference")
    original = next(
        claim for claim in candidates.claims if claim.claim_id in summary.premise_claim_ids
    )
    assert original.evidence_ids == (first.evidence_id,)
    foreign = next(
        claim
        for claim in candidates.claims
        if claim.verification_mode == "exact_excerpt"
        and claim.evidence_ids == (second.evidence_id,)
    )
    forged = candidates.model_copy(
        update={
            "claims": tuple(
                claim.model_copy(update={"premise_claim_ids": (foreign.claim_id,)})
                if claim.claim_id == summary.claim_id
                else claim
                for claim in candidates.claims
            )
        }
    )
    completion = VerificationCompletion()
    result = ClaimVerifierV2(
        semantic_verifier=AttachmentSemanticEntailmentVerifier(completion)
    ).verify(analysis_input, forged)
    assert any(
        claim.claim_id == summary.claim_id
        and claim.reason_code == "ANALYSIS_PREMISE_EVIDENCE_MISMATCH"
        for claim in result.rejected_claims
    )
    assert not any(
        payload["claim"]["statement_kind"] == "inference" for payload in completion.payloads
    )
