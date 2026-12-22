"""Cancellation and uncertainty retain their reasons beside an independent order."""

import pytest
from datetime import datetime

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.understanding import retain_unregistered_requirements
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent
from app.tests import test_goal_database_query_access as fixture
from app.tests.test_route_plan_cutover import (
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


@pytest.mark.parametrize("enabled", [True, False])
def test_chat_preserves_cancelled_and_uncertain_unmapped_reasons(monkeypatch, enabled):
    _enable_shared_context(monkeypatch)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixture.NOW if tz is not None else fixture.NOW.replace(tzinfo=None)

    monkeypatch.setattr("app.application.conversation.chat_service.datetime", Clock)
    original_context = fixture._query_context

    def context(_parts):
        candidate, envelope, packet = original_context(
            (
                ("取消导出完整产品清单", "unapproved.product.export"),
                ("另一个需求尚待说明", "unapproved.uncertain.purpose"),
                ("订单 RD0792504250068 详情", "business.order.lookup"),
            )
        )
        candidate = retain_unregistered_requirements(
            candidate,
            registered_goal_types=frozenset(item.goal_type for item in fixture._REGISTRY.goals),
        )
        payload = candidate.model_dump(mode="json")
        for item, reason in zip(
            payload["unmapped_requirements"],
            ("CANCELLED_BY_USER", "SEMANTIC_UNCERTAIN"),
            strict=True,
        ):
            item["safe_reason_code"] = reason
        return type(candidate).model_validate(payload), envelope, packet

    monkeypatch.setattr(fixture, "_query_context", context)
    handoff, _, tool, _, sink, _ = fixture._case(enabled=enabled)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            (), goal_tools=(tool,), goal_execution_enabled=True, clock=lambda: fixture.NOW
        ),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(fixture._REGISTRY),
            clock=lambda: fixture.NOW,
            multi_goal_order_lookup_enabled=enabled,
        ),
        goal_validator=MultiGoalRoutePlanValidator(fixture._REGISTRY),
        clock=lambda: fixture.NOW,
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        goal_database_query_access_factory=tool._factory,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
    )
    answer = _answer_text(events)
    assert "该需求已取消" in answer and "该需求尚未明确，未执行" in answer
    assert len(sink.records) == int(enabled)
    citations = [
        item for event in events if isinstance(event, CitationsEvent) for item in event.items
    ]
    assert len(citations) == int(enabled)
    if enabled:
        assert answer.splitlines().count("- ORDERNUM：RD0792504250068") == 1
        first = answer[: answer.index("### 3.")]
        assert "能力尚未就绪" not in first and "【" not in first and "- ORDERNUM：" not in first
    else:
        assert all(f"{ordinal}. " in answer for ordinal in (1, 2, 3))
        assert "- ORDERNUM：" not in answer
