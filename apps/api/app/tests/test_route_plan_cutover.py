from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from app.application.answer_service import AnswerResult
from app.application.chat_service import run_chat_stream
from app.application.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
    LegacyExecutionIntentDenied,
)
from app.application.route_plan_service import RoutePlanService
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, RetrievalEvent, RouteEvent
from app.tests.test_route_plan_shadow import (
    NOW,
    _FakeGoalRouting,
    _clarification,
    _clarify,
    _env,
    _packet,
    _proceed,
    _validator,
)


class _FixedRoutePlanService:
    def __init__(self, result) -> None:
        self.result = result

    def plan(self, **_kwargs):
        return self.result


class _FailingRoutePlanService:
    def plan(self, **_kwargs):
        raise RuntimeError("shadow unavailable")


class _FailingComparator:
    def compare(self, **_kwargs):
        raise RuntimeError("comparison store unavailable")


class _AnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerResult:
        self.queries.append(query)
        return AnswerResult(
            answer="governed answer",
            evidence=EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="approved evidence",
                        score=0.9,
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id="file-1",
                        source_span="page:1",
                    )
                ],
            ),
            refused=False,
        )


class _ForbiddenTool:
    def answer(self, *_args, **_kwargs):
        raise AssertionError("answer tool must not run")

    def query(self, *_args, **_kwargs):
        raise AssertionError("database tool must not run")

    def stream(self, *_args, **_kwargs):
        raise AssertionError("business tool must not run")


def test_adapter_requires_a_current_matching_grant() -> None:
    result = _planned_proceed()
    adapter = LegacyExecutionIntentAdapter(_validator(), clock=lambda: NOW)

    intent = adapter.adapt(plan=result.plan, grant=result.grant)

    assert intent.route == "doc"
    assert intent.grant_id == result.grant.grant_id
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_MISMATCH"):
        adapter.adapt(
            plan=result.plan,
            grant=result.grant.model_copy(update={"grant_id": "other-grant"}),
        )
    expired = LegacyExecutionIntentAdapter(
        _validator(),
        clock=lambda: NOW + timedelta(minutes=10),
    )
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_EXPIRED"):
        expired.adapt(plan=result.plan, grant=result.grant)


def test_main_cutover_uses_route_plan_execution_intent(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    result = _planned_proceed()
    answers = _AnswerService()

    events = _collect(
        ChatRequest(message="ordinary wording without router keywords", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=answers,
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    answer = "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
    assert route.route == "doc"
    assert "ROUTE_PLAN_EXECUTION_ADAPTED" in route.reason
    assert answer.endswith("governed answer")
    assert answers.queries == ["ordinary wording without router keywords"]


def test_clarification_stops_before_any_data_tool(monkeypatch, tmp_path) -> None:
    _enable_shared_context(monkeypatch)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_clarify()),
        validator=_validator(),
        clarification=_clarification(tmp_path),
        pending_enabled=True,
        clock=lambda: NOW,
    )
    result = service.plan(packet=_packet("analyse sales", "request-1"), envelope=_env("request-1"))
    forbidden = _ForbiddenTool()

    events = _collect(
        ChatRequest(message="analyse sales", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    retrieval = next(event for event in events if isinstance(event, RetrievalEvent))
    assert route.flags["route_plan_disposition"] == "clarify"
    assert route.flags["execution_skipped"] is True
    assert retrieval.planner == "route_plan_guard"
    assert retrieval.table_fact_hits == retrieval.vector_hits == 0


def test_shadow_and_comparison_failures_leave_legacy_answer_unchanged(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    request = ChatRequest(message="hello", kb_id="kb-1")
    baseline = _collect(request, query_envelope=_env("request-1"))
    shadow = _collect(
        request,
        query_envelope=_env("request-1"),
        route_plan_service=_FailingRoutePlanService(),
        route_plan_shadow_compare=_FailingComparator(),
    )

    assert _route_label(shadow) == _route_label(baseline)
    assert _answer_text(shadow) == _answer_text(baseline)


def _planned_proceed():
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))


def _enable_shared_context(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.application.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )


def _collect(request: ChatRequest, **kwargs) -> list:
    async def _run():
        return [event async for event in run_chat_stream(request, **kwargs)]

    return asyncio.run(_run())


def _route_label(events: list) -> str:
    return next(event.route for event in events if isinstance(event, RouteEvent))


def _answer_text(events: list) -> str:
    return "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
