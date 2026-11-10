"""Request wiring is not a model permit; only local native synthetic tools run here."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_planning_model_sources import (
    ExecutionPlanningModelScope,
    ExecutionPlanningRequestBinding,
    current_execution_planning_request_binding,
    current_execution_planning_scope,
    execution_planning_request_binding,
    require_execution_planning_request_binding,
)
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.execution.governed_analytics_execution_v2 import (
    prepare_governed_analysis_step_v1,
)
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.synthetic_planning_producer import BuiltinSyntheticSalesProducer
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import ExecutionPlannerRequestV1, ExecutionPlanningErrorV1
from app.tests.test_dynamic_analysis_execution_loop import _proposal, _setup
from app.tests.test_execution_planning_model_sources import _context


def _fixture(monkeypatch):
    env = _setup(monkeypatch)
    root, anchor, clock = env.h.root_input, env.h.anchor, env.h.clock
    env.artifacts.put("governed-analytics-execution-input.v2", root)
    env.artifacts.put("execution-plan.v1", env.h.root_plan)
    factories, checks, revoked = [], [], []

    def authorize():
        checks.append(True)
        if revoked:
            raise PermissionError("fixture authorization revoked")

    def factory(actual_root, actual_anchor, artifacts):
        factories.append((actual_root, actual_anchor, artifacts))
        return ExecutionPlanningModelScope(
            producer=BuiltinSyntheticSalesProducer(
                artifacts, actual_anchor, scenario="drop", clock=clock
            ),
            root_input=actual_root,
            context=_context(env.h),
            max_call_seconds=5,
            now=clock,
        )

    binding = ExecutionPlanningRequestBinding(
        request_ref=anchor.request_ref,
        query_envelope_ref=root.query_envelope_ref,
        scope_grant_ref=anchor.scope_grant_ref,
        context=_context(env.h),
        scope_factory=factory,
        authorize=authorize,
        now=clock,
    )
    return SimpleNamespace(
        env=env, binding=binding, factories=factories, checks=checks, revoked=revoked
    )


def _admit(h, **updates):
    return require_execution_planning_request_binding(
        **(
            dict(
                query_envelope_ref=h.binding.query_envelope_ref,
                scope_grant_ref=h.binding.scope_grant_ref,
                context=h.binding.context,
                request_ref=h.binding.request_ref,
            )
            | updates
        )
    )


def _prepare(h, binding=None, *, preflight=False, **updates):
    env = h.env
    binding = binding or h.binding
    action = binding.validate_execution_input if preflight else binding.prepare
    return action(
        **(
            dict(
                root_input=env.h.root_input,
                anchor=env.h.anchor,
                artifacts=env.artifacts,
                budget=env.budget,
                cancellation=env.h.cancellation,
            )
            | updates
        )
    )


def test_missing_request_binding_denies_before_any_factory_or_model_source(monkeypatch):
    h = _fixture(monkeypatch)
    with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_REQUIRED"):
        _admit(h)
    assert h.factories == h.checks == []
    assert current_execution_planning_scope() is None


def test_execution_input_preflight_does_not_construct_sources_or_consume_budget(monkeypatch):
    h = _fixture(monkeypatch)
    before = h.env.budget.snapshot()
    with execution_planning_request_binding(h.binding):
        root, anchor, snapshot = _prepare(h, preflight=True)
        assert root == h.env.h.root_input
        assert anchor == h.env.h.anchor
        assert snapshot == before == h.env.budget.snapshot()
        assert h.factories == []
        assert current_execution_planning_scope() is None
    # Returned typed values cannot stand in for a current request binding.
    with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_REQUIRED"):
        _prepare(h, preflight=True, root_input=root, anchor=anchor)
    assert h.factories == []


def test_request_scope_prepares_actual_native_tool_without_granting_model_permission(monkeypatch):
    h = _fixture(monkeypatch)
    env = h.env
    with execution_planning_request_binding(h.binding):
        assert _admit(h) is h.binding
        assert current_execution_planning_request_binding() is h.binding
        assert current_execution_planning_scope() is None
        scope, runtime = _prepare(h)
        assert isinstance(runtime, CurrentOrchestrationRuntime)
        assert len(h.factories) == 1
        assert scope.root_input.to_ref() == env.h.root_input.to_ref()
        assert scope.producer.anchor.to_ref() == env.h.anchor.to_ref()
        with pytest.raises(NetworkPolicyError):
            scope.for_model("analysis_planning")
        request = ExecutionPlannerRequestV1(
            anchor_ref=env.h.anchor.to_ref(),
            directive_ref=env.h.anchor.directive_ref,
            catalog_entry_refs=(env.h.root_input.query_spec.query_catalog_ref,),
            step_index=1,
            budget=env.budget.snapshot(),
        )
        prompt = scope.build_prompt(request)
        with scope.model_sources(request, prompt):
            assert current_execution_planning_scope() is scope
            assert current_execution_planning_request_binding() is h.binding
            assert scope.for_model("analysis_planning").synthetic_planning_inputs
        assert current_execution_planning_scope() is None
        prepared = prepare_governed_analysis_step_v1(
            _proposal(env, request),
            root_input=env.h.root_input,
            anchor=env.h.anchor,
            catalog=env.catalog,
            closure=env.closure,
            now=env.h.clock(),
        )
        batch = asyncio.run(
            runtime.execute_v2(
                prepared.plan,
                prepared.context,
                ExecutionRunOptions(
                    idempotency_key="fixture:request-binding", expected_plan_revision=1
                ),
                prepared.node_inputs,
                env.h.anchor.runtime_lineage_ref,
                cancellation=env.h.cancellation,
                loop_budget=env.budget,
                node_contexts=prepared.node_contexts,
            )
        )
        result = batch.results[0]
        observation = scope.producer.observe_scheduled_result(result, step_index=1)
        scope.producer.require_observation(observation)
        assert result.provenance[0].connector_id == scope.producer.capability_ref.adapter_id
        assert result.freshness.status == "not_applicable"
        assert observation.points[0].value_decimal == result.payload.observations[0].value_decimal
        assert env.budget.snapshot().execution.total_calls == 1
    assert current_execution_planning_request_binding() is None
    assert current_execution_planning_scope() is None


@pytest.mark.parametrize(
    "change", ["context_missing", "context_actor", "query", "grant", "request"]
)
def test_preflight_identity_mismatch_never_calls_source_factory(monkeypatch, change):
    h = _fixture(monkeypatch)
    updates = {
        "context_missing": {"context": None},
        "context_actor": {"context": h.binding.context.model_copy(update={"actor_id": "other"})},
        "query": {
            "query_envelope_ref": h.binding.query_envelope_ref.model_copy(
                update={"artifact_hash": "0" * 64}
            )
        },
        "grant": {
            "scope_grant_ref": h.binding.scope_grant_ref.model_copy(update={"grant_hash": "0" * 64})
        },
        "request": {
            "request_ref": h.binding.request_ref.model_copy(update={"agent_run_id": "other"})
        },
    }[change]
    with execution_planning_request_binding(h.binding):
        with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_INVALID"):
            _admit(h, **updates)
    assert h.factories == []


@pytest.mark.parametrize("change", ["expired", "revoked"])
@pytest.mark.parametrize("preflight", [False, True])
def test_request_authority_is_rechecked_before_prepare_and_each_loop_step(
    monkeypatch, change, preflight
):
    h = _fixture(monkeypatch)
    with execution_planning_request_binding(h.binding):
        if change == "expired":
            h.env.h.clock.value = h.binding.scope_grant_ref.expires_at
        else:
            h.revoked.append(True)
        with pytest.raises(PermissionError):
            h.binding.require_current_authorization()
        with pytest.raises(PermissionError):
            _prepare(h, preflight=preflight)
    assert h.factories == []


@pytest.mark.parametrize(
    "change", ["root", "anchor", "route", "cancellation", "cancelled", "spent"]
)
@pytest.mark.parametrize("preflight", [False, True])
def test_wrong_actual_root_anchor_or_budget_fails_before_source_factory(
    monkeypatch, change, preflight
):
    h = _fixture(monkeypatch)
    env = h.env
    updates = {}
    if change == "root":
        updates["root_input"] = env.h.root_input.model_copy(update={"execution_input_id": "other"})
    elif change == "anchor":
        updates["anchor"] = env.h.anchor.model_copy(update={"artifact_id": "other"})
    elif change == "route":
        updates["anchor"] = env.h.anchor.model_copy(
            update={
                "root_plan_ref": env.h.anchor.root_plan_ref.model_copy(
                    update={"route_plan_hash": "0" * 64}
                )
            }
        )
        env.budget = ExecutionLoopBudgetV1(
            updates["anchor"],
            cancellation=env.h.cancellation,
            clock=env.h.clock,
            monotonic_ms=lambda: env.ticks[0],
        )
    elif change == "cancellation":
        updates["cancellation"] = ExecutionCancellation()
    elif change == "cancelled":
        env.h.cancellation.cancel("USER_CANCELLED")
    else:
        env.budget.reserve_model_step()
    with execution_planning_request_binding(h.binding):
        with pytest.raises((ValueError, ExecutionPlanningErrorV1)):
            _prepare(h, preflight=preflight, **updates)
    assert h.factories == []


@pytest.mark.parametrize("change", ["fake_scope", "fake_producer", "context"])
def test_wrong_scope_factory_result_cannot_register_an_oracle_or_fake_tool(monkeypatch, change):
    h = _fixture(monkeypatch)

    def factory(*args):
        if change == "fake_scope":
            return SimpleNamespace()
        scope = h.binding.scope_factory(*args)
        if change == "fake_producer":
            object.__setattr__(scope, "producer", SimpleNamespace())
            return scope
        return replace(
            scope, context=scope.context.model_copy(update={"network_binding_revision": 2})
        )

    invalid = replace(h.binding, scope_factory=factory)
    with execution_planning_request_binding(invalid):
        with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_INVALID"):
            _prepare(h, invalid)


def test_nested_request_binding_restores_context_even_when_work_fails(monkeypatch):
    h = _fixture(monkeypatch)
    other = replace(h.binding)
    with execution_planning_request_binding(h.binding):
        with pytest.raises(RuntimeError):
            with execution_planning_request_binding(other):
                assert current_execution_planning_request_binding() is other
                with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_REQUIRED"):
                    h.binding.require_current_authorization()
                raise RuntimeError("fixture")
        assert current_execution_planning_request_binding() is h.binding
        assert current_execution_planning_scope() is None
    assert current_execution_planning_request_binding() is None


def test_concurrent_requests_keep_their_own_binding_and_do_not_activate_model_sources(monkeypatch):
    h = _fixture(monkeypatch)
    other = replace(h.binding)

    async def run():
        ready = asyncio.Event()
        count = []

        async def request(binding):
            with execution_planning_request_binding(binding):
                count.append(True)
                if len(count) == 2:
                    ready.set()
                await ready.wait()
                assert current_execution_planning_request_binding() is binding
                assert current_execution_planning_scope() is None
            assert current_execution_planning_request_binding() is None

        await asyncio.gather(request(h.binding), request(other))

    asyncio.run(run())
    assert current_execution_planning_request_binding() is None
