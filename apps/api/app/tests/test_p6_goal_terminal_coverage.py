"""Failure delivery still gives every original requirement a safe terminal state."""

import logging
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_knowledge_revision_full_text import _case
from app.tests.test_route_plan_cutover import (
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


@pytest.mark.parametrize("fault", ["business_date", "analysis_budget", "provider"])
def test_fulltext_stage_failure_keeps_both_requirements_without_facts_or_citations(
    monkeypatch, caplog, fault
):
    _enable_shared_context(monkeypatch)
    handoff, runtime, blobs, _, _, _ = _case(
        include_answer_goal=True, other_output_intent="summary"
    )
    secret = "provider-private-raw-response-do-not-log"

    def reviewed_date(identity, _ref):
        if fault == "provider":
            raise RuntimeError(secret)
        if fault == "business_date":
            return None
        return (
            DocumentBusinessDateReviewV1(
                document_id=identity.document_id,
                revision_id=identity.revision_id,
                content_hash=identity.content_hash,
                effective_date=NOW.date(),
                reviewed_by="reviewer:test",
                reviewed_at=NOW,
            ),
            "d" * 64,
        )

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class RouteService(_FixedRoutePlanService):
        def terminate_multi_goal_handoff(self, _handoff):
            return None

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", Clock)
    with caplog.at_level(logging.ERROR, logger="app.application.conversation.chat_service"):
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
            goal_orchestration_runtime=runtime,
            goal_document_full_text_enabled=True,
            goal_catalog_snapshot_service=runtime._executor._goal_tools[
                "knowledge_document_full_text"
            ]._snapshots,
            goal_revision_date_reader=SimpleNamespace(
                active_date_review_for_identity=reviewed_date
            ),
            goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
            goal_analysis_budget=None
            if fault == "analysis_budget"
            else AnalysisBudget(
                max_claims=8, max_comparison_cells=8, max_output_tokens=1024, max_duration_ms=10_000
            ),
            goal_knowledge_strategy=_ForbiddenTool(),
            goal_knowledge_verifier=_ForbiddenTool(),
            answer_service=_ForbiddenTool(),
            db_service=_ForbiddenTool(),
        )
    answer = _answer_text(events)
    assert len(handoff.route.goals) == 2 and blobs.calls == 2
    assert all(f"{goal.ordinal}." in answer for goal in handoff.route.goals)
    assert "complete source" not in answer and secret not in answer
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert isinstance(events[-1], DoneEvent)
    if fault == "provider":
        assert secret not in caplog.text
