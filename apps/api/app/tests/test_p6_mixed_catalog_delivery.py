import json
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_result import Freshness
from app.domain.evidence.goal_admission_context import GoalDocumentAdmissionContextV1
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, RouteEvent
from app.tests.test_route_plan_cutover import _answer_text, _collect, _enable_shared_context
from app.tests.test_multi_goal_runtime_handoff import (
    NOW,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _handoff_runtime,
)


@pytest.mark.parametrize("known", [True, False])
def test_catalog_and_verified_fact_share_delivery_without_borrowing_citations(
    tmp_path, monkeypatch, known
):
    import app.application.conversation.chat_service as chat_service

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path, catalog_first=True)
    topics = SimpleNamespace(active_topic_review_for_identity=lambda _identity, _ref: None)
    runtime._executor._goal_tools["knowledge_catalog"]._topic_review_reader = topics

    class Clock(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class KnownRuntime:
        async def execute_goal_handoff(self, *args, **kwargs):
            outcome = await runtime.execute_goal_handoff(*args, **kwargs)
            if not known:
                return outcome
            context = outcome.admission_context
            context = GoalDocumentAdmissionContextV1.build(
                **{
                    **context.model_dump(exclude={"content_hash", "items"}),
                    "runtime_ref": context.runtime_ref,
                    "items": tuple(
                        item.model_copy(
                            update={
                                "freshness": Freshness(status="known", data_as_of=NOW),
                            }
                        )
                        for item in context.items
                    ),
                }
            )
            return replace(outcome, admission_context=context)

        def release(self, request_id):
            runtime.release(request_id)

    class Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                evidence_id = payload["EVIDENCE"][0]["evidence_id"]
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "governed excerpt",
                                "evidence_ids": [evidence_id],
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

    monkeypatch.setattr(chat_service, "datetime", Clock)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    completion = Completion()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=KnownRuntime(),
        goal_catalog_snapshot_service=runtime._executor._goal_tools["knowledge_catalog"]._snapshots,
        goal_catalog_topic_reader=topics,
        goal_document_catalog_enabled=True,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=1024, max_duration_ms=10_000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    if known:
        assert (
            next(event for event in events if isinstance(event, RouteEvent)).reason
            == "multi_goal_delivery_v1"
        )
        assert answer.index("1. ") < answer.index("2. ")
        assert "差旅制度" in answer and answer.count("governed excerpt") == 1
        assert len(citations.items) == 1 and citations.items[0].file_id == "doc-b"
    else:
        assert "governed excerpt" not in answer and "差旅制度" not in answer
        assert not citations.items
    assert len(retrieval.calls) == 1 and not runtime._goal_replay


def test_catalog_names_escape_html_and_markdown():
    from app.domain.agent_run.goal_catalog_delivery import _safe_markdown

    assert "<" not in _safe_markdown("<img src=x> [link](x)")
    assert "\\[link\\]" in _safe_markdown("[link](x)")
