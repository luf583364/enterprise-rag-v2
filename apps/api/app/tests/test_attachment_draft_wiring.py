import asyncio
from types import SimpleNamespace

import pytest

from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.schemas.chat import ChatRequest
from app.tests.test_attachment_draft_strategy import draft
from app.tests.test_attachment_full_text_primary_runtime import (
    _runtime,
    _store,
    _route_and_grant,
    _envelope,
    _packet,
)
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _planned_proceed,
    _env,
    _FixedRoutePlanService,
    _ExplodingAdapter,
    _ForbiddenTool,
    _collect,
    _answer_text,
)


@pytest.mark.parametrize("dispatcher", [False, True])
def test_chat_passes_draft_to_selected_full_text_profile(monkeypatch, dispatcher):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True, sales_logistics_analytics_v1=False
            )
        ),
    )
    base = _planned_proceed()
    goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_full_text_analysis"}
    )
    planned = base.model_copy(update={"plan": base.plan.model_copy(update={"goals": (goal,)})})
    candidate = draft()
    calls = []
    route_calls = []

    def review_consumer(value):
        return None

    class Routing(_FixedRoutePlanService):
        def plan(self, **kwargs):
            route_calls.append(kwargs)
            return super().plan(**kwargs)

    class Profile:
        async def run(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"), compatibility_text="verified result"
            )

    class Dispatcher:
        async def dispatch(self, *, route_plan, run_profile):
            return await run_profile(Profile())

    events = _collect(
        ChatRequest(message="分析附件", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=Routing(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        attachment_full_text_primary=Profile(),
        attachment_primary_dispatcher=Dispatcher() if dispatcher else None,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        delivery_view_consumer=lambda value: None,
        attachment_capability=True,
        attachment_analysis_draft=candidate,
        attachment_draft_review_consumer=review_consumer,
    )
    assert len(calls) == 1 and calls[0]["analysis_draft"] is candidate
    assert calls[0]["attachment_draft_review_consumer"] is review_consumer
    assert route_calls[0]["attachment_capability"] is True
    assert route_calls[0]["attachment_candidate_verification"] is True
    assert _answer_text(events) == "verified result"


def test_draft_cannot_enter_targeted_profile(monkeypatch):
    _enable_shared_context(monkeypatch)
    base = _planned_proceed()
    goal = base.plan.goals[0].model_copy(
        update={"goal_type": "knowledge.attachment_targeted_question"}
    )
    planned = base.model_copy(update={"plan": base.plan.model_copy(update={"goals": (goal,)})})
    events = _collect(
        ChatRequest(message="分析附件", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(planned),
        legacy_execution_intent_adapter=_ExplodingAdapter(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        attachment_capability=True,
        attachment_analysis_draft=draft(),
    )
    assert any("ATTACHMENT_DRAFT_FULL_TEXT_ROUTE_REQUIRED" in str(e) for e in events)


def test_full_text_runtime_passes_request_local_strategy_after_evidence(tmp_path):
    candidate = draft()
    calls = []

    class Analysis(AttachmentFullTextAnalysisCoordinator):
        def analyze(self, request, *, produced_at, strategy=None):
            assert isinstance(strategy, AttachmentDraftStrategy)
            assert strategy.draft is candidate
            assert request.evidence.items
            calls.append(request)
            # This transport test leaves candidate semantics to test_attachment_draft_strategy.
            return super().analyze(request, produced_at=produced_at)

    route, grant = _route_and_grant()
    result = asyncio.run(
        _runtime(_store(tmp_path), analysis=Analysis()).run(
            query_envelope=_envelope(),
            context_packet=_packet(),
            route_plan=route,
            grant=grant,
            analysis_draft=candidate,
        )
    )
    assert len(calls) == 1
    assert result.outcome in {"delivered", "delivered_with_limitations"}
