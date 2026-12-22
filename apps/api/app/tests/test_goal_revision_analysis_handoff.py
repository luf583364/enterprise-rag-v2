"""Full-revision proof reaches the original knowledge Analysis and Delivery."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request_v4
from app.application.delivery.goal_delivery_projection import (
    build_goal_delivery_request_v4,
    project_goal_delivery,
    render_goal_delivery_text,
)
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.analysis.knowledge_semantic_analysis import KnowledgeQuestionAnswerStrategy
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.goal_revision_analysis_request import (
    GoalAnalysisRequestV4,
    GoalDocumentEvidenceViewV4,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.goal_admission_context import GoalAdmissionSubjectBindingV2
from app.domain.evidence.goal_evidence_view import GoalDocumentEvidenceViewV1
from app.domain.evidence.goal_revision_full_text import govern_goal_revision_full_text
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_knowledge_revision_full_text import _case
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.application.analysis.knowledge_semantic_analysis import KnowledgeSemanticEntailmentVerifier
from app.domain.evidence.normalizers import default_normalizer_registry
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _collect,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "source_text",
    [
        "# policy\ncomplete source\n",
        "# policy\ncomplete source\n" + "context " * 600 + "\nlast condition.\n",
    ],
    ids=("single-segment", "multiple-segments"),
)
@pytest.mark.parametrize("content_only", [False, True])
async def test_complete_revision_summary_is_verified_without_index_lineage(
    source_text, content_only
):
    handoff, runtime, _, source, _, _ = _case(
        source_text.encode("utf-8"),
        document_answer_purpose="document_content" if content_only else None,
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    capture = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=3)
    ).capture(
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        grant=handoff.grant,
        retrieval_target_ids=handoff.grant.knowledge_base_ids,
        include_document_identities=True,
    )
    identity = capture.document_identities[0]
    date_review = DocumentBusinessDateReviewV1(
        document_id=identity.document_id,
        revision_id=identity.revision_id,
        content_hash=identity.content_hash,
        effective_date=NOW.date(),
        reviewed_by="reviewer:test",
        reviewed_at=NOW,
    )
    bindings = tuple(
        GoalAdmissionSubjectBindingV2(
            goal_id=item.goal_id,
            subject_id=item.subject_binding.subject_id,
            binding=item.subject_binding.binding,
        )
        for item in handoff.document_decision.subject_bindings
    )
    arguments = (
        handoff.route,
        handoff.grant,
        outcome.compilation,
        outcome.batch,
        outcome.knowledge_scopes,
        capture.snapshot,
        capture.document_identities,
    )
    keywords = dict(
        receipts=outcome.revision_read_receipts,
        subject_bindings=bindings,
        policy=default_admission_policy(
            policy_snapshot_version=handoff.route.policy_summary.policy_snapshot_version,
        ),
        assessed_at=NOW + timedelta(seconds=3),
    )
    reviewed = {(identity.kb_id, identity.document_id): (date_review, "d" * 64)}
    evidence = govern_goal_revision_full_text(
        *arguments,
        {} if content_only else reviewed,
        undated_content_enabled=content_only,
        **keywords,
    )
    assert evidence.entries[0].outcome == "ready"
    assert all(item.content.knowledge_base_lineage is None for item in evidence.items)
    view = EvidenceAssembler.build_goal_document_evidence_view_v4(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        evidence,
        built_at=NOW + timedelta(seconds=4),
        scopes=outcome.knowledge_scopes,
    )
    assert type(view) is GoalDocumentEvidenceViewV4
    assert view.chunk_view is None and view.context_hash is None
    claim_item = min(view.items, key=lambda item: item.revision_blob_proof.char_start)
    with pytest.raises(ValueError):
        GoalDocumentEvidenceViewV1.model_validate(view.model_dump(mode="json"))
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=4),
        view=view,
        scopes=outcome.knowledge_scopes,
    )
    assert status.outcome == "ready"
    budget = AnalysisBudget(
        max_claims=4, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
    )
    request = build_goal_analysis_request_v4(
        handoff.route,
        handoff.grant,
        status,
        view,
        budget,
        handoff_at=NOW + timedelta(seconds=5),
    )
    assert GoalAnalysisRequestV4.model_validate(request.model_dump(mode="json")) == request

    class Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, _request):
            prompt_items = json.loads(_request.prompt.rsplit("\n", 1)[-1])["EVIDENCE"]
            assert "".join(item["text"] for item in prompt_items) == source_text
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": "complete source",
                            "evidence_ids": [claim_item.evidence_id],
                            "risk_level": "high",
                        }
                    ],
                }
            )

    class Verifier:
        def verify_goal_many(self, candidates, request, requirement_id, *, budget, timeout_ms):
            return (
                SemanticVerificationDecisionV1(
                    outcome="supported",
                    evidence_ids=(claim_item.evidence_id,),
                    reason_code="KNOWLEDGE_SEMANTIC_SUPPORTED",
                    verifier_id="test",
                    verifier_version="v1",
                ),
            )

    analysis = analyze_goal_documents(
        request, KnowledgeQuestionAnswerStrategy(Completion()), Verifier()
    )
    delivery_request = build_goal_delivery_request_v4(
        request,
        analysis,
        handoff.grant,
        requested_at=NOW + timedelta(seconds=6),
    )
    delivery = project_goal_delivery(delivery_request)
    assert delivery.outcome == ("partial" if content_only else "ready")
    assert len(delivery.citation_catalog) == 1
    assert "complete source" in render_goal_delivery_text(delivery)
    assert delivery.citation_catalog[0] == claim_item.citation
    from app.application.delivery.goal_composite_delivery_projection import (
        GoalCompositeDeliveryProjectionV1,
    )

    composite = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        knowledge_request=delivery_request,
        projected_at=NOW + timedelta(seconds=6),
    )
    assert composite.outcome == ("partial" if content_only else "ready")
    assert composite.citation_catalog == delivery.citation_catalog
    from app.application.delivery.goal_composite_delivery_projection import (
        render_goal_composite_delivery_text,
    )

    sealed = composite.model_dump_json()
    text = render_goal_composite_delivery_text(composite, document_narrative=True)
    assert "文档归纳" in text and "- complete source" not in text
    assert composite.model_dump_json() == sealed
    assert type(composite).model_validate_json(sealed) == composite
    if content_only:
        from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED

        assert DOCUMENT_CONTENT_DATE_UNREVIEWED in analysis.entries[0].limitation_codes
        assert "业务日期未审核" in render_goal_delivery_text(delivery)
        stripped = type(analysis).build(
            **{
                **{
                    key: getattr(analysis, key)
                    for key in type(analysis).model_fields
                    if key not in {"content_hash", "entries", "outcome"}
                },
                "entries": (analysis.entries[0].model_copy(update={"limitation_codes": ()}),),
                "outcome": "verified",
            }
        )
        with pytest.raises(ValueError, match="GOAL_DELIVERY_DATE_LIMITATION_MISSING"):
            build_goal_delivery_request_v4(
                request, stripped, handoff.grant, requested_at=NOW + timedelta(seconds=6)
            )
        changed_route = request.route_plan.model_copy(
            update={
                "goals": (
                    request.route_plan.goals[0].model_copy(
                        update={
                            "document_answer_purpose": "business_validity",
                        }
                    ),
                ),
            }
        )
        with pytest.raises(ValueError, match="GOAL_FULLTEXT_CONTENT_PURPOSE_MISMATCH"):
            request.model_copy(
                update={"route_plan": changed_route}
            )._full_revision_execution_is_bound()
    forged_view = view.model_copy(update={"items": ()})
    with pytest.raises(ValueError):
        build_goal_analysis_request_v4(
            handoff.route,
            handoff.grant,
            status,
            forged_view,
            budget,
            handoff_at=NOW + timedelta(seconds=5),
        )
    forged_items = tuple(
        item.model_copy(
            update={
                "revision_blob_proof": item.revision_blob_proof.model_copy(
                    update={
                        "read_receipt": item.revision_blob_proof.read_receipt.model_copy(
                            update={
                                "result_hash": "f" * 64,
                            }
                        ),
                    }
                ),
            }
        )
        for item in evidence.items
    )
    with pytest.raises(ValueError, match="GOAL_FULLTEXT_EVIDENCE_ITEM_MISMATCH"):
        type(evidence).build(
            **{
                **evidence.model_dump(exclude={"content_hash", "items", "entries", "decisions"}),
                "items": forged_items,
                "entries": evidence.entries,
                "decisions": evidence.decisions,
            }
        )
    unknown = govern_goal_revision_full_text(
        *arguments,
        {
            (identity.kb_id, identity.document_id): None,
        },
        **keywords,
    )
    assert unknown.entries[0].outcome == "refused" and not unknown.items
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_INSUFFICIENT"):
        EvidenceAssembler.build_goal_document_evidence_view_v4(
            handoff.route,
            outcome.compilation,
            outcome.batch,
            handoff.grant,
            unknown,
            built_at=NOW + timedelta(seconds=4),
            scopes=outcome.knowledge_scopes,
        )


@pytest.mark.parametrize(
    "mode",
    [
        "enabled",
        "unknown-date",
        "disabled",
        "analysis-refused",
        "synthesis-summary",
        "synthesis-comparison",
        "synthesis-missing-document",
        "synthesis-incomplete",
        "synthesis-conflict",
        "synthesis-rollback",
        "synthesis-single",
        "synthesis-unknown-date",
        "synthesis-too-large",
        "binary-summary",
        "binary-pdf-comparison",
        "binary-docx-comparison",
        "binary-mixed-comparison",
        "binary-encrypted",
    ],
)
def test_full_revision_chat_uses_original_sse_and_keeps_default_rollback(monkeypatch, mode):
    import app.application.conversation.chat_service as chat_service

    _enable_shared_context(monkeypatch)
    binary = mode.startswith("binary-")
    synthesis = mode.startswith("synthesis-") or binary
    active = synthesis and mode != "synthesis-rollback"
    settings = chat_service.get_settings()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(
                update={
                    "goal_analysis_quality_v1": active,
                    "goal_document_synthesis_v1": active,
                }
            ),
        ),
    )
    raw, name, media = b"# policy\r\ncomplete source\n", "policy.md", "text/markdown"
    extra_raw = b"complete guide " * (5000 if mode == "synthesis-too-large" else 1)
    extra_name, extra_media = "guide.md", media
    if binary:
        from app.tests.test_binary_revision_full_text import pdf_bytes, docx_bytes, DOCX_TYPE

        first_docx = mode == "binary-docx-comparison"
        second_docx = mode != "binary-pdf-comparison"
        raw = docx_bytes() if first_docx else pdf_bytes(table=True)
        if mode == "binary-encrypted":
            raw = pdf_bytes(encrypted=True)
        name = "policy.docx" if first_docx else "policy.pdf"
        media = DOCX_TYPE if first_docx else "application/pdf"
        extra_raw = docx_bytes() if second_docx else pdf_bytes(table=True)
        extra_name = "guide.docx" if second_docx else "guide.pdf"
        extra_media = DOCX_TYPE if second_docx else "application/pdf"
    handoff, runtime, blobs, source, _, access = _case(
        raw,
        name=name,
        media_type=media,
        binary_enabled=binary,
        extra_media_types={"doc-b": extra_media},
        enabled=mode != "disabled",
        extra_documents=(("doc-b", extra_name, extra_raw),)
        if synthesis and mode != "synthesis-single"
        else (),
        output_intent="comparison"
        if synthesis and mode not in {"synthesis-summary", "binary-summary"}
        else "summary",
        synthesis_enabled=active,
    )

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=3)
    )

    def reviewed_date(identity, _ref):
        if mode in {"unknown-date", "synthesis-unknown-date"}:
            return None
        return DocumentBusinessDateReviewV1(
            document_id=identity.document_id,
            revision_id=identity.revision_id,
            content_hash=identity.content_hash,
            effective_date=NOW.date(),
            reviewed_by="reviewer:test",
            reviewed_at=NOW,
        ), "d" * 64

    class Completion:
        provider_id = "test"
        provider_version = "no-network"
        calls = 0

        def complete(self, request):
            self.calls += 1
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if "ANSWER_COVERAGE" in request.prompt:
                assert payload["DOCUMENT_TASK"] in {"summary", "comparison"}
                outcome = (
                    "incomplete"
                    if mode == "synthesis-incomplete"
                    else "conflicting"
                    if mode == "synthesis-conflict"
                    else "complete"
                )
                return json.dumps(
                    {"outcome": outcome, "claim_ids": [c["claim_id"] for c in payload["CLAIMS"]]}
                )
            if request.operation == "knowledge_answer":
                if active:
                    assert payload["DOCUMENT_TASK"] in {"summary", "comparison"}
                    assert "REQUESTED_SUBJECTS" not in payload
                if mode == "analysis-refused":
                    return json.dumps(
                        {"answer_kind": "insufficient", "missing_conditions": [], "claims": []}
                    )
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": f"{name} and {extra_name} require written manager approval."
                                if binary
                                else f"{name} describes complete source; {extra_name} describes complete guide."
                                if active and mode != "synthesis-missing-document"
                                else "complete source",
                                "evidence_ids": [
                                    item["evidence_id"] for item in payload["EVIDENCE"]
                                ]
                                if active and mode != "synthesis-missing-document"
                                else [payload["EVIDENCE"][0]["evidence_id"]],
                                "risk_level": "high",
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            **(
                                {"checks": ["supported"] * len(claim["parts"])}
                                if "parts" in claim
                                else {}
                            ),
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

    completion = Completion()

    class RouteService(_FixedRoutePlanService):
        def __init__(self, result):
            super().__init__(result)
            self.terminated = []

        def terminate_multi_goal_handoff(self, value):
            self.terminated.append(value)

    routing = RouteService(
        RoutePlanningResult(
            status="planned",
            authorization_outcome="full",
            multi_goal_handoff=handoff,
        )
    )
    if active:
        routing.subject_clarification_enabled = True
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=routing,
        goal_orchestration_runtime=runtime,
        goal_document_full_text_enabled=mode != "disabled",
        goal_revision_date_reader=SimpleNamespace(active_date_review_for_identity=reviewed_date),
        goal_catalog_snapshot_service=snapshots,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(
            completion, subject_clarification_v1=active
        ),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(
            completion, subject_clarification_v1=active
        ),
        goal_fact_partial_delivery_enabled=active,
        goal_analysis_budget=AnalysisBudget(
            max_claims=4, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    citations = [event for event in events if isinstance(event, CitationsEvent)]
    assert isinstance(events[-1], DoneEvent) and access.calls == []
    assert routing.terminated == []
    if (
        mode in {"enabled", "synthesis-summary", "synthesis-comparison"}
        or binary
        and mode != "binary-encrypted"
    ):
        assert route.reason == "multi_goal_delivery_v1"
        assert ("written manager approval" if binary else "complete source") in _answer_text(events)
        assert blobs.calls == (2 if active else 1)
        assert len(citations) == 1 and len(citations[0].items) >= (2 if active else 1)
        if binary:
            assert {item.file_id for item in citations[0].items} == {"doc-a", "doc-b"}
            assert (
                any(item.page == 2 for item in citations[0].items)
                or mode == "binary-docx-comparison"
            )
            assert any(item.table_id for item in citations[0].items)
        if active:
            assert extra_name in _answer_text(events) and completion.calls == 3
            assert (
                "文档归纳" if handoff.route.goals[0].output_intent == "summary" else "文档比较"
            ) in _answer_text(events)
            assert f"- {name}" not in _answer_text(events)
    else:
        assert "complete source" not in _answer_text(events)
        assert all(not event.items for event in citations)
        if mode == "binary-encrypted":
            assert blobs.calls == 1 and completion.calls == 0
            assert "已加密" in _answer_text(events)
            return
        assert blobs.calls == (
            0
            if mode in {"disabled", "synthesis-rollback", "synthesis-single"}
            else 2
            if active
            else 1
        )
        if mode in {
            "synthesis-rollback",
            "synthesis-single",
            "synthesis-too-large",
            "synthesis-unknown-date",
        }:
            assert completion.calls == 0
        if mode in {"synthesis-missing-document", "synthesis-incomplete"}:
            assert "尚未覆盖" in _answer_text(events)
        if mode in {"unknown-date", "synthesis-unknown-date"}:
            assert route.reason == "DOCUMENT_BUSINESS_DATE_UNKNOWN"
        if mode == "analysis-refused":
            assert "不足以证明所问主体的该项事实" in _answer_text(events)
            assert route.reason == "GOAL_DELIVERY_NOT_READY"
