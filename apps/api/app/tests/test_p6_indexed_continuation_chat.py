"""Formal SSE consumes real issuer/executor/receipt proofs; adjacent stores are fakes."""

import json
from datetime import datetime, timedelta
from functools import partial
from types import SimpleNamespace
from dataclasses import replace

import anyio
import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.application.orchestration.orchestration_runtime import GoalExecutionOutcomeV1
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.evidence.normalizers import default_normalizer_registry
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, RouteEvent
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_goal_continuation_admission_v4 import _continued_case
from app.tests.test_route_plan_cutover import (
    _CaptureSink,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


class _Completion:
    provider_id = "test"
    provider_version = "no-network"

    def complete(self, request):
        payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
        if request.operation == "knowledge_answer":
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": "governed excerpt",
                            "evidence_ids": [item["evidence_id"]],
                            "risk_level": "high",
                        }
                        for item in payload["EVIDENCE"]
                    ],
                }
            )
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": item["claim_id"],
                        "outcome": "supported",
                        "relevance": "answers_question",
                        "evidence_ids": item["evidence_ids"],
                    }
                    for item in payload["CLAIMS"]
                ]
            }
        )


@pytest.mark.parametrize("known,failed", [(True, False), (True, True), (False, False)])
def test_chat_indexed_v2_continuation_uses_current_proof_and_keeps_goal_citations_separate(
    tmp_path,
    monkeypatch,
    known,
    failed,
):
    _enable_shared_context(monkeypatch)
    handoff, current, batch, context, scopes, checkpoint, reader, access = anyio.run(
        partial(
            _continued_case,
            tmp_path,
            monkeypatch,
            known=known,
            failed=failed,
        )
    )
    # The adjacent runtime boundary returns the original scheduler's sealed
    # output without copying rows, hashes, retrieval times or verifier receipts.
    outcome = GoalExecutionOutcomeV1(
        current.compilation,
        batch,
        knowledge_scopes=scopes,
        continuation_checkpoint=checkpoint,
        admission_context=context,
    )
    chain = SimpleNamespace(
        original_request_id=checkpoint.original_request_id,
        session_id=checkpoint.conversation_session_id,
    )
    handoff = replace(handoff, previous_pending_state=chain)

    class Runtime:
        async def execute_goal_handoff(self, received, **_options):
            assert received == handoff
            return outcome

        def release(self, _request_id):
            return None

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    class FixtureDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=3)

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", FixtureDateTime)
    completion = _Completion()
    query_sink = _CaptureSink()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=RouteService(
            RoutePlanningResult(
                status="planned",
                authorization_outcome="full",
                multi_goal_handoff=handoff,
            )
        ),
        goal_orchestration_runtime=Runtime(),
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=1024, max_duration_ms=10_000
        ),
        goal_business_date_reader=reader,
        goal_business_date_review_enabled=True,
        observability_sink=query_sink,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    assert len(query_sink.queries) == 1
    assert query_sink.queries[0].standalone_query == query_sink.queries[0].answer_preview == ""
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert len(access.calls) == 2 and batch.used_calls == (1 if failed else 0)
    if not known:
        assert not citations.items and "governed excerpt" not in answer
        assert route.reason == "GOAL_EVIDENCE_INSUFFICIENT"
        return
    assert "governed excerpt" in answer and "〔1〕" in answer
    assert route.reason == "multi_goal_delivery_v1"
    assert len(citations.items) == (1 if failed else 2)
    assert citations.items[0].file_id == "doc-a"
    if failed:
        assert "〔2〕" not in answer and "doc-b" not in answer
    else:
        assert citations.items[1].file_id == "doc-b" and "〔2〕" in answer
