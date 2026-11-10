"""Replay the observed rejection through real Analysis/Delivery, without a model."""

import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest

from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
    attachment_compatibility_text,
)
from app.application.analysis.attachment_draft_review import attachment_draft_review
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.delivery.attachment_full_text_delivery import (
    AttachmentFullTextDeliveryCoordinator,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.analysis_candidates import ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_full_text_analysis import _CoverageQueueCompletion, _request, NOW


FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "attachment_rejected_brief_premises.json").read_text(
        encoding="utf-8"
    )
)
REF = "att_" + "a" * 32


def request_and_draft():
    payload = _payload()
    base = payload.excerpts[0]
    excerpts = tuple(
        base.model_copy(
            update={
                "chunk_id": f"{REF}:chunk:{index}",
                "segment_id": f"paragraph:{index}",
                "source_span": f"paragraph:{index}",
                "text": text,
                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                "char_start": 0,
                "char_end": len(text),
            }
        )
        for index, text in enumerate(FIXTURE["evidence_texts"], 1)
    )
    request = _request(
        payload=payload.model_copy(
            update={
                "excerpts": excerpts,
                "total_chunks": len(excerpts),
                "processed_chunks": len(excerpts),
            }
        )
    )
    draft = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": [REF],
                    "document": {"slot": "conclusion", "body": FIXTURE["body"]},
                }
            ]
        }
    )
    return request, draft


class ReplayVerdict:
    def __init__(self, supported=False):
        self.supported = supported
        self.calls = 0

    def review_request_coverage(self, analysis_input, candidates, *, timeout_ms=None):
        return AttachmentSemanticEntailmentVerifier(
            _CoverageQueueCompletion()
        ).review_request_coverage(
            analysis_input,
            candidates,
            timeout_ms=timeout_ms,
        )

    def verify(self, claim, evidence, *, timeout_ms=None):
        self.calls += 1
        return SemanticVerificationDecisionV1(
            outcome="supported" if self.supported else "unsupported",
            evidence_ids=claim.evidence_ids if self.supported else (),
            reason_code="ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
            if self.supported
            else "ATTACHMENT_SEMANTIC_NOT_ENTAILED",
            unsupported_summary=None
            if self.supported
            else FIXTURE["verdict"]["unsupported_summary"],
            verifier_id="offline-verdict-replay",
            verifier_version="v1",
        )


def deliver(request, artifact, template=True):
    return AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=template)
    ).deliver(
        request.evidence,
        artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )


@pytest.mark.parametrize("template", [False, True])
def test_real_rejected_brief_retains_audit_and_review_but_never_dumps_premises(template):
    request, draft = request_and_draft()
    verifier = ReplayVerdict()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=verifier)
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(draft)
    )
    assert verifier.calls == 1
    snapshot = result.artifact.snapshot_result.snapshot
    assert len(snapshot.verified_claims) == len(FIXTURE["evidence_texts"])
    assert len(snapshot.rejected_claims) == 1
    assert ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE in snapshot.limitations
    review = attachment_draft_review(draft, result.artifact, request.evidence)
    assert review.rejected_documents[0].candidate_index == 0
    assert (
        review.rejected_documents[0].unsupported_summary
        == FIXTURE["verdict"]["unsupported_summary"]
    )
    delivery = deliver(request, result.artifact, template)
    assert delivery.outcome == "delivered_with_limitations", delivery.reason_codes
    assert delivery.answer_view.status == "partial"
    assert {block.kind for block in delivery.answer_view.blocks} == {"limitations"}
    # The Analysis decision is the answer, not a collapsed incidental warning.
    primary = delivery.answer_view.blocks[0]
    assert primary.visibility == "primary"
    assert [item.code for item in primary.items] == [ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE]
    assert all(block.visibility == "secondary" for block in delivery.answer_view.blocks[1:])
    assert len(
        {item.limitation_id for block in delivery.answer_view.blocks for item in block.items}
    ) == sum(len(block.items) for block in delivery.answer_view.blocks)
    rendered = attachment_compatibility_text(delivery.answer_view)
    assert "当前已核验材料不足以回答该问题" in rendered
    assert FIXTURE["body"] not in rendered
    assert not any(text in rendered for text in FIXTURE["evidence_texts"])


def test_revised_brief_still_uses_verifier_and_clears_prior_unavailable_status():
    request, draft = request_and_draft()
    rejected = ReplayVerdict()
    coordinator = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=rejected)
    )
    prior = coordinator.analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(draft)
    )
    assert attachment_draft_review(draft, prior.artifact, request.evidence)
    # Controlled supported decision checks recovery wiring, not model accuracy.
    revised = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    "source_refs": [REF],
                    "document": {
                        "slot": "conclusion",
                        "body": "当前核对范围不足以确认所问期间的实际次数。",
                    },
                }
            ]
        }
    )
    accepted = ReplayVerdict(supported=True)
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=accepted)
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(revised)
    )
    assert accepted.calls == 1
    assert (
        ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
        not in result.artifact.snapshot_result.snapshot.limitations
    )
    rendered = attachment_compatibility_text(deliver(request, result.artifact).answer_view)
    assert revised.claims[0].document.body in rendered
    assert "当前已核验材料不足以回答该问题" not in rendered


def test_normal_exact_excerpt_analysis_remains_deliverable():
    request = _request()
    result = AttachmentFullTextAnalysisCoordinator().analyze(
        request, produced_at=NOW + timedelta(seconds=3)
    )
    assert (
        ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
        not in result.artifact.snapshot_result.snapshot.limitations
    )
    delivery = deliver(request, result.artifact)
    assert any(block.kind == "key_findings" for block in delivery.answer_view.blocks)
    assert request.evidence.items[0].candidate.content.text in attachment_compatibility_text(
        delivery.answer_view
    )


@pytest.mark.parametrize("accepted_record", [False, True])
def test_fact_records_only_or_with_rejected_overview_preserve_only_answer_content(accepted_record):
    from app.tests.test_attachment_draft_strategy import draft, record
    from app.domain.agent_run.attachment_document_template import document_content

    row = record("fact", "source-method")
    row["record_set"]["rows"].append(
        [
            *row["record_set"]["rows"][0][:1],
            "second-source-method",
            *row["record_set"]["rows"][0][2:],
        ]
    )
    claims = [row]
    if accepted_record:
        # Representative table plus failed extra overview, not invented C14 history.
        claims.extend(claim.model_dump(mode="json") for claim in draft().claims)
    candidate = AttachmentAnalysisDraftV1.model_validate({"claims": claims})

    class SelectRecords(ReplayVerdict):
        def verify(self, claim, evidence, *, timeout_ms=None):
            self.supported = accepted_record and document_content(claim.text) is None
            return super().verify(claim, evidence, timeout_ms=timeout_ms)

    request = _request()
    result = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(semantic_verifier=SelectRecords())
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(candidate)
    )
    unavailable = (
        ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE
        in result.artifact.snapshot_result.snapshot.limitations
    )
    assert unavailable is not accepted_record
    delivery = deliver(request, result.artifact)
    assert delivery.answer_view is not None, delivery.reason_codes
    tables = [block for block in delivery.answer_view.blocks if block.kind == "data_table"]
    if accepted_record:
        assert len(tables) == 1
        assert len(tables[0].rows) == 2
        assert all(
            block.visibility == "secondary"
            for block in delivery.answer_view.blocks
            if block.kind == "limitations"
        )
    else:
        assert not tables
        assert {block.kind for block in delivery.answer_view.blocks} == {"limitations"}
