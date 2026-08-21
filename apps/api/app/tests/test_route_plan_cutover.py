from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.application.answer_service import AnswerResult
from app.application.chat_service import run_chat_stream
from app.application.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
    LegacyExecutionIntentDenied,
)
from app.application.route_plan_service import RoutePlanService
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.observability.badcase import BadCaseStore
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    DoneEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)
from app.tests.test_route_plan_fixtures import (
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


class _ExplodingAdapter:
    def adapt(self, **_kwargs):
        raise RuntimeError("adapter unavailable")


class _DenyingAdapter:
    def adapt(self, **_kwargs):
        raise LegacyExecutionIntentDenied("SCOPE_GRANT_ACTOR_MISMATCH")


class _CaptureSink:
    def __init__(self) -> None:
        self.spans = []
        self.queries = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_audit(self, _record) -> None:
        return None


class _AnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.periods: list[tuple[date | None, date | None]] = []

    def answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> AnswerResult:
        self.queries.append(query)
        self.periods.append((period_start, period_end))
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


class _PrimaryRuntime:
    def run(self, _observation, **_kwargs):
        return SimpleNamespace(
            view_model=SimpleNamespace(status="ready"),
            compatibility_text="governed answer",
            citations=(),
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

    intent = adapter.adapt(plan=result.plan, grant=result.grant, envelope=_env("request-1"))

    assert intent.route == "doc"
    assert intent.grant_id == result.grant.grant_id
    assert intent.request_id == intent.trace_id == "request-1"
    assert intent.actor_id == "actor-1"
    assert intent.workspace == "knowledge"
    assert intent.release_id == "release-1"
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_MISSING"):
        adapter.adapt(
            plan=result.plan,
            grant=None,
            envelope=_env("request-1"),
        )
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_MISMATCH"):
        adapter.adapt(
            plan=result.plan,
            grant=result.grant.model_copy(update={"grant_id": "other-grant"}),
            envelope=_env("request-1"),
        )
    expired = LegacyExecutionIntentAdapter(
        _validator(),
        clock=lambda: NOW + timedelta(minutes=10),
    )
    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_EXPIRED"):
        expired.adapt(
            plan=result.plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )
    rejected = _planned_reject()
    with pytest.raises(LegacyExecutionIntentDenied, match="ROUTE_PLAN_NOT_EXECUTABLE"):
        adapter.adapt(
            plan=rejected.plan,
            grant=rejected.grant,
            envelope=_env("request-1"),
        )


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
        document_rag_primary_runtime=_PrimaryRuntime(),
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert route.route == "doc"
    assert "ROUTE_PLAN_EXECUTION_ADAPTED" in route.reason
    assert answer.endswith("governed answer")
    assert answers.queries == ["ordinary wording without router keywords"]


def test_main_cutover_passes_route_plan_time_scope_to_knowledge_answer(
    monkeypatch,
) -> None:
    _enable_shared_context(monkeypatch)
    result = _planned_proceed()
    time_scope = "2026-07-22/2026-07-22"
    goal = result.plan.goals[0]
    requirement = goal.evidence_requirements[0].model_copy(update={"time_scope": time_scope})
    plan = result.plan.model_copy(
        update={
            "goals": (goal.model_copy(update={"evidence_requirements": (requirement,)}),),
            "scope": result.plan.scope.model_copy(
                update={
                    "scope_intent": result.plan.scope.scope_intent.model_copy(
                        update={"time_scope": time_scope}
                    )
                }
            ),
        }
    )
    answers = _AnswerService()

    _collect(
        ChatRequest(message="昨天的知识总结", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result.model_copy(update={"plan": plan})),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=answers,
    )

    assert answers.periods == [(date(2026, 7, 22), date(2026, 7, 22))]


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
    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert route.flags["route_plan_disposition"] == "clarify"
    assert route.flags["execution_skipped"] is True
    assert retrieval.planner == "route_plan_guard"
    assert retrieval.table_fact_hits == retrieval.vector_hits == 0
    assert route.clarification is not None
    assert route.clarification.pending_route_state_id == "pending-1"
    assert len(route.clarification.resume_token) >= 24
    assert route.clarification.expires_at.tzinfo is not None
    serialized_expiry = route.model_dump(mode="json")["clarification"]["expires_at"]
    assert serialized_expiry.endswith(("Z", "+00:00"))


def test_rejection_stops_before_any_data_tool_with_complete_terminal_sse(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_reject()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )
    result = service.plan(
        packet=_packet("restricted request", "request-1"),
        envelope=_env("request-1"),
    )
    forbidden = _ForbiddenTool()

    sink = _CaptureSink()
    badcases = BadCaseStore()
    events = _collect(
        ChatRequest(message="restricted request", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
        observability_sink=sink,
        badcase_store=badcases,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    route = events[1]
    retrieval = events[2]
    assert route.flags["route_plan_disposition"] == "reject"
    assert route.flags["execution_skipped"] is True
    assert retrieval.table_fact_hits == retrieval.vector_hits == 0
    assert len(sink.queries) == 1
    terminal = sink.queries[0]
    assert terminal.disposition == "reject"
    assert terminal.terminal_stage == "authorization"
    assert terminal.authorization_outcome == "denied"
    assert terminal.execution_invoked is False
    assert terminal.retrieval_invoked is False
    # Ordinary policy denial is observable, but not an automatic Bad Case.
    assert badcases.list() == []


def test_unsupported_projects_to_non_retryable_capability_rejection() -> None:
    routed = _clarify().model_copy(
        update={
            "status": "reject",
            "handling_action": "unsupported",
            "reason_codes": ("CAPABILITY_NOT_AVAILABLE",),
            "missing_requirements": (),
        }
    )
    result = RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("unsupported request", "request-1"), envelope=_env("request-1"))

    assert result.plan is not None
    assert result.plan.disposition == "reject"
    assert result.plan.rejection is not None
    assert result.plan.rejection.rejection_code == "CAPABILITY_NOT_AVAILABLE"
    assert result.plan.rejection.safe_message_key == "route.capability.not_available"
    assert result.plan.rejection.retryable is False


@pytest.mark.parametrize("adapter", [_DenyingAdapter(), _ExplodingAdapter()])
def test_adapter_failure_is_terminal_and_never_falls_back_to_the_old_router(
    monkeypatch, adapter
) -> None:
    _enable_shared_context(monkeypatch)
    forbidden = _ForbiddenTool()

    events = _collect(
        ChatRequest(message="ordinary wording", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(_planned_proceed()),
        legacy_execution_intent_adapter=adapter,
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert events[1].flags["route_plan_disposition"] == "reject"
    assert events[1].flags["execution_skipped"] is True


def test_main_route_plan_build_failure_is_terminal_without_legacy_execution(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    forbidden = _ForbiddenTool()

    sink = _CaptureSink()
    badcases = BadCaseStore()
    events = _collect(
        ChatRequest(message="ordinary wording", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FailingRoutePlanService(),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=forbidden,
        db_service=forbidden,
        business_service=forbidden,
        observability_sink=sink,
        badcase_store=badcases,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert events[1].reason == "ROUTE_PLAN_BUILD_FAILED"
    assert len(sink.queries) == 1
    assert sink.queries[0].terminal_stage == "routing"
    assert sink.queries[0].reason_codes == [
        "ROUTE_PLAN_BUILD_FAILED",
        "ROUTE_PLAN_EXCEPTION_RUNTIMEERROR",
    ]
    captured = badcases.list()
    assert len(captured) == 1
    assert captured[0].label == "governed_route_terminal_failure"
    assert captured[0].metadata["target_module"] == "routing"


def test_main_path_records_route_plan_and_adapter_once_on_the_same_trace(monkeypatch) -> None:
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr("app.application.chat_service._trace_lineage_enabled", lambda: True)
    sink = _CaptureSink()
    service = RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )

    events = _collect(
        ChatRequest(message="governed query", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=service,
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_AnswerService(),
        document_rag_primary_runtime=_PrimaryRuntime(),
        observability_sink=sink,
    )

    assert _route_label(events) == "doc"
    route_plan_spans = [span for span in sink.spans if span.name == "route.plan.created"]
    adapter_spans = [span for span in sink.spans if span.name == "legacy.execution.adapted"]
    assert len(route_plan_spans) == 1
    assert adapter_spans == []
    assert route_plan_spans[0].trace_id == "request-1"


def _planned_proceed():
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(_proceed()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("governed query", "request-1"), envelope=_env("request-1"))


def _planned_reject():
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(_reject()),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("restricted request", "request-1"), envelope=_env("request-1"))


def _reject():
    routed = _proceed()
    denied_grant = routed.grant.model_copy(
        update={
            "authorized_goal_types": (),
            "authorized_capability_ids": (),
            "authorized_source_ids": (),
            "scope_outcome": "denied",
            "limitation_codes": (),
            "denied_reason_codes": ("SCOPE_NOT_AVAILABLE",),
        }
    )
    return routed.model_copy(
        update={
            "status": "reject",
            "grant": denied_grant,
            "reason_codes": ("SCOPE_NOT_AVAILABLE",),
        }
    )


def _enable_shared_context(monkeypatch) -> None:
    monkeypatch.setattr("app.application.chat_service._shared_context_tool_enabled", lambda: True)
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
    return "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
