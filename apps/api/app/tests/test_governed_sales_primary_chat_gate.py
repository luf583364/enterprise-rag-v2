from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.application.conversation.chat_service import run_chat_stream
from app.application.execution.execution_progress import observe_phase
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
    TaskProgressEvent,
)
from app.tests.test_route_plan_fixtures import _env


class _FixedRoutePlanService:
    def __init__(
        self,
        goal_type: str,
        *,
        status: str = "planned",
        disposition: str = "proceed",
    ) -> None:
        self._result = SimpleNamespace(
            status=status,
            multi_goal_handoff=None,
            plan=SimpleNamespace(
                disposition=disposition,
                goals=(SimpleNamespace(goal_type=goal_type),),
                scope=SimpleNamespace(scope_outcome="full"),
                clarification=None,
            ),
            grant=SimpleNamespace(scope_outcome="full"),
            reason_codes=(),
        )

    def plan(self, **_kwargs):
        return self._result


class _BusinessAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def adapt(self, **_kwargs):
        self.calls += 1
        return SimpleNamespace(route="business", role="analyst")


class _CountingBusinessService:
    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, *_args, **_kwargs):
        self.calls += 1
        if False:  # pragma: no cover - keep this an async iterator without SSE noise
            yield None


class _AnalyticsPrimary:
    def __init__(self, *, error=None) -> None:
        self.calls = 0
        self.error = error
        self.answer = SimpleNamespace(
            schema_version="answer-view-model.v2",
            status="ready",
            blocks=(),
        )

    async def run(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        observe_phase("request-1", "execution")
        observe_phase("request-1", "analysis")
        if self.error is not None:
            raise self.error
        return self.answer


class _CaptureSink:
    def __init__(self) -> None:
        self.queries = []

    def record_query(self, record) -> None:
        self.queries.append(record)

    def record_span(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None


def test_flag_off_preserves_the_legacy_business_path(monkeypatch) -> None:
    _configure(monkeypatch, enabled=False)
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
    )

    assert events == []
    assert service.calls == 1


def test_flag_on_refuses_when_the_governed_primary_runner_is_not_configured(
    monkeypatch,
) -> None:
    _configure(monkeypatch, enabled=True)
    service = _CountingBusinessService()
    sink = _CaptureSink()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
        observability_sink=sink,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        RouteEvent,
        RetrievalEvent,
        AnswerDeltaEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert service.calls == 0
    assert events[1].reason == "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"
    assert events[1].flags["execution_skipped"] is True
    assert events[2].planner == "route_plan_guard"
    assert "不会回退到旧数据画像" in events[3].content
    assert len(sink.queries) == 1
    assert sink.queries[0].terminal_stage == "execution"
    assert sink.queries[0].reason_codes == [
        "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED",
        "GOVERNED_SALES_LEGACY_FALLBACK_BLOCKED",
    ]


def test_flag_on_runs_the_governed_primary_without_legacy_fallback(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    legacy = _CountingBusinessService()
    primary = _AnalyticsPrimary()
    adapter = _BusinessAdapter()
    accepted = []

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=legacy,
        governed_analytics_chat_primary=primary,
        delivery_view_consumer=accepted.append,
        legacy_execution_intent_adapter=adapter,
    )

    assert [type(event) for event in events] == [
        StartEvent,
        ContextEvent,
        RouteEvent,
        CitationsEvent,
        DoneEvent,
    ]
    assert events[1].standalone_query == "governed business request"
    assert events[2].route == "db"
    assert events[3].items == []
    assert legacy.calls == 0
    assert primary.calls == 1
    assert adapter.calls == 0
    assert accepted == [primary.answer]


def test_verified_summary_streams_losslessly_before_done(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    primary = _AnalyticsPrimary()
    text = "先看整体：已验证范围内的销售额。\n\n" * 12
    primary.answer.blocks = (SimpleNamespace(kind="summary", body=text),)
    accepted = []
    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=_CountingBusinessService(),
        governed_analytics_chat_primary=primary,
        delivery_view_consumer=accepted.append,
    )
    chunks = [event.content for event in events if isinstance(event, AnswerDeltaEvent)]
    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert accepted == [primary.answer]
    assert isinstance(events[-1], DoneEvent)


def test_flag_on_routes_period_comparison_through_the_same_primary(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    legacy = _CountingBusinessService()
    primary = _AnalyticsPrimary()

    events = _collect(
        goal_type="business.comparison",
        business_service=legacy,
        governed_analytics_chat_primary=primary,
        delivery_view_consumer=lambda _answer: None,
    )

    assert any(isinstance(event, DoneEvent) for event in events)
    assert legacy.calls == 0
    assert primary.calls == 1


def test_flag_on_streams_monotonic_progress_for_the_governed_primary(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True, progress_enabled=True)
    primary = _AnalyticsPrimary()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=_CountingBusinessService(),
        governed_analytics_chat_primary=primary,
        delivery_view_consumer=lambda _answer: None,
        execution_progress=True,
    )

    progress = [event.progress for event in events if isinstance(event, TaskProgressEvent)]
    assert progress
    assert progress[0].phase == "planning"
    assert progress[-1].status == "completed"
    sequences = [item.sequence for item in progress]
    assert sequences == sorted(set(sequences))
    phase_order = {
        name: index
        for index, name in enumerate(("planning", "execution", "evidence", "analysis", "delivery"))
    }
    assert [phase_order[item.phase] for item in progress] == sorted(
        phase_order[item.phase] for item in progress
    )
    assert [type(item) for item in events].count(StartEvent) == 1
    assert isinstance(events[-1], DoneEvent)


def test_primary_failure_is_terminal_and_never_falls_back(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    legacy = _CountingBusinessService()
    error = RuntimeError("provider secret")
    error.code = "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH"
    primary = _AnalyticsPrimary(error=error)

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=legacy,
        governed_analytics_chat_primary=primary,
        delivery_view_consumer=lambda _answer: None,
    )

    assert legacy.calls == 0
    assert events[1].reason == "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH"
    assert "provider secret" not in "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )


def test_goal_analytics_preserves_public_failures_and_filters_unregistered_errors():
    from app.application.delivery.goal_delivery_projection import LF_ANALYTICS_FAILURE_MESSAGES
    from app.application.evidence.goal_evidence_status import _status_for_goal
    from app.domain.db.catalog import LF_ANALYTICS_EXECUTION_FAILURE_CODES

    goal = SimpleNamespace(goal_type="business.descriptive_analysis")
    for code in LF_ANALYTICS_EXECUTION_FAILURE_CODES | {"private driver error"}:
        result = SimpleNamespace(
            status="failed", capability_id="descriptive_analytics", error_code=code
        )
        _, public_code = _status_for_goal(goal, "scheduled", result, None, ())
        if code in LF_ANALYTICS_EXECUTION_FAILURE_CODES:
            assert public_code == code and LF_ANALYTICS_FAILURE_MESSAGES[code]
        else:
            assert public_code == "GOAL_EXECUTION_FAILED"


@pytest.mark.parametrize("goal_type", ["business.descriptive_analysis", "business.comparison"])
@pytest.mark.parametrize("progress_enabled", [False, True])
def test_primary_failure_delivers_its_reason_and_done_through_the_real_sse_boundary(
    monkeypatch,
    goal_type,
    progress_enabled,
) -> None:
    from app.application.delivery.sse import _with_initial_start

    _configure(monkeypatch, enabled=True, progress_enabled=progress_enabled)
    legacy = _CountingBusinessService()
    error = RuntimeError("provider secret")
    error.code = "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH"
    events = _collect(
        goal_type=goal_type,
        business_service=legacy,
        governed_analytics_chat_primary=_AnalyticsPrimary(error=error),
        delivery_view_consumer=lambda _answer: None,
        execution_progress=True,
    )

    async def wire():
        async def source():
            for event in events:
                yield event

        return [event async for event in _with_initial_start(source(), events[0])]

    delivered = asyncio.run(wire())
    assert sum(isinstance(event, StartEvent) for event in delivered) == 1
    assert isinstance(delivered[-1], DoneEvent)
    assert next(event for event in delivered if isinstance(event, RouteEvent)).reason == error.code
    assert "业务表结构与已发布的版本不一致" in "".join(
        event.content for event in delivered if isinstance(event, AnswerDeltaEvent)
    )
    assert legacy.calls == 0


def test_primary_validation_failure_explains_the_contract_error_without_leaking_input(monkeypatch):
    _configure(monkeypatch, enabled=True, progress_enabled=True)
    error = ValidationError.from_exception_data(
        "ExecutionInput",
        [
            {
                "type": "value_error",
                "loc": ("query_envelope_ref",),
                "input": "private-input",
                "ctx": {"error": ValueError("private-provider-details")},
            }
        ],
    )
    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=_CountingBusinessService(),
        governed_analytics_chat_primary=_AnalyticsPrimary(error=error),
        delivery_view_consumer=lambda _answer: None,
        execution_progress=True,
    )
    assert (
        next(event for event in events if isinstance(event, RouteEvent)).reason
        == "GOVERNED_ANALYTICS_CONTRACT_INVALID"
    )
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert "接口一致性校验" in answer and "授权绑定" in answer
    assert "private-" not in answer
    assert isinstance(events[-1], DoneEvent)


def test_flag_on_does_not_intercept_a_non_target_business_goal(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.order.lookup",
        business_service=service,
    )

    assert events == []
    assert service.calls == 1


def test_flag_on_preserves_route_plan_clarification(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
        route_plan_status="planned",
        route_plan_disposition="clarify",
    )

    assert service.calls == 0
    assert events[1].reason == "ROUTE_PLAN_CLARIFY"
    assert events[1].flags["route_plan_disposition"] == "clarify"
    assert events[1].reason != "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"


def test_flag_on_preserves_route_plan_rejection(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
        route_plan_status="planned",
        route_plan_disposition="reject",
    )

    assert service.calls == 0
    assert events[1].reason == "ROUTE_PLAN_REJECT"
    assert events[1].flags["route_plan_disposition"] == "reject"
    assert events[1].reason != "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"


def test_flag_on_without_a_route_plan_fails_closed(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    service = _CountingBusinessService()

    events = _collect_without_route_plan(business_service=service)

    assert service.calls == 0
    assert events[1].reason == "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"
    assert events[1].flags["execution_skipped"] is True


def test_unreadable_flag_with_a_target_plan_fails_closed(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)

    def _settings_failure():
        raise RuntimeError("configuration unavailable")

    monkeypatch.setattr("app.application.conversation.chat_service.get_settings", _settings_failure)
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
    )

    assert service.calls == 0
    assert events[1].reason == "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"
    assert events[1].flags["execution_skipped"] is True


def test_missing_flag_attribute_is_not_treated_as_explicitly_disabled(monkeypatch) -> None:
    _configure(monkeypatch, enabled=True)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace()),
    )
    service = _CountingBusinessService()

    events = _collect(
        goal_type="business.descriptive_analysis",
        business_service=service,
    )

    assert service.calls == 0
    assert events[1].reason == "GOVERNED_SALES_PRIMARY_NOT_CONFIGURED"


def _configure(monkeypatch, *, enabled: bool, progress_enabled: bool = False) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                sales_logistics_analytics_v1=enabled,
                execution_progress_sse_v1=progress_enabled,
            )
        ),
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )


def _collect(
    *,
    goal_type: str,
    business_service,
    observability_sink=None,
    governed_analytics_chat_primary=None,
    delivery_view_consumer=None,
    legacy_execution_intent_adapter=None,
    route_plan_status: str = "planned",
    route_plan_disposition: str = "proceed",
    execution_progress: bool = False,
) -> list:
    async def _run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="governed business request",
                    workspace_mode="business",
                    execution_progress_version=(
                        "execution-task-progress.v2" if execution_progress else None
                    ),
                ),
                query_envelope=_env("request-1"),
                route_plan_service=_FixedRoutePlanService(
                    goal_type,
                    status=route_plan_status,
                    disposition=route_plan_disposition,
                ),
                legacy_execution_intent_adapter=(
                    legacy_execution_intent_adapter or _BusinessAdapter()
                ),
                business_service=business_service,
                observability_sink=observability_sink,
                governed_analytics_chat_primary=governed_analytics_chat_primary,
                delivery_view_consumer=delivery_view_consumer,
            )
        ]

    return asyncio.run(_run())


def _collect_without_route_plan(*, business_service) -> list:
    async def _run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="governed business request", workspace_mode="business"),
                business_service=business_service,
            )
        ]

    return asyncio.run(_run())
