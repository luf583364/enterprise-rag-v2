"""Full-revision proof reaches the original knowledge Analysis and Delivery."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.application.goal_analysis_handoff import build_goal_analysis_request_v4
from app.application.goal_delivery_projection import (
    build_goal_delivery_request_v4,
    project_goal_delivery,
    render_goal_delivery_text,
)
from app.application.goal_document_analysis import analyze_goal_documents
from app.application.goal_evidence_status import build_goal_evidence_status_batch
from app.application.knowledge_semantic_analysis import KnowledgeQuestionAnswerStrategy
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
from app.application.route_plan_service import RoutePlanningResult
from app.application.knowledge_semantic_analysis import KnowledgeSemanticEntailmentVerifier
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
async def test_complete_revision_summary_is_verified_without_index_lineage(source_text):
    handoff, runtime, _, source, _, _ = _case(source_text.encode("utf-8"))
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
    evidence = govern_goal_revision_full_text(*arguments, reviewed, **keywords)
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
    assert delivery.outcome == "ready" and len(delivery.citation_catalog) == 1
    assert "complete source" in render_goal_delivery_text(delivery)
    assert delivery.citation_catalog[0] == claim_item.citation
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


@pytest.mark.parametrize("mode", ["enabled", "unknown-date", "disabled", "analysis-refused"])
def test_full_revision_chat_uses_original_sse_and_keeps_default_rollback(monkeypatch, mode):
    import app.application.chat_service as chat_service

    _enable_shared_context(monkeypatch)
    handoff, runtime, blobs, source, _, access = _case(enabled=mode != "disabled")

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)
    snapshots = AuthorizedKnowledgeBaseSnapshotService(
        source, clock=lambda: NOW + timedelta(seconds=3)
    )

    def reviewed_date(identity, _ref):
        if mode == "unknown-date":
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

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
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
                                "text": "complete source",
                                "evidence_ids": [payload["EVIDENCE"][0]["evidence_id"]],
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
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=routing,
        goal_orchestration_runtime=runtime,
        goal_document_full_text_enabled=mode != "disabled",
        goal_revision_date_reader=SimpleNamespace(active_date_review_for_identity=reviewed_date),
        goal_catalog_snapshot_service=snapshots,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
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
    if mode == "enabled":
        assert route.reason == "multi_goal_delivery_v1"
        assert "complete source" in _answer_text(events) and blobs.calls == 1
        assert len(citations) == 1 and len(citations[0].items) == 1
    else:
        assert "complete source" not in _answer_text(events)
        assert all(not event.items for event in citations)
        assert blobs.calls == (0 if mode == "disabled" else 1)
        if mode == "unknown-date":
            assert route.reason == "DOCUMENT_BUSINESS_DATE_UNKNOWN"
        if mode == "analysis-refused":
            assert "不足以证明所问主体的该项事实" in _answer_text(events)
            assert route.reason == "GOAL_DELIVERY_NOT_READY"
