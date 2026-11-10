"""Container composition with fake HTTP and native synthetic tools, never live sources."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.bootstrap.container import (
    _build_governed_dynamic_loop,
    _require_dynamic_planning_request,
)
from app.application.execution.execution_planning_model_sources import (
    ExecutionPlanningRequestBinding,
    current_execution_planning_request_binding,
    current_execution_planning_scope,
    execution_planning_request_binding,
)
from app.domain.agent_run.execution_loop import ExecutionPlanningErrorV1, SafeToolObservationV1
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.infrastructure.llm.model_runtime_scope import published_model_scope
from app.tests.test_dynamic_analysis_model_loop import _compose
from app.tests.test_network_mode_context import configured as shared_configured
from app.tests.test_network_mode_context import harness as shared_harness
from app.tests.test_query_envelope_contract import _envelope

configured = shared_configured
harness = shared_harness


def _wiring(configured, monkeypatch, scenario="drop", *, omit_artifact=None):
    env = _compose(configured, monkeypatch, scenario)
    h = env.synthetic
    for kind, value in (
        ("governed-analytics-execution-input.v2", h.root_input),
        ("execution-plan.v1", h.root_plan),
    ):
        if kind != omit_artifact:
            h.artifacts.put(kind, value)
    factories, oracle_calls = [], []

    def source_factory(root_input, anchor, artifacts):
        factories.append((root_input, anchor, artifacts))
        assert root_input == h.root_input
        assert anchor.to_ref() == h.anchor.to_ref()
        assert artifacts is h.artifacts
        return env.model.scope

    async def oracle_bomb(*args, **kwargs):
        oracle_calls.append((args, kwargs))
        raise AssertionError("synthetic planning must never dispatch the Oracle runtime")

    binding = ExecutionPlanningRequestBinding(
        request_ref=h.anchor.request_ref,
        query_envelope_ref=h.root_input.query_envelope_ref,
        scope_grant_ref=h.anchor.scope_grant_ref,
        context=env.model.scope.context,
        scope_factory=source_factory,
        authorize=env.loop._authorize,
        now=h.clock,
    )
    return SimpleNamespace(
        env=env,
        binding=binding,
        factories=factories,
        oracle_runtime=SimpleNamespace(execute_v2=oracle_bomb),
        oracle_calls=oracle_calls,
    )


def _build(wiring):
    env, h = wiring.env, wiring.env.synthetic
    return _build_governed_dynamic_loop(
        anchor=h.anchor,
        root_input=h.root_input,
        artifacts=h.artifacts,
        budget=env.budget,
        runtime=wiring.oracle_runtime,
        cancellation=h.cancellation,
    )


@pytest.mark.parametrize("scenario,second_month", [("steady", 11), ("drop", 9)])
def test_container_uses_one_budget_and_planning_purpose_with_native_synthetic_runtime(
    configured,
    monkeypatch,
    scenario,
    second_month,
):
    wiring = _wiring(configured, monkeypatch, scenario)
    env, h = wiring.env, wiring.env.synthetic
    controller = env.budget.execution
    with execution_planning_request_binding(wiring.binding), published_model_scope(env.resolve):
        loop = _build(wiring)
        assert loop is not env.loop
        assert loop._budget is env.budget and loop._planner._budget is env.budget
        assert loop._runtime is not wiring.oracle_runtime
        outcome = asyncio.run(loop.run(cancellation=h.cancellation))

    assert outcome.receipt.stop_reason == "completed"
    assert len(outcome.receipt.steps) == len(outcome.step_artifacts) == 2
    assert len(wiring.factories) == 1
    assert len(env.client.calls) == outcome.receipt.budget.model_steps_used == 3
    assert env.purposes == ["analysis_planning"] * 3
    assert env.budget.execution is controller
    assert outcome.receipt.budget.execution.total_calls == 2
    assert wiring.oracle_calls == env.tool.calls == []
    assert configured.source_reads == 0
    assert [len(value["observations"]) for value in env.client.inputs] == [0, 1, 2]

    batches = [
        h.artifacts.resolve(
            step.batch_ref,
            expected_kind="execution-result-batch.v2",
            expected_type=ExecutionResultBatchV2,
        )
        for step in outcome.receipt.steps
    ]
    assert sum(batch.budget_usage.used_calls for batch in batches) == 2
    assert [batch.results[0].payload.observations[0].period_start.month for batch in batches] == [
        10,
        second_month,
    ]
    for index, batch in enumerate(batches, 1):
        result = batch.results[0]
        assert batch.request_ref == h.anchor.request_ref
        assert batch.scope_grant_ref == h.anchor.scope_grant_ref
        assert result.provenance[0].connector_id == h.producer.capability_ref.adapter_id
        assert result.freshness.status == "not_applicable"
        observation = h.artifacts.resolve(
            VersionedArtifactRefV1.model_validate(
                env.client.inputs[index]["observations"][index - 1]["observation_ref"],
            ),
            expected_kind="safe-tool-observation.v1",
            expected_type=SafeToolObservationV1,
        )
        assert observation.result_ref == result.to_ref()
        h.producer.require_observation(observation)
    assert current_execution_planning_request_binding() is None
    assert current_execution_planning_scope() is None


def test_container_factory_denies_missing_binding_before_source_or_runtime(configured, monkeypatch):
    wiring = _wiring(configured, monkeypatch)
    with pytest.raises(PermissionError, match="not authorized"):
        _build(wiring)
    assert wiring.factories == wiring.oracle_calls == wiring.env.client.calls == []


def test_container_request_admission_denies_missing_binding(configured, monkeypatch):
    wiring = _wiring(configured, monkeypatch)
    with pytest.raises(PermissionError, match="not authorized"):
        _require_dynamic_planning_request(
            query_envelope=_envelope(),
            grant=wiring.env.synthetic.root_input.scope_grant,
        )
    assert wiring.factories == wiring.oracle_calls == wiring.env.client.calls == []


@pytest.mark.parametrize(
    "missing",
    ["governed-analytics-execution-input.v2", "execution-plan.v1"],
)
def test_container_requires_resolved_root_artifacts_before_native_source_factory(
    configured,
    monkeypatch,
    missing,
):
    wiring = _wiring(configured, monkeypatch, omit_artifact=missing)
    with execution_planning_request_binding(wiring.binding):
        with pytest.raises(ExecutionPlanningErrorV1, match="REQUEST_BINDING_INVALID"):
            _build(wiring)
    assert wiring.factories == wiring.oracle_calls == wiring.env.client.calls == []
