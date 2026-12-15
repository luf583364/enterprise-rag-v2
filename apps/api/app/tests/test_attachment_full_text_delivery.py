from __future__ import annotations

import json
from app.tests.test_attachment_semantic_entailment_verifier import ChecklistCompletion
from datetime import timedelta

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
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.attachment_full_text_analysis import (
    AttachmentFullTextVerifiedAnalysisV1,
)
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.delivery_v1 import CitationCatalogV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import DocumentSupportContent
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_attachment_full_text_analysis import (
    _QueueCompletion,
    _CoverageQueueCompletion,
    _request,
    _two_chunk_request,
)


class _PublicCatalogOnly:
    def __init__(self) -> None:
        self.calls = 0

    def build(self, bundle):
        self.calls += 1
        return EvidenceCitationCatalogBuilderV1().build(bundle)


class _BrokenCatalog:
    def build(self, _bundle):
        raise RuntimeError("private store is unavailable")


class _EmptyCatalog:
    def build(self, bundle):
        return CitationCatalogV1(
            evidence_bundle_ref=ArtifactRef(
                artifact_id=bundle.bundle_id,
                revision=bundle.revision,
                artifact_hash=bundle.bundle_hash,
            ),
            items=(),
        )


def _case(*, partial: bool = False):
    request = _request(partial=partial)
    analysis_result = AttachmentFullTextAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )
    assert analysis_result.artifact is not None
    return request.evidence, analysis_result.artifact


def test_projection_failure_logs_structure_without_document_body(caplog):
    from pydantic import ValidationError

    class BrokenProjector:
        def project(self, *args):
            raise ValidationError.from_exception_data(
                "SyntheticView",
                [
                    {
                        "type": "string_too_long",
                        "loc": ("items", 0, "text"),
                        "input": "PRIVATE_DOCUMENT_BODY",
                        "ctx": {"max_length": 2},
                    }
                ],
            )

    evidence, analysis = _case()
    result = AttachmentFullTextDeliveryCoordinator(projector=BrokenProjector()).deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.failure_code == "ATTACHMENT_DELIVERY_PROJECTION_FAILED"
    assert "string_too_long" in caplog.text
    assert "items" in caplog.text and "text" in caplog.text
    assert analysis.analysis_output.request_ref.request_id in caplog.text
    assert "PRIVATE_DOCUMENT_BODY" not in caplog.text


@pytest.mark.parametrize(
    "rejected_slots", [("conclusion",), ("overview",), ("conclusion", "overview")]
)
def test_partial_document_without_summary_keeps_citation_selection_closed(rejected_slots):
    from app.tests.test_attachment_document_template import Verifier
    from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2

    request = _two_chunk_request()
    first, second = (item.evidence_id for item in request.evidence.items)
    claims = [
        {
            "role": "finding",
            "text": f"Synthetic fact {index}",
            "document": AttachmentDocumentContentV2(
                slot="finding",
                title=f"Topic {index}",
                body=f"Synthetic fact {index}",
            ).model_dump(mode="json"),
            "evidence_ids": [first],
        }
        for index in range(1)
    ]
    claims.extend(
        {
            "role": "overview",
            "text": "Synthetic summary",
            "document": AttachmentDocumentContentV2(
                slot=slot,
                body="Rejected summary" if slot in rejected_slots else "Supported summary",
            ).model_dump(mode="json"),
            "evidence_ids": [first, second] if slot in rejected_slots else [first],
        }
        for slot in ("conclusion", "overview")
    )
    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(
            _QueueCompletion(json.dumps({"claims": claims})),
            document_template_enabled=True,
        ),
        verifier=ClaimVerifierV2(semantic_verifier=Verifier(reject_step="Rejected summary")),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert analysis.artifact is not None, analysis.reason_codes
    result = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.answer_view is not None, result.reason_codes
    assert result.answer_view.status == "partial"
    summaries = [block for block in result.answer_view.blocks if block.kind == "summary"]
    assert len(summaries) == 2 - len(rejected_slots)
    assert all(block.label is None and block.body != "—" for block in summaries)
    assert {citation.evidence_id for citation in result.answer_view.citations} == {first}


def test_attachment_delivery_builds_closed_answer_view_using_public_catalog_only() -> None:
    evidence, analysis = _case()
    public_catalog = _PublicCatalogOnly()
    coordinator = AttachmentFullTextDeliveryCoordinator(catalog_builder=public_catalog)
    observed_at = NOW + timedelta(seconds=4)

    result = coordinator.deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
    )
    replay = coordinator.deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=observed_at,
    )

    assert result.outcome == "delivered_with_limitations"
    assert result.failure_code is None
    assert result.answer_view is not None
    assert result.plan_result is not None
    assert result.plan_result.plan is not None
    assert result.citation_catalog is not None
    assert replay == result
    assert public_catalog.calls == 2
    assert not hasattr(public_catalog, "build_server_catalog")

    citations_by_evidence = {item.evidence_id: item for item in result.answer_view.citations}
    snapshot = analysis.snapshot_result.snapshot
    assert snapshot is not None
    assert set(citations_by_evidence) == {
        reference.evidence_id for reference in snapshot.evidence_refs
    }
    assert all(
        item.source_type == "temporary_attachment" for item in citations_by_evidence.values()
    )
    assert all(
        item.file_id == "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        for item in citations_by_evidence.values()
    )
    planned_citations = set(result.plan_result.plan.citation_ids)
    assert planned_citations == {item.citation_id for item in citations_by_evidence.values()}
    assert all(set(block.citation_ids) <= planned_citations for block in result.answer_view.blocks)


@pytest.mark.parametrize("table_rows", [0, 9])
def test_typed_attachment_preserves_late_verified_sections_within_block_budget(table_rows):
    from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
    from app.tests.test_attachment_document_template import Verifier

    request = _request()
    evidence_id = request.evidence.items[0].evidence_id
    claims = [
        {
            "role": "overview",
            "text": "Maintenance summary",
            "evidence_ids": [evidence_id],
            "document": {"slot": slot, "body": "Maintenance summary"},
        }
        for slot in ("conclusion", "overview")
    ]
    if table_rows:
        claims.append(
            {
                "role": "finding",
                "text": "Inspection records",
                "evidence_ids": [evidence_id],
                "record_set": {
                    "title": "Inspection records",
                    "columns": ["Equipment", "Status"],
                    "rows": [[f"Unit {i}", "Inspected"] for i in range(table_rows)],
                },
            }
        )
    bodies = [f"Inspection condition {i}." for i in range(6)] + [
        "The current repair owner is unknown. Obtain the roster."
    ]
    claims.extend(
        {
            "role": "finding",
            "text": body,
            "evidence_ids": [evidence_id],
            "document": {"slot": "finding", "title": f"Condition {i}", "body": body},
        }
        for i, body in enumerate(bodies)
    )
    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(
            _QueueCompletion(json.dumps({"claims": claims})), document_template_enabled=True
        ),
        verifier=ClaimVerifierV2(semantic_verifier=Verifier()),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    result = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True)
    ).deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert result.answer_view is not None, result.reason_codes
    visible = result.answer_view.model_dump_json()
    assert all(body in visible for body in bodies)
    assert "DELIVERY_ATTACHMENT_FINDINGS_VISIBILITY_LIMITED" not in result.reason_codes
    tables = [block for block in result.answer_view.blocks if block.kind == "data_table"]
    assert sum(len(block.rows) for block in tables) == table_rows


def test_limited_attachment_delivery_keeps_limitation_visible() -> None:
    evidence, analysis = _case(partial=True)

    result = AttachmentFullTextDeliveryCoordinator().deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "delivered_with_limitations"
    assert result.answer_view is not None
    limitations = next(block for block in result.answer_view.blocks if block.kind == "limitations")
    assert any(item.message == "ATTACHMENT_CHUNKS_UNPROCESSED" for item in limitations.items)
    assert "ATTACHMENT_DELIVERY_COMPLETED_WITH_LIMITATIONS" in result.reason_codes


def test_semantic_attachment_delivery_hides_exact_coverage_claims() -> None:
    request = _two_chunk_request()
    first_id, second_id = (item.evidence_id for item in request.evidence.items)
    map_claims = {
        "claims": [
            {"role": "finding", "text": "Alpha is approved.", "evidence_ids": [first_id]},
            {"role": "finding", "text": "Beta is deferred.", "evidence_ids": [second_id]},
            {
                "role": "overview",
                "text": "The attachment records two decisions.",
                "evidence_ids": [first_id, second_id],
            },
            {
                "role": "action",
                "text": "Review the deferred decision.",
                "evidence_ids": [second_id],
            },
        ]
    }
    proposal = _QueueCompletion(json.dumps(map_claims))
    verification = _CoverageQueueCompletion(
        *[
            json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"})
            for _ in range(4)
        ]
    )
    analysis = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(proposal),
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                verification, max_output_tokens=4096
            )
        ),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))
    assert analysis.artifact is not None

    result = AttachmentFullTextDeliveryCoordinator().deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "delivered_with_limitations"
    assert result.answer_view is not None
    assert tuple(
        block.label
        for block in result.answer_view.blocks
        if block.kind in {"summary", "key_findings"}
    ) == ("结论", "核心发现", "行动建议")
    assert all(block.kind != "limitations" for block in result.answer_view.blocks)
    narrative = "\n".join(
        block.body if block.kind == "summary" else "\n".join(item.text for item in block.items)
        for block in result.answer_view.blocks
        if block.kind in {"summary", "key_findings"}
    )
    raw_chunks = tuple(item.candidate.content.text for item in request.evidence.items)
    assert all(raw not in narrative for raw in raw_chunks)
    assert "The attachment records two decisions." in narrative
    assert "Review the deferred decision." in narrative


def test_attachment_delivery_rejects_non_attachment_evidence() -> None:
    evidence, analysis = _case()
    item = evidence.items[0]
    replacement = DocumentSupportContent(
        excerpt_id="not-an-attachment",
        source_type="chunk",
        text="ordinary knowledge-base content",
        knowledge_base_id="kb-1",
        file_id="file-1",
    )
    changed_candidate = item.candidate.model_copy(
        update={
            "candidate_kind": "document_support",
            "content": replacement,
        }
    )
    changed_evidence = evidence.model_copy(
        update={"items": (item.model_copy(update={"candidate": changed_candidate}),)}
    )

    result = AttachmentFullTextDeliveryCoordinator().deliver(
        changed_evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert result.outcome == "refused"
    assert result.failure_code == "ATTACHMENT_DELIVERY_EVIDENCE_NOT_ATTACHMENT"
    assert result.answer_view is None


@pytest.mark.parametrize(
    "tamper_selected_evidence,declare_partial", [(False, True), (True, True), (False, False)]
)
def test_attachment_delivery_allows_unused_bundle_items_but_requires_selected_hashes(
    tamper_selected_evidence, declare_partial
) -> None:
    evidence, analysis = _case()
    original_item = evidence.items[0]
    extra_candidate = original_item.candidate.model_copy(
        update={"candidate_id": "unreferenced-attachment-candidate"}
    )
    extra_item = original_item.model_copy(
        update={
            "evidence_id": "unreferenced-attachment-evidence",
            "candidate": extra_candidate,
        }
    )
    selected = original_item
    if tamper_selected_evidence:
        selected = original_item.model_copy(
            update={
                "candidate": original_item.candidate.model_copy(
                    update={
                        "content": original_item.candidate.content.model_copy(
                            update={"text": "changed source text"}
                        )
                    }
                )
            }
        )
    expanded_evidence = evidence.model_copy(update={"items": (selected, extra_item)})
    expanded_bundle_ref = ArtifactRef(
        artifact_id=expanded_evidence.bundle_id,
        revision=expanded_evidence.revision,
        artifact_hash=expanded_evidence.bundle_hash,
    )

    snapshot = analysis.snapshot_result.snapshot
    assert snapshot is not None
    snapshot_values = snapshot.model_dump(
        mode="python",
        exclude={"schema_version", "content_hash", "evidence_bundle_ref"},
    )
    if declare_partial:
        snapshot_values["limitations"] = (
            *snapshot_values["limitations"],
            "ATTACHMENT_SELECTED_RANGE_ONLY",
        )
    expanded_snapshot = VerifiedAnalysisSnapshotV2.create(
        **snapshot_values,
        evidence_bundle_ref=expanded_bundle_ref,
    )
    output = analysis.analysis_output
    output_values = output.model_dump(
        mode="python",
        exclude={
            "schema_version",
            "content_hash",
            "verified_snapshot_ref",
            "verified_snapshot_hash",
        },
    )
    if declare_partial:
        output_values["limitations"] = (
            *output_values["limitations"],
            {
                "limitation_id": "selected-source-range",
                "code": "ATTACHMENT_SELECTED_RANGE_ONLY",
                "message": "仅核对已选择的原文范围，未覆盖其余部分。",
                "severity": "warning",
            },
        )
    expanded_output = AnalysisOutputEnvelopeV1.create(
        **output_values,
        verified_snapshot_ref=ArtifactRef(
            artifact_id=expanded_snapshot.verified_snapshot_id,
            revision=1,
            artifact_hash=expanded_snapshot.snapshot_hash,
        ),
        verified_snapshot_hash=expanded_snapshot.snapshot_hash,
    )
    expanded_analysis = AttachmentFullTextVerifiedAnalysisV1(
        **analysis.model_dump(
            mode="python",
            exclude={"snapshot_result", "analysis_output"},
        ),
        snapshot_result=analysis.snapshot_result.model_copy(update={"snapshot": expanded_snapshot}),
        analysis_output=expanded_output,
    )

    result = AttachmentFullTextDeliveryCoordinator().deliver(
        expanded_evidence,
        expanded_analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    if tamper_selected_evidence or not declare_partial:
        assert result.outcome == "refused"
        assert result.failure_code == "ATTACHMENT_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
        assert result.citation_catalog is None
    else:
        assert result.answer_view is not None
        assert result.failure_code is None
        assert all(
            "unreferenced-attachment-evidence" not in block.binding.evidence_ids
            for block in result.answer_view.blocks
            if hasattr(block, "binding")
        )


def test_attachment_delivery_returns_stable_catalog_failures() -> None:
    evidence, analysis = _case()

    failed = AttachmentFullTextDeliveryCoordinator(catalog_builder=_BrokenCatalog()).deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    invalid = AttachmentFullTextDeliveryCoordinator(catalog_builder=_EmptyCatalog()).deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )

    assert failed.failure_code == "ATTACHMENT_DELIVERY_CITATION_CATALOG_FAILED"
    assert invalid.failure_code == "ATTACHMENT_DELIVERY_CITATION_CATALOG_INVALID"
    assert failed.answer_view is None
    assert invalid.answer_view is None


def test_attachment_delivery_requires_active_scope_grant() -> None:
    evidence, analysis = _case()

    result = AttachmentFullTextDeliveryCoordinator().deliver(
        evidence,
        analysis,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=evidence.scope_grant_ref.expires_at,
    )

    assert result.outcome == "refused"
    assert result.failure_code == "ATTACHMENT_DELIVERY_SCOPE_GRANT_INACTIVE"
    assert result.citation_catalog is None


def test_exact_original_sections_survive_semantic_timeout_without_claiming_full_delivery():
    from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.application.analysis.attachment_semantic_entailment_verifier import (
        BatchAttachmentSemanticEntailmentVerifier,
    )
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
    from app.domain.agent_run.attachment_document_template import (
        ATTACHMENT_EXACT_OVERVIEW_TITLE,
        ATTACHMENT_EXACT_QUOTE_TITLE,
    )

    request = _request()
    item = request.evidence.items[0].candidate.content
    source = {"source_refs": [item.attachment_ref], "source_chunk_ids": [item.chunk_id]}
    quote = item.text
    draft = AttachmentAnalysisDraftV1.model_validate(
        {
            "claims": [
                {
                    **source,
                    "document": {
                        "slot": "conclusion",
                        "body": "Interpretation pending verification.",
                    },
                },
                {
                    **source,
                    "document": {
                        "slot": "overview",
                        "title": ATTACHMENT_EXACT_OVERVIEW_TITLE,
                        "items": [{"text": quote}],
                    },
                },
                {
                    **source,
                    "document": {
                        "slot": "finding",
                        "title": ATTACHMENT_EXACT_QUOTE_TITLE,
                        "body": quote,
                    },
                },
            ]
        }
    )
    model_requests = []

    class Timeout:
        def complete(self, request):
            model_requests.append(request)
            raise RuntimeError("MODEL_PROVIDER_TIMEOUT")

    analysis = AttachmentFullTextAnalysisCoordinator(
        verifier=ClaimVerifierV2(
            semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(
                Timeout(), repair_protocol=True
            ),
        )
    ).analyze(
        request, produced_at=NOW + timedelta(seconds=3), strategy=AttachmentDraftStrategy(draft)
    )
    assert len(model_requests) == 2
    assert sum('"task":"request_coverage"' in call.prompt for call in model_requests) == 1
    (semantic_call,) = [
        call for call in model_requests if '"task":"request_coverage"' not in call.prompt
    ]
    assert '"slot":"conclusion"' in semantic_call.prompt
    assert analysis.artifact.request_coverage.failure_code is not None
    delivered = AttachmentFullTextDeliveryCoordinator(
        projector=DeterministicAnswerViewProjectorV1(attachment_document_template_enabled=True),
    ).deliver(
        request.evidence,
        analysis.artifact,
        locale="zh-CN",
        timezone="Asia/Shanghai",
        observed_at=NOW + timedelta(seconds=4),
    )
    assert delivered.outcome == "delivered_with_limitations"
    assert delivered.answer_view.status == "partial"
    visible = delivered.answer_view.model_dump_json()
    assert quote in visible
    assert ATTACHMENT_EXACT_QUOTE_TITLE in visible
    assert ATTACHMENT_EXACT_OVERVIEW_TITLE in visible
    assert "Interpretation pending verification." not in visible
    assert delivered.answer_view.citations
