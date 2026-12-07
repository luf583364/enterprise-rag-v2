"""Actual formal resource grants must admit both sides before composite execution."""

import pytest

from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.tests.test_database_routing_delivery_integration import _setup


def test_super_admin_composite_gets_exact_database_and_authorized_knowledge_scope(monkeypatch):
    planned, envelope, _, validator, _, sql, _, _, _, now = _setup(
        monkeypatch,
        "super_admin",
        composite=True,
    )
    assert planned.status == "planned", planned
    assert planned.plan.disposition == "proceed", planned
    assert set(planned.grant.authorized_goal_types) == {
        "business.order.lookup",
        "knowledge.question_answer",
    }
    assert set(planned.grant.authorized_source_ids) == {"kb_default", "sales_db"}
    assert planned.grant.knowledge_base_ids
    assert planned.grant.row_policy_refs == planned.grant.field_policy_refs == ()
    result = GoalExecutionResolver(
        validator,
        clock=lambda: now,
        legacy_hybrid_enabled=False,
        knowledge_record_enabled=True,
    ).resolve(plan=planned.plan, grant=planned.grant, envelope=envelope)
    assert result.target == "knowledge_record" and result.route == "hybrid"
    assert len(planned.plan.goals) == 2
    assert planned.plan.goals[0].standalone_query != planned.plan.goals[1].standalone_query
    assert sql.calls == []


@pytest.mark.parametrize("mode", ["database_only", "unauthorized", "wrong_database"])
def test_missing_either_side_cannot_admit_a_partial_authority_as_complete_composite(
    monkeypatch, mode
):
    planned, _, _, _, _, sql, *_ = _setup(monkeypatch, mode, composite=True)
    assert planned.status == "planned"
    assert planned.plan.disposition != "proceed"
    assert sql.calls == []


def test_composite_off_refuses_before_any_tool_without_restoring_legacy_hybrid(monkeypatch):
    planned, _, _, _, _, sql, *_ = _setup(
        monkeypatch,
        "super_admin",
        composite=True,
        composite_enabled=False,
    )
    assert planned.plan.disposition != "proceed"
    assert sql.calls == []
