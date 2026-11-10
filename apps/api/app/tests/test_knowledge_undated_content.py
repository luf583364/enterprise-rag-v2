"""The approved exception cannot turn temporal/business requests into content-only answers."""

import pytest

from app.application.evidence.goal_document_admission_context import allows_undated_content
from app.core.config import FeatureFlags
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED


@pytest.mark.anyio
async def test_undated_content_runtime_switch_and_temporal_exclusions(tmp_path, monkeypatch):
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture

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
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, _, _ = _handoff_runtime(tmp_path)
    goal = handoff.route.goals[0]
    ordinary = goal.model_copy(
        update={"standalone_query": "介绍一下东华能源", "constraint_refs": ()}
    )
    assert allows_undated_content(ordinary, query="介绍一下东华能源", enabled=True)
    assert not allows_undated_content(ordinary, query="介绍一下东华能源", enabled=False)
    for query in (
        "最新情况",
        "现行差旅制度",
        "政策是否有效",
        "2025年情况",
        "本月销售额统计",
        "as of today",
    ):
        assert not allows_undated_content(ordinary, query=query, enabled=True)
    for change in (
        {"goal_type": "business.descriptive_analysis"},
        {"depends_on_goal_ids": ("upstream",)},
        {
            "evidence_requirements": (
                ordinary.evidence_requirements[0].model_copy(
                    update={"time_scope": "2025-01-01/2025-12-31"}
                ),
            )
        },
        {
            "evidence_requirements": (
                ordinary.evidence_requirements[0].model_copy(
                    update={"freshness_requirement": "latest"}
                ),
            )
        },
    ):
        assert not allows_undated_content(
            ordinary.model_copy(update=change), query="介绍公司", enabled=True
        )
    strict = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert all(
        item.freshness.reason_code == "DOCUMENT_BUSINESS_DATE_UNKNOWN"
        for item in strict.admission_context.items
    )
    runtime._knowledge_undated_content_v1 = True
    runtime._goal_replay.clear()
    content = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    # This real fixture asks about a travel policy: enabled must still fail closed.
    assert all(
        item.freshness.reason_code == "DOCUMENT_BUSINESS_DATE_UNKNOWN"
        for item in content.admission_context.items
    )
    assert all(
        item.freshness.status == "unknown" and item.freshness.data_as_of is None
        for item in content.admission_context.items
    )


def test_undated_content_default_off(monkeypatch):
    monkeypatch.delenv("FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1", raising=False)
    assert FeatureFlags(_env_file=None).knowledge_undated_content_v1 is False


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [True, False])
async def test_semantic_policy_content_reaches_execution_with_an_unknown_date(
    tmp_path, monkeypatch, enabled
):
    from app.tests import test_multi_goal_runtime_handoff as fixture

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
    monkeypatch.setattr(fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)
    original_runtime = fixture._runtime

    def content_runtime(*args, **kwargs):
        result = original_runtime(*args, **kwargs)
        result[2].response["goal_candidates"][0]["document_answer_purpose"] = "document_content"
        return result

    monkeypatch.setattr(fixture, "_runtime", content_runtime)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    assert handoff.route.goals[0].document_answer_purpose == "document_content"
    runtime._knowledge_undated_content_v1 = enabled
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert retrieval.calls
    first_goal = tuple(
        item
        for item in outcome.admission_context.items
        if item.goal_id == handoff.route.goals[0].goal_id
    )
    assert first_goal
    assert all(
        item.freshness.status == "unknown" and item.freshness.data_as_of is None
        for item in first_goal
    )
    assert {item.freshness.reason_code for item in first_goal} == {
        DOCUMENT_CONTENT_DATE_UNREVIEWED if enabled else "DOCUMENT_BUSINESS_DATE_UNKNOWN"
    }
