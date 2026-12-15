"""Native loop wiring with synthetic sources/planner stubs, never live acceptance."""

import asyncio
from datetime import date, timedelta

import pytest

from app.application.execution.governed_analytics_execution_v2 import (
    dynamic_analytics_execution_budget,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsExecutionNodeV4,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.synthetic_planning_producer import BuiltinSyntheticSalesProducer
from app.domain.agent_run.execution_loop import (
    ExecutionPlanningErrorV1,
    ExecutionStepProposalV1,
    SafeToolObservationV1,
)
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.state_v4 import AgentRunStateV4, apply_state_patch_v4
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.tests import test_governed_query_candidate_v1 as candidate_fixtures
from app.tests.test_dynamic_analysis_execution_loop import (
    ObservationDrivenPlannerStub,
    _loop,
    _proposal,
    _setup,
)
from app.tests.test_governed_analytics_loop_handoff_v4 import _ref
from app.tests.test_execution_loop_evidence_v1 import _LocalKnownMonthlyTool
from app.tests.test_governed_query_candidate_v1 import _candidate


def _seed(monkeypatch, *, dynamic=True, known=False):
    env = _setup(monkeypatch)
    h = env.h
    if known:
        env.tool = _LocalKnownMonthlyTool(env)
        env.runtime = CurrentOrchestrationRuntime(
            PlanExecutor([], tools_v2=[env.tool], clock=h.clock, monotonic_ms=lambda: env.ticks[0]),
            clock=h.clock,
        )
    plan_ref = env.artifacts.put("execution-plan.v1", h.root_plan)
    input_ref = env.artifacts.put("governed-analytics-execution-input.v2", h.root_input)
    control_ref = env.artifacts.put("execution-control-context.v2", h.root_control)
    budget = dynamic_analytics_execution_budget(h.root_plan)
    state = AgentRunStateV4(
        state_id="state:dynamic-node",
        agent_run_id=h.anchor.request_ref.agent_run_id,
        revision=1,
        lifecycle="route_ready",
        request_ref=h.anchor.request_ref,
        query_envelope_ref=h.root_input.query_envelope_ref,
        context_packet_ref=_ref(h.anchor.request_ref.context_packet_id, "context-packet.v1"),
        route_plan_ref=h.root_input.route_plan_ref,
        analysis_directive_decision_ref=_ref(
            "decision:dynamic-node", "analysis-directive-decision.v2"
        ),
        analysis_directive_ref=env.artifacts.put(
            "analysis-directive.v2", h.root_input.analysis_directive
        ),
        execution_plan_ref=plan_ref,
        execution_input_ref=input_ref,
        execution_control_context_ref=control_ref,
        scope_grant_ref=h.root_input.scope_grant.to_execution_ref(),
        runtime_lineage_ref=h.root_input.runtime_lineage,
        budget_state=dict(
            max_calls=budget.max_calls if dynamic else h.root_plan.max_calls,
            used_calls=0,
            max_elapsed_ms=budget.max_elapsed_ms,
            elapsed_ms=0,
        ),
        next_action=dict(action="execute_plan", reason_code="FIXTURE_ROUTE_READY"),
        reason_codes=("FIXTURE_ROUTE_READY",),
        created_at=h.clock(),
        updated_at=h.clock(),
    )
    return env, state


def _factory(env, *, decide=None, initialize=None, known=False):
    def build(*, anchor, root_input, artifacts, budget, runtime, cancellation):
        assert root_input == env.h.root_input
        assert artifacts is env.artifacts and runtime is env.runtime
        assert cancellation is env.h.cancellation
        budget.require_anchor(anchor, cancellation)
        env.h.anchor = anchor
        env.budget = budget
        env.producer = BuiltinSyntheticSalesProducer(
            artifacts, anchor, scenario="steady", clock=env.h.clock
        )
        if not known:
            env.tool.producer = env.producer
        if initialize is not None:
            initialize(cancellation)
        if known:

            class KnownPlanner:
                """Only a local mechanism stub; never a published model or production source."""

                def propose_next(self, request, *, cancellation):
                    budget.reserve_model_step()
                    index = request.step_index
                    return ExecutionStepProposalV1(
                        artifact_id=f"fixture:known-proposal:{index}",
                        step_index=index,
                        action="execute" if index <= 2 else "finish",
                        observation_refs=tuple(value.to_ref() for value in request.observations),
                        queries=(
                            _candidate(
                                root_input,
                                candidate_id=f"fixture:half:{index}",
                                period_start=date(2025, 1 if index == 1 else 7, 1),
                                period_end_exclusive=date(2025, 7, 1)
                                if index == 1
                                else date(2026, 1, 1),
                            ),
                        )
                        if index <= 2
                        else (),
                    )

            planner = KnownPlanner()

            def observe(result, step_index):
                return SafeToolObservationV1(
                    artifact_id=f"fixture:known-observation:{step_index}",
                    step_index=step_index,
                    result_ref=result.to_ref(),
                    status=result.status,
                    data_origin="governed_business",
                )
        else:
            planner = ObservationDrivenPlannerStub(env, decide=decide)
            observe = None
        loop, _ = _loop(env, planner=planner, observe=observe)
        env.native_loop = loop
        return loop

    return build


def _run(env, state, **kwargs):
    node = GovernedAnalyticsExecutionNodeV4(runtime=env.runtime, clock=env.h.clock, **kwargs)

    async def run():
        bound_patch = await node.run(state, env.artifacts, cancellation=env.h.cancellation)
        executing = apply_state_patch_v4(state, bound_patch)
        patch = await node.run(executing, env.artifacts, cancellation=env.h.cancellation)
        return executing, patch, apply_state_patch_v4(executing, patch)

    return asyncio.run(run())


def test_disabled_keeps_the_original_single_query_path(monkeypatch):
    env, state = _seed(monkeypatch, dynamic=False)

    def forbidden_factory(**kwargs):
        pytest.fail("disabled dynamic execution must not construct a loop")

    _, _, ready = _run(
        env, state, dynamic_execution_enabled=False, dynamic_loop_factory=forbidden_factory
    )
    assert ready.lifecycle == "execution_ready"
    assert ready.execution_loop_evidence_input_ref is None
    assert len(env.tool.calls) == ready.budget_state.used_calls == 1


@pytest.mark.parametrize("schema", ["query-envelope.v1", "query-envelope.v3"])
def test_report_directive_keeps_the_original_fixed_runtime_even_when_dynamic_is_enabled(
    monkeypatch, schema
):
    original_fixture, original_ref = candidate_fixtures._fixture, candidate_fixtures._ref

    def report_fixture(*args, **kwargs):
        values = list(original_fixture(*args, **(kwargs | {"report_authorized": True})))
        values[3] = AnalysisDirectiveV2.model_validate(
            values[3].model_dump() | {"requested_output_shapes": ("answer", "report")}
        )
        return tuple(values)

    def ingress_ref(artifact_id, original_schema, seed):
        ref = original_ref(artifact_id, original_schema, seed)
        return (
            ref.model_copy(update={"artifact_schema_version": schema})
            if original_schema == "query-envelope.v1"
            else ref
        )

    monkeypatch.setattr(candidate_fixtures, "_fixture", report_fixture)
    monkeypatch.setattr(candidate_fixtures, "_ref", ingress_ref)
    env, state = _seed(monkeypatch, dynamic=False)
    assert state.query_envelope_ref.artifact_schema_version == schema
    assert "report_generation" in env.h.root_input.scope_grant.authorized_capability_ids
    assert state.budget_state.max_calls == 1

    def forbidden_factory(**kwargs):
        pytest.fail("report directive cannot enter the dynamic factory")

    _, _, ready = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=forbidden_factory
    )
    assert ready.lifecycle == "execution_ready"
    assert ready.execution_loop_evidence_input_ref is None
    assert len(env.tool.calls) == ready.budget_state.used_calls == 1


def test_enabled_runs_native_loop_and_hands_off_exact_sources(monkeypatch):
    env, state = _seed(monkeypatch, known=True)
    original_refs = (
        state.execution_plan_ref,
        state.execution_input_ref,
        state.execution_control_context_ref,
    )
    executing, _, ready = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env, known=True)
    )
    assert ready.lifecycle == "execution_ready"
    assert (
        ready.budget_state.max_calls
        == dynamic_analytics_execution_budget(env.h.root_plan).max_calls
    )
    assert ready.budget_state.used_calls == len(env.tool.calls) == 2
    assert len(ready.execution_batch_refs) == 2
    assert (
        ready.execution_plan_ref,
        ready.execution_input_ref,
        ready.execution_control_context_ref,
    ) == original_refs
    assert ready.control_state.execution_round == executing.control_state.execution_round
    assert ready.control_state.superstep == executing.control_state.superstep
    assert ready.control_state.bounded_replans_used == 0
    evidence = env.resolver.bind_v3(env.access.model_copy(update={"stage": "evidence"}))
    manifest = evidence.resolve(
        ready.execution_loop_evidence_input_ref,
        expected_kind="execution-loop-evidence-input.v1",
        expected_type=ExecutionLoopEvidenceInputV1,
    )
    assert tuple(child.batch_ref for child in manifest.child_bindings) == ready.execution_batch_refs
    assert manifest.execution_input_ref == env.h.root_input.to_ref()
    assert manifest.plan_ref == env.h.root_control.binding.plan_ref


def test_unqualified_synthetic_watermark_still_cannot_become_evidence(monkeypatch):
    env, state = _seed(monkeypatch)
    with pytest.raises(ValueError, match="watermark"):
        _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env))


def test_native_provider_failure_keeps_actual_failed_batch_without_handoff(monkeypatch):
    env, state = _seed(monkeypatch, known=True)

    async def fail(*args, **kwargs):
        raise RuntimeError("fixture provider failure")

    monkeypatch.setattr(env.tool, "execute_v2", fail)
    _, _, terminal = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env, known=True)
    )
    assert terminal.lifecycle == "failed" and terminal.safe_errors
    assert terminal.budget_state.used_calls == 1
    assert len(terminal.execution_batch_refs) == 1
    assert terminal.execution_loop_evidence_input_ref is None


@pytest.mark.parametrize(
    ("reason", "lifecycle"), [("USER_CANCELLED", "cancelled"), ("TOOL_TIMEOUT", "failed")]
)
def test_cancel_after_dispatch_keeps_the_native_batch(monkeypatch, reason, lifecycle):
    env, state = _seed(monkeypatch, known=True)
    original = env.tool.execute_v2

    async def stopped(*args, **kwargs):
        result = await original(*args, **kwargs)
        env.h.cancellation.cancel(reason)
        return result

    monkeypatch.setattr(env.tool, "execute_v2", stopped)
    _, _, terminal = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env, known=True)
    )
    assert terminal.lifecycle == lifecycle
    assert terminal.budget_state.used_calls == 1
    assert len(terminal.execution_batch_refs) == 1
    assert terminal.execution_loop_evidence_input_ref is None


@pytest.mark.parametrize("denied", [False, True])
def test_missing_or_denied_binding_never_falls_back_to_sql(monkeypatch, denied):
    env, state = _seed(monkeypatch)

    def reject(**kwargs):
        raise PermissionError("trusted planning source unavailable")

    _, _, terminal = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=reject if denied else None
    )
    assert terminal.lifecycle in {"failed", "refused"}
    assert not env.tool.calls and not terminal.execution_batch_refs
    assert terminal.execution_loop_evidence_input_ref is None


@pytest.mark.parametrize(
    "code",
    [
        "DYNAMIC_PLANNER_REQUEST_BINDING_REQUIRED",
        "DYNAMIC_PLANNER_REQUEST_BINDING_INVALID",
        "DYNAMIC_PLANNER_UNAVAILABLE",
        "DYNAMIC_PLANNER_BUDGET_EXHAUSTED",
        "DYNAMIC_PLANNER_CANCELLED",
    ],
)
def test_factory_planning_errors_have_a_safe_terminal_without_dispatch(monkeypatch, code):
    env, state = _seed(monkeypatch)

    def unavailable(**kwargs):
        raise ExecutionPlanningErrorV1(code)

    _, _, terminal = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=unavailable
    )
    assert terminal.lifecycle == "failed" and terminal.safe_errors
    assert not env.tool.calls and not terminal.execution_batch_refs
    assert terminal.execution_loop_evidence_input_ref is None


def test_factory_cancelled_error_preserves_owner_cancellation(monkeypatch):
    env, state = _seed(monkeypatch)

    def stopped(**kwargs):
        kwargs["cancellation"].cancel("USER_CANCELLED")
        raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_CANCELLED")

    _, _, terminal = _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=stopped)
    assert terminal.lifecycle == "cancelled"
    assert terminal.control_state.cancellation_requested
    assert terminal.control_state.cancellation_reason_code == "USER_CANCELLED"
    assert not env.tool.calls


def test_unknown_factory_planning_code_is_not_hidden(monkeypatch):
    env, state = _seed(monkeypatch)

    def unknown(**kwargs):
        raise ExecutionPlanningErrorV1("UNRECOGNIZED_FACTORY_INVARIANT")

    with pytest.raises(ExecutionPlanningErrorV1, match="UNRECOGNIZED_FACTORY_INVARIANT"):
        _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=unknown)
    assert not env.tool.calls


@pytest.mark.parametrize(
    ("mode", "lifecycle"),
    [
        ("finish", "failed"),
        ("clarify", "refused"),
        ("unavailable", "failed"),
        ("timeout", "failed"),
        ("owner", "cancelled"),
    ],
)
def test_no_completed_batch_has_an_honest_terminal_state(monkeypatch, mode, lifecycle):
    env, state = _seed(monkeypatch)

    def decide(request, cancellation):
        if mode == "unavailable":
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_UNAVAILABLE")
        return _proposal(env, request, action="clarify" if mode == "clarify" else "finish")

    def initialize(cancellation):
        if mode in {"owner", "timeout"}:
            cancellation.cancel("USER_CANCELLED" if mode == "owner" else "TOOL_TIMEOUT")

    _, _, terminal = _run(
        env,
        state,
        dynamic_execution_enabled=True,
        dynamic_loop_factory=_factory(env, decide=decide, initialize=initialize),
    )
    assert terminal.lifecycle == lifecycle
    assert not env.tool.calls and not terminal.execution_batch_refs
    assert terminal.execution_loop_evidence_input_ref is None
    if lifecycle == "failed":
        assert terminal.safe_errors
    if lifecycle == "cancelled":
        assert terminal.control_state.cancellation_requested
        assert terminal.control_state.cancellation_reason_code == "USER_CANCELLED"


def test_expired_loop_projects_bounded_state_without_fabricating_a_batch(monkeypatch):
    env, state = _seed(monkeypatch)
    env.h.clock.value += timedelta(milliseconds=state.budget_state.max_elapsed_ms + 1)
    _, _, terminal = _run(
        env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env)
    )
    assert terminal.lifecycle == "failed"
    assert terminal.budget_state.elapsed_ms == terminal.budget_state.max_elapsed_ms
    assert terminal.budget_state.used_calls == 0
    assert not terminal.execution_batch_refs and not env.tool.calls


def test_dynamic_budget_cannot_be_expanded_from_single_query_seed(monkeypatch):
    env, state = _seed(monkeypatch, dynamic=False)
    with pytest.raises(ValueError, match="budget"):
        _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=_factory(env))
    assert not env.tool.calls


def test_narrow_root_input_cannot_be_paired_with_the_original_annual_control(monkeypatch):
    env, state = _seed(monkeypatch)
    assert env.h.child_input.scope_grant == env.h.root_input.scope_grant
    assert env.h.child_input.analysis_directive == env.h.root_input.analysis_directive
    assert env.h.child_input.query_spec.to_ref() != env.h.root_control.binding.query_spec_ref
    narrow_ref = env.artifacts.put("governed-analytics-execution-input.v2", env.h.child_input)
    state = AgentRunStateV4.model_validate(state.model_dump() | {"execution_input_ref": narrow_ref})
    calls = []

    def forbidden_factory(**kwargs):
        calls.append(kwargs)
        pytest.fail("mixed narrow Input and annual Control reached the dynamic factory")

    with pytest.raises(ValueError):
        _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=forbidden_factory)
    assert not calls and not env.tool.calls


def test_unexpected_factory_error_is_not_hidden_or_retried(monkeypatch):
    env, state = _seed(monkeypatch)

    def broken(**kwargs):
        raise RuntimeError("factory invariant failure")

    with pytest.raises(RuntimeError, match="factory invariant"):
        _run(env, state, dynamic_execution_enabled=True, dynamic_loop_factory=broken)
    assert not env.tool.calls
