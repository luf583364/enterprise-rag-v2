import pytest
from pydantic import ValidationError

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.domain.agent_run.goal_execution_resolution import (
    GoalExecutionResolution,
    target_for_goal_types,
    execution_compatibility_for_goals,
    TARGET_BY_LEGACY_ROUTE,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


def test_resolution_is_versioned_frozen_and_rejects_extra_fields():
    result = _planned_proceed()
    binding = GoalExecutionResolver(_validator(), clock=lambda: NOW).resolve(
        plan=result.plan,
        grant=result.grant,
        envelope=_env("request-1"),
    )
    payload = binding.model_dump()
    assert payload["schema_version"] == "goal-execution-resolution.v1"
    assert "route" not in payload
    assert GoalExecutionResolution.model_validate(payload) == binding
    with pytest.raises(ValidationError):
        GoalExecutionResolution.model_validate({**payload, "sql": "SELECT 1"})
    with pytest.raises(ValidationError):
        binding.target = "record_lookup"


@pytest.mark.parametrize(
    "goals,target",
    [
        ({"conversation.social_reply"}, "conversation"),
        ({"conversation.history_recall"}, "conversation"),
        ({"knowledge.question_answer"}, "document"),
        ({"business.order.lookup"}, "record_lookup"),
        ({"business.descriptive_analysis", "delivery.report_request"}, "business_analysis"),
        ({"business.order.lookup", "knowledge.question_answer"}, "legacy_hybrid"),
    ],
)
def test_existing_goal_sets_have_explicit_execution_targets(goals, target):
    assert target_for_goal_types(goals) == target


def test_governed_composite_has_native_target_but_legacy_route_cannot_grant_it():
    goals = ("business.order.lookup", "knowledge.question_answer")
    assert (
        target_for_goal_types(
            set(goals),
            knowledge_record_enabled=True,
            legacy_hybrid_enabled=False,
        )
        == "knowledge_record"
    )
    assert (
        execution_compatibility_for_goals(
            goals,
            knowledge_record_enabled=True,
            legacy_hybrid_enabled=False,
        ).outcome
        == "available"
    )
    assert TARGET_BY_LEGACY_ROUTE["hybrid"] == "legacy_hybrid"


def test_shared_types_keep_the_same_serialized_binding_fields():
    import re
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[4] / "packages/shared-types/src/goalExecutionResolution.ts"
    ).read_text(encoding="utf-8")
    fields = set(re.findall(r"^  (\w+):", source, flags=re.MULTILINE))
    assert fields == set(GoalExecutionResolution.model_fields)
