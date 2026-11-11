"""Chat admission and run budget; no live database or model calls."""

from types import SimpleNamespace

import pytest

from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimaryError,
)
from app.application.execution.governed_analytics_execution_v2 import (
    dynamic_analytics_execution_budget,
    dynamic_analytics_query_eligible,
)
from app.domain.agent_run.planning import AgentExecutionBudget
from app.tests import test_governed_analytics_network_v3 as baseline


@pytest.mark.parametrize(
    "schema,query_id,report,expected",
    [
        ("query-envelope.v3", "sales_amount_total_by_month", False, True),
        ("query-envelope.v1", "sales_order_count_by_month", False, True),
        ("query-envelope.v2", "sales_amount_total_by_month", False, False),
        ("query-envelope.v3", "sales_actual_payable_by_month", False, False),
        ("query-envelope.v3", "shipment_count_by_outbound_month", False, False),
        ("structured-query-envelope.v1", "sales_amount_total_by_month", False, False),
        ("query-envelope.v3", "sales_amount_total_by_month", True, False),
    ],
)
def test_dynamic_entry_is_limited_to_approved_chat_queries(schema, query_id, report, expected):
    assert dynamic_analytics_query_eligible(schema, query_id, is_report=report) is expected


@pytest.mark.parametrize("duration", [1000, 15000, 30000])
def test_total_budget_uses_existing_server_limit_and_plan_deadline(duration):
    plan = SimpleNamespace(max_elapsed_ms=duration)
    budget = dynamic_analytics_execution_budget(plan)
    assert budget.max_calls == AgentExecutionBudget().max_calls
    assert budget.max_elapsed_ms == min(duration, AgentExecutionBudget().max_elapsed_ms)
    assert budget.max_calls_by_tool == {"descriptive_analytics": budget.max_calls}
    assert plan.max_elapsed_ms == duration


def _run_baseline(monkeypatch, query_id="sales_amount_total_by_month"):
    query = (
        "分析2025年全年销售额" if query_id.startswith("sales_amount") else "统计2025年1月物流运单数"
    )
    baseline.test_chat_reaches_verified_answer_with_original_network_binding(
        monkeypatch,
        True,
        query,
        query_id,
        12 if query_id.startswith("sales_amount") else 1,
    )


@pytest.mark.parametrize("admission", ["missing", "denied"])
def test_missing_planning_authority_refuses_before_source_preflight(monkeypatch, admission):
    original = baseline.GovernedAnalyticsChatPrimary
    calls = []

    def forbidden_preflight(**kwargs):
        calls.append("preflight")
        raise AssertionError("source must not be touched before planning admission")

    def denied(**kwargs):
        calls.append("admission")
        raise PermissionError("not authorized")

    def construct(**kwargs):
        kwargs["closure_provider"] = SimpleNamespace(resolve=forbidden_preflight)
        return original(
            **kwargs,
            dynamic_execution_enabled=True,
            dynamic_request_admission=denied if admission == "denied" else None,
        )

    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    with pytest.raises(
        GovernedAnalyticsChatPrimaryError, match="DYNAMIC_PLANNING_INPUT_UNAVAILABLE"
    ):
        _run_baseline(monkeypatch)
    assert calls == (["admission"] if admission == "denied" else [])


def test_disabled_entry_preserves_verified_answer_without_planning_admission(monkeypatch):
    original = baseline.GovernedAnalyticsChatPrimary

    def forbidden(**kwargs):
        raise AssertionError("disabled entry must not consult planning authority")

    monkeypatch.setattr(
        baseline,
        "GovernedAnalyticsChatPrimary",
        lambda **kwargs: original(
            **kwargs,
            dynamic_execution_enabled=False,
            dynamic_request_admission=forbidden,
        ),
    )
    _run_baseline(monkeypatch)


@pytest.mark.parametrize("session_id", ["fresh-sales-session", "restored-sales-session"])
def test_ordinary_sales_query_after_session_switch_uses_governed_chain_with_dynamic_off(
    monkeypatch, session_id
):
    original_primary, original_envelope = (
        baseline.GovernedAnalyticsChatPrimary,
        baseline._network_envelope,
    )

    def envelope(query):
        value = original_envelope(query)
        return type(value).model_validate(
            {
                **value.model_dump(),
                "conversation_context": value.conversation_context.model_copy(
                    update={"conversation_session_id": session_id}
                ),
                "network_context": value.network_context.model_copy(
                    update={"conversation_session_id": session_id}
                ),
            }
        )

    def forbidden(**kwargs):
        raise AssertionError(
            "ordinary governed queries must not acquire unapproved dynamic planning input"
        )

    def construct(**kwargs):
        return original_primary(
            **kwargs,
            dynamic_execution_enabled=False,
            dynamic_request_admission=forbidden,
            dynamic_request_scope_factory=forbidden,
        )

    monkeypatch.setattr(baseline, "_network_envelope", envelope)
    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    baseline.test_chat_reaches_verified_answer_with_original_network_binding(
        monkeypatch, True, "帮我分析一下2025年全年的销售额情况。", "sales_amount_total_by_month", 12
    )


def test_business_authority_absent_refuses_before_source_preflight(monkeypatch):
    from app.application.execution.business_planning_inputs import business_planning_request_scope

    original = baseline.GovernedAnalyticsChatPrimary
    calls = []

    def forbidden(**kwargs):
        calls.append("source")
        raise AssertionError("missing input authority must not access source metadata")

    def construct(**kwargs):
        kwargs["closure_provider"] = SimpleNamespace(resolve=forbidden)
        return original(
            **kwargs,
            dynamic_execution_enabled=True,
            dynamic_request_scope_factory=lambda **values: business_planning_request_scope(
                **values,
                enabled=True,
                authority=None,
            ),
        )

    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    with pytest.raises(
        GovernedAnalyticsChatPrimaryError, match="DYNAMIC_PLANNING_INPUT_UNAVAILABLE"
    ):
        _run_baseline(monkeypatch)
    assert calls == []


def test_server_business_scope_binds_actual_chat_identity_and_cleans_up(monkeypatch):
    from app.application.execution.business_planning_inputs import business_planning_request_scope
    from app.application.bootstrap.container import _require_dynamic_planning_request
    from app.application.execution.execution_planning_model_sources import (
        current_execution_planning_request_binding,
    )

    original = baseline.GovernedAnalyticsChatPrimary
    original_envelope = baseline._network_envelope
    calls = []

    def envelope(query):
        value = original_envelope(query)
        return type(value).model_validate(
            value.model_dump()
            | {
                "network_context": value.network_context.model_copy(
                    update={"answer_method": "intranet"}
                ),
            }
        )

    class ReachedRuntime(Exception):
        pass

    async def capture(state, options, **kwargs):
        binding = current_execution_planning_request_binding()
        assert binding is not None and binding.request_ref == state.request_ref
        assert binding.scope_grant_ref == state.scope_grant_ref
        assert binding.query_envelope_ref == state.query_envelope_ref
        calls.append("bound")
        raise ReachedRuntime

    def admit(**kwargs):
        assert kwargs["metric_ids"] == ("sales_amount_total",)
        calls.append("admission")

    authority = SimpleNamespace(require_admission=admit, current_approval=lambda **kwargs: None)

    def construct(**kwargs):
        monkeypatch.setattr(kwargs["runtime"], "run_v4", capture)
        return original(
            **kwargs,
            dynamic_execution_enabled=True,
            dynamic_request_admission=_require_dynamic_planning_request,
            dynamic_request_scope_factory=lambda **values: business_planning_request_scope(
                **values,
                enabled=True,
                authority=authority,
            ),
        )

    monkeypatch.setattr(baseline, "_network_envelope", envelope)
    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    with pytest.raises(ReachedRuntime):
        _run_baseline(monkeypatch)
    assert calls[-1] == "bound" and "admission" in calls
    assert current_execution_planning_request_binding() is None


@pytest.mark.parametrize("eligible", [True, False])
def test_chat_seeds_total_budget_before_any_execution(monkeypatch, eligible):
    original = baseline.GovernedAnalyticsChatPrimary
    states, admissions = [], []

    class ReachedRuntime(Exception):
        pass

    async def capture(state, options, **kwargs):
        states.append(state)
        raise ReachedRuntime

    def construct(**kwargs):
        monkeypatch.setattr(kwargs["runtime"], "run_v4", capture)
        return original(
            **kwargs,
            dynamic_execution_enabled=True,
            dynamic_request_admission=lambda **values: admissions.append(values),
        )

    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    with pytest.raises(ReachedRuntime):
        _run_baseline(
            monkeypatch,
            "sales_amount_total_by_month" if eligible else "shipment_count_by_outbound_month",
        )
    assert len(admissions) == int(eligible)
    assert states[0].budget_state.max_calls == (AgentExecutionBudget().max_calls if eligible else 1)
    assert states[0].budget_state.used_calls == 0


def test_v3_compatibility_report_keeps_original_budget_without_planning_admission(monkeypatch):
    original, original_planner = baseline.GovernedAnalyticsChatPrimary, baseline.RoutePlanService
    states = []

    class ReachedReportRuntime(Exception):
        pass

    def report_planner(**kwargs):
        planner = original_planner(**kwargs)
        original_plan = planner.plan

        def plan(**values):
            result = original_plan(**values)
            # Exercise this entry's already-resolved authoritative report intent.
            route = result.plan.model_dump()
            route["delivery_intent"]["mode"] = "report"
            report = type(result.plan).model_validate(route)
            return SimpleNamespace(plan=report, grant=result.grant)

        monkeypatch.setattr(planner, "plan", plan)
        return planner

    async def capture(state, options, **kwargs):
        states.append(state)
        raise ReachedReportRuntime

    def construct(**kwargs):
        monkeypatch.setattr(kwargs["runtime"], "run_v4", capture)
        return original(
            **kwargs, dynamic_execution_enabled=True, governed_standard_reports_v1_enabled=False
        )

    monkeypatch.setattr(baseline, "RoutePlanService", report_planner)
    monkeypatch.setattr(baseline, "GovernedAnalyticsChatPrimary", construct)
    with pytest.raises(ReachedReportRuntime):
        _run_baseline(monkeypatch)
    assert states[0].budget_state.max_calls == 1
