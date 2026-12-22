from datetime import timedelta

import pytest

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.domain.agent_run.goal_execution_resolution import ExecutionResolutionError
from app.tests import test_route_plan_cutover as cutover
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


def test_resolution_preserves_binding_and_complete_goal_identity():
    result = cutover._planned_proceed()
    args = dict(plan=result.plan, grant=result.grant, envelope=_env("request-1"))
    resolved = GoalExecutionResolver(_validator(), clock=lambda: NOW).resolve(**args)
    legacy = LegacyExecutionIntentAdapter(_validator(), clock=lambda: NOW).adapt(**args)
    assert resolved.target == "document"
    assert resolved.goal_ids == tuple(goal.goal_id for goal in result.plan.goals)
    assert resolved.model_dump(exclude={"schema_version", "target", "goal_ids"}) == (
        legacy.model_dump(exclude={"route"})
    )


@pytest.mark.parametrize("fault", ["expired", "actor", "version", "missing"])
def test_scope_failure_never_resolves_an_execution_target(fault):
    result = cutover._planned_proceed()
    envelope = _env("request-1")
    if fault == "actor":
        envelope = envelope.model_copy(
            update={
                "actor_context": envelope.actor_context.model_copy(update={"actor_id": "other"}),
            }
        )
    if fault == "version":
        envelope = envelope.model_copy(
            update={
                "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                    update={"data_profile_version": "other"},
                ),
            }
        )
    resolver = GoalExecutionResolver(
        _validator(),
        clock=lambda: NOW + timedelta(hours=1) if fault == "expired" else NOW,
    )
    with pytest.raises(ExecutionResolutionError):
        resolver.resolve(
            plan=result.plan,
            grant=None if fault == "missing" else result.grant,
            envelope=envelope,
        )


@pytest.mark.parametrize(
    "case,expected_calls",
    [
        (cutover.test_main_cutover_uses_route_plan_execution_intent, 1),
        (
            cutover.test_attachment_full_text_primary_bypasses_legacy_adapter_and_emits_delivery_text,
            0,
        ),
        (cutover.test_attachment_full_text_primary_failure_is_terminal_without_legacy_fallback, 0),
        (
            cutover.test_attachment_targeted_primary_dispatches_once_without_full_text_or_legacy_fallback,
            0,
        ),
        (cutover.test_fixed_e0_cockpit_primary_uses_existing_sse_and_bypasses_legacy_execution, 0),
        (cutover.test_fixed_e0_cockpit_primary_failure_is_terminal_without_legacy_fallback, 0),
    ],
)
def test_enabled_binding_preserves_existing_dispatch_and_primary_guards(
    monkeypatch, case, expected_calls
):
    collect = cutover._collect
    calls = []

    class CountedResolver(GoalExecutionResolver):
        def resolve(self, **kwargs):
            calls.append(kwargs["plan"].route_plan_id)
            return super().resolve(**kwargs)

    def enabled_collect(*args, **kwargs):
        kwargs["goal_execution_resolver"] = CountedResolver(_validator(), clock=lambda: NOW)
        return collect(*args, **kwargs)

    monkeypatch.setattr(cutover, "_collect", enabled_collect)
    case(monkeypatch)
    assert len(calls) == expected_calls


def test_resolver_failure_is_terminal_without_adapter_fallback(monkeypatch):
    from app.schemas.chat import ChatRequest

    cutover._enable_shared_context(monkeypatch)
    result = cutover._planned_proceed()

    class DeniedResolver:
        def resolve(self, **_kwargs):
            raise ExecutionResolutionError("SCOPE_GRANT_EXPIRED")

    class ForbiddenAdapter:
        def adapt(self, **_kwargs):
            raise AssertionError("no implicit fallback after resolution failure")

    events = cutover._collect(
        ChatRequest(message="hello", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=cutover._FixedRoutePlanService(result),
        goal_execution_resolver=DeniedResolver(),
        legacy_execution_intent_adapter=ForbiddenAdapter(),
    )
    assert "governed answer" not in cutover._answer_text(events)
    assert any("SCOPE_GRANT_EXPIRED" in str(event) for event in events)
