"""Synthetic producer and real scheduler; planner stubs are not model acceptance."""

import asyncio
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactResolverError,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.dynamic_analysis_execution_loop import (
    DynamicAnalysisExecutionLoopV1,
)
from app.application.execution.governed_analytics_execution_v2 import (
    prepare_governed_analysis_step_v1,
    require_governed_analysis_step_v1,
)
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.synthetic_planning_producer import (
    BuiltinSyntheticSalesProducer,
    synthetic_planning_artifact_codecs,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopReceiptV1,
    ExecutionPlanningErrorV1,
    ExecutionStepProposalV1,
    require_step_batch,
)
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.tests.test_governed_query_candidate_v1 import _candidate, _root
from app.tests.test_synthetic_planning_producer import _harness


class _RecordingProducer:
    tool_name = BuiltinSyntheticSalesProducer.tool_name
    capability_ref = BuiltinSyntheticSalesProducer.capability_ref

    def __init__(self, producer, ticks, events):
        self.producer, self.ticks, self.events = producer, ticks, events
        self.calls = []
        self.raw_results = []
        self.after_call = None

    async def execute_v2(self, node, context, typed_input, lineage, cancellation, **options):
        self.calls.append(typed_input)
        self.events.append(("execute", len(self.calls), typed_input.query_spec.period_start))
        result = await self.producer.execute_v2(
            node,
            context,
            typed_input,
            lineage,
            cancellation,
            **options,
        )
        self.raw_results.append(result)
        self.ticks[0] += 5
        if self.after_call is not None:
            self.after_call(cancellation)
        return result


def _setup(monkeypatch, *, scenario="steady", **anchor_updates):
    h = _harness(monkeypatch, scenario=scenario)
    h.anchor = ExecutionLoopAnchorV1.model_validate(h.anchor.model_dump() | anchor_updates)
    catalog, closure, repeated_root = _root(monkeypatch)
    assert repeated_root == h.root_input
    resolver = RequestScopedArtifactResolver(
        (*governed_analytics_artifact_codecs(), *synthetic_planning_artifact_codecs()),
        clock=h.clock,
    )
    access = ArtifactAccessContextV3(
        request_ref=h.anchor.request_ref,
        scope_grant_ref=h.anchor.scope_grant_ref,
        runtime_lineage_ref=h.anchor.runtime_lineage_ref,
        stage="execution",
    )
    artifacts = resolver.bind_v3(access)
    producer = BuiltinSyntheticSalesProducer(artifacts, h.anchor, scenario=scenario, clock=h.clock)
    ticks, events = [100000], []
    budget = ExecutionLoopBudgetV1(
        h.anchor,
        cancellation=h.cancellation,
        clock=h.clock,
        monotonic_ms=lambda: ticks[0],
    )
    tool = _RecordingProducer(producer, ticks, events)
    executor = PlanExecutor(
        [],
        tools_v2=[tool],
        clock=h.clock,
        monotonic_ms=lambda: ticks[0],
    )
    return SimpleNamespace(
        h=h,
        producer=producer,
        artifacts=artifacts,
        resolver=resolver,
        access=access,
        budget=budget,
        tool=tool,
        executor=executor,
        runtime=CurrentOrchestrationRuntime(executor, clock=h.clock),
        ticks=ticks,
        events=events,
        catalog=catalog,
        closure=closure,
        compiled=[],
        observations=[],
    )


def _proposal(env, request, *, action="execute", month=10):
    end = date(2026, 1, 1) if month == 12 else date(2025, month + 1, 1)
    return ExecutionStepProposalV1(
        artifact_id=f"stub-proposal:{request.step_index}",
        step_index=request.step_index,
        action=action,
        observation_refs=tuple(item.to_ref() for item in request.observations),
        queries=(
            _candidate(
                env.h.root_input,
                candidate_id=f"stub-query:{request.step_index}",
                period_start=date(2025, month, 1),
                period_end_exclusive=end,
            ),
        )
        if action == "execute"
        else (),
        missing_slots=("time_scope",) if action == "clarify" else (),
    )


class ObservationDrivenPlannerStub:
    """Deterministic substitute: proves the loop mechanism, never model ability A."""

    def __init__(self, env, decide=None):
        self.env, self.decide = env, decide
        self.requests = []

    def propose_next(self, request, *, cancellation):
        env = self.env
        env.budget.reserve_model_step()
        env.producer.require_request(env.h.root_input, request)
        self.requests.append(request)
        env.events.append(("plan", request.step_index))
        if self.decide is not None:
            return self.decide(request, cancellation)
        if request.step_index == 1:
            return _proposal(env, request)
        if request.step_index == 2:
            month = 9 if request.observations[0].points[0].value_decimal < 100 else 11
            return _proposal(env, request, month=month)
        return _proposal(env, request, action="finish")


def _compile_step(env, proposal):
    prepared = prepare_governed_analysis_step_v1(
        proposal,
        root_input=env.h.root_input,
        anchor=env.h.anchor,
        catalog=env.catalog,
        closure=env.closure,
        now=env.h.clock(),
    )
    env.compiled.append(prepared)
    env.events.append(("compile", proposal.step_index))
    return prepared


def _loop(env, *, planner=None, authorize=None, compile_step=None, observe=None, **updates):
    planner = planner or ObservationDrivenPlannerStub(env)

    def observed(result, *, step_index):
        observation = env.producer.observe_scheduled_result(result, step_index=step_index)
        env.observations.append(observation)
        env.events.append(("observe", step_index))
        return observation

    loop = DynamicAnalysisExecutionLoopV1(
        **(
            {
                "anchor": env.h.anchor,
                "artifacts": env.artifacts,
                "planner": planner,
                "budget": env.budget,
                "runtime": env.runtime,
                "compile_step": compile_step or (lambda proposal: _compile_step(env, proposal)),
                "validate_step": lambda step, proposal: require_governed_analysis_step_v1(
                    step, proposal, anchor=env.h.anchor
                ),
                "observe": observe or observed,
                "authorize": authorize or (lambda: None),
                "catalog_entry_refs": (env.h.root_input.query_spec.query_catalog_ref,),
            }
            | updates
        )
    )
    return loop, planner


def _run(loop, env):
    return asyncio.run(loop.run(cancellation=env.h.cancellation))


def _child_batch(env, step):
    evidence = env.resolver.bind_v3(env.access.model_copy(update={"stage": "evidence"}))
    return evidence.resolve(
        step.batch_ref,
        expected_kind="execution-result-batch.v2",
        expected_type=ExecutionResultBatchV2,
    )


def _native_batch(env):
    h = env.h
    return asyncio.run(
        env.executor.execute_v2(
            h.plan,
            h.context,
            {h.plan.nodes[0].node_id: h.child_input},
            h.anchor.runtime_lineage_ref,
            cancellation=h.cancellation,
            loop_budget=env.budget,
        )
    )


def test_actual_synthetic_result_passes_native_scheduler_without_loosening_validation(monkeypatch):
    env = _setup(monkeypatch)
    batch = _native_batch(env)
    assert batch.results[0].status == "ok"
    assert batch.results[0].policy_proof.decision == "filtered"
    assert batch.budget_usage.used_calls == env.budget.snapshot().execution.total_calls == 1


def test_observation_keeps_the_actual_scheduler_result_ref_and_duration(monkeypatch):
    env = _setup(monkeypatch)
    batch = _native_batch(env)
    actual = batch.results[0]
    assert actual.status == "ok" and actual.execution_metrics.duration_ms == 5
    assert actual.to_ref() != env.tool.raw_results[0].to_ref()
    observation = env.producer.observe_scheduled_result(actual, step_index=1)
    assert observation.result_ref == actual.to_ref()
    env.producer.require_observation(observation)


def test_execute_observe_next_actual_query_and_finish_preserve_native_child_receipts(monkeypatch):
    env = _setup(monkeypatch)
    loop, planner = _loop(env)
    outcome = _run(loop, env)
    receipt = outcome.receipt
    assert receipt.stop_reason == "completed" and len(receipt.steps) == 2
    assert receipt.budget.execution.total_calls == 2 and receipt.budget.model_steps_used == 3
    assert [entry[:2] for entry in env.events] == [
        ("plan", 1),
        ("compile", 1),
        ("execute", 1),
        ("observe", 1),
        ("plan", 2),
        ("compile", 2),
        ("execute", 2),
        ("observe", 2),
        ("plan", 3),
    ]
    assert planner.requests[1].observations == (env.observations[0],)
    assert planner.requests[2].observations == tuple(env.observations)
    assert receipt.anchor.root_plan_ref == env.h.anchor.root_plan_ref
    previous = None
    for step, prepared, observation in zip(
        receipt.steps,
        env.compiled,
        env.observations,
        strict=True,
    ):
        batch = _child_batch(env, step)
        require_step_batch(step, batch, previous_budget=previous)
        assert step.plan_ref == prepared.context.control.binding.plan_ref == batch.plan_ref
        assert batch.budget_usage.used_calls == 1
        assert observation.result_ref == batch.results[0].to_ref()
        assert step.plan_ref != receipt.anchor.root_plan_ref
        previous = step.budget
    restored = env.artifacts.resolve(
        outcome.receipt_ref,
        expected_kind="execution-loop-receipt.v1",
        expected_type=ExecutionLoopReceiptV1,
    )
    assert restored == receipt


@pytest.mark.parametrize("scenario,second_month", [("steady", 11), ("drop", 9)])
def test_different_first_results_change_second_real_query_with_a_planner_stub(
    monkeypatch,
    scenario,
    second_month,
):
    env = _setup(monkeypatch, scenario=scenario)
    loop, planner = _loop(env)
    outcome = _run(loop, env)
    assert outcome.receipt.stop_reason == "completed"
    assert [value.query_spec.period_start.month for value in env.tool.calls] == [10, second_month]
    observed = planner.requests[1].observations[0]
    first = _child_batch(env, outcome.receipt.steps[0]).results[0]
    assert observed.points[0].value_decimal == first.payload.observations[0].value_decimal


@pytest.mark.parametrize(
    "action,reason",
    [
        ("finish", "completed"),
        ("clarify", "clarification_required"),
    ],
)
def test_explicit_stop_actions_never_compile_or_dispatch(monkeypatch, action, reason):
    env = _setup(monkeypatch)
    planner = ObservationDrivenPlannerStub(
        env,
        lambda request, _token: _proposal(env, request, action=action),
    )
    outcome = _run(_loop(env, planner=planner)[0], env)
    assert outcome.receipt.stop_reason == reason and outcome.receipt.steps == ()
    assert env.compiled == env.tool.calls == []
    assert outcome.receipt.budget.model_steps_used == 1


def test_same_physical_query_reuses_original_batch_and_stops_without_progress(monkeypatch):
    env = _setup(monkeypatch)

    def same_query(request, _token):
        proposal = _proposal(env, request)
        if request.step_index == 2:
            proposal = proposal.model_copy(
                update={
                    "queries": (proposal.queries[0].model_copy(update={"operation": "aggregate"}),)
                }
            )
        return proposal

    loop, _ = _loop(env, planner=ObservationDrivenPlannerStub(env, same_query))
    outcome = _run(loop, env)
    first, reused = outcome.receipt.steps
    assert outcome.receipt.stop_reason == "no_progress"
    assert reused.status == "reused" and reused.reused_step_index == 1
    assert (reused.plan_ref, reused.batch_ref) == (first.plan_ref, first.batch_ref)
    assert first.budget.execution.total_calls == reused.budget.execution.total_calls == 1
    require_step_batch(reused, _child_batch(env, reused), previous_budget=first.budget)
    assert len(env.tool.calls) == 1 and outcome.receipt.budget.model_steps_used == 2


@pytest.mark.parametrize("limit", ["tools", "models"])
def test_original_run_budget_cannot_reset_on_the_next_proposed_step(monkeypatch, limit):
    updates = {"max_parallel_tools": 1}
    if limit == "tools":
        updates["execution_budget"] = {"max_calls": 1, "max_elapsed_ms": 15000}
    else:
        updates["max_model_steps"] = 1
    env = _setup(monkeypatch, **updates)
    outcome = _run(_loop(env)[0], env)
    assert outcome.receipt.stop_reason == "budget_exhausted"
    assert len(env.tool.calls) == outcome.receipt.budget.execution.total_calls == 1
    assert outcome.receipt.budget.model_steps_used == (2 if limit == "tools" else 1)


def test_expired_root_clock_stops_before_any_planner_or_tool(monkeypatch):
    env = _setup(monkeypatch)
    env.ticks[0] += 15000
    loop, planner = _loop(env)
    outcome = _run(loop, env)
    assert outcome.receipt.stop_reason == "budget_exhausted"
    assert planner.requests == env.tool.calls == []


@pytest.mark.parametrize("check_number,models,tools", [(1, 0, 0), (2, 1, 0), (3, 1, 1)])
def test_authorization_revocation_is_rechecked_before_planning_and_dispatch(
    monkeypatch,
    check_number,
    models,
    tools,
):
    env = _setup(monkeypatch)
    checks = []

    def authorize():
        checks.append(True)
        if len(checks) >= check_number:
            raise PermissionError("synthetic authorization revoked")

    outcome = _run(_loop(env, authorize=authorize)[0], env)
    assert outcome.receipt.stop_reason == "authorization_revoked"
    assert outcome.receipt.budget.model_steps_used == models
    assert len(env.tool.calls) == outcome.receipt.budget.execution.total_calls == tools


def test_cancel_after_planner_wait_never_compiles_or_dispatches(monkeypatch):
    env = _setup(monkeypatch)

    def cancel(request, token):
        token.cancel("OWNER_CANCELLED")
        return _proposal(env, request)

    outcome = _run(_loop(env, planner=ObservationDrivenPlannerStub(env, cancel))[0], env)
    assert outcome.receipt.stop_reason == "cancelled"
    assert env.compiled == env.tool.calls == []


def test_cancel_after_physical_execution_cannot_publish_a_successful_step(monkeypatch):
    env = _setup(monkeypatch)
    env.tool.after_call = lambda token: token.cancel("OWNER_CANCELLED")
    outcome = _run(_loop(env)[0], env)
    assert outcome.receipt.stop_reason == "cancelled"
    assert outcome.receipt.steps[0].status == "cancelled"
    assert outcome.receipt.budget.execution.total_calls == 1
    assert env.observations == []


@pytest.mark.parametrize("kind", ["wrong-step", "out-of-scope", "wrong-observation"])
def test_bad_proposal_is_rejected_before_a_new_tool_call(monkeypatch, kind):
    env = _setup(monkeypatch)

    def invalid(request, _token):
        proposal = _proposal(env, request)
        if kind == "wrong-step":
            return proposal.model_copy(update={"step_index": 2})
        if kind == "out-of-scope":
            return proposal.model_copy(
                update={
                    "queries": (
                        _candidate(
                            env.h.root_input,
                            period_start=date(2024, 10, 1),
                            period_end_exclusive=date(2024, 11, 1),
                        ),
                    )
                }
            )
        if request.step_index == 2:
            return proposal.model_copy(
                update={
                    "observation_refs": (
                        request.observations[0]
                        .to_ref()
                        .model_copy(update={"artifact_hash": "f" * 64}),
                    )
                }
            )
        return proposal

    outcome = _run(_loop(env, planner=ObservationDrivenPlannerStub(env, invalid))[0], env)
    assert outcome.receipt.stop_reason == "invalid_proposal"
    assert len(env.tool.calls) == (1 if kind == "wrong-observation" else 0)


def test_unavailable_planner_has_an_explicit_stop_without_dispatch(monkeypatch):
    env = _setup(monkeypatch)

    def unavailable(_request, _token):
        raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_UNAVAILABLE")

    outcome = _run(_loop(env, planner=ObservationDrivenPlannerStub(env, unavailable))[0], env)
    assert outcome.receipt.stop_reason == "planner_unavailable" and env.tool.calls == []


@pytest.mark.parametrize("part", ["request", "grant", "runtime", "plan"])
def test_compiler_cannot_change_original_request_scope_runtime_or_plan(monkeypatch, part):
    env = _setup(monkeypatch)

    def wrong(proposal):
        prepared = _compile_step(env, proposal)
        if part == "plan":
            return replace(
                prepared, plan=prepared.plan.model_copy(update={"execution_id": "other"})
            )
        binding = prepared.context.control.binding
        if part == "request":
            changes = {
                "request_ref": binding.request_ref.model_copy(update={"agent_run_id": "other"})
            }
        elif part == "grant":
            changes = {
                "scope_grant_ref": binding.scope_grant_ref.model_copy(update={"grant_id": "other"})
            }
        else:
            changes = {
                "runtime_ref": binding.runtime_ref.model_copy(update={"release_id": "other"})
            }
        context = prepared.context.model_copy(
            update={
                "control": prepared.context.control.model_copy(
                    update={"binding": binding.model_copy(update=changes)},
                )
            }
        )
        return replace(prepared, context=context)

    outcome = _run(_loop(env, compile_step=wrong)[0], env)
    assert outcome.receipt.stop_reason == "invalid_proposal" and env.tool.calls == []


def test_observer_cannot_substitute_another_result_ref(monkeypatch):
    env = _setup(monkeypatch)

    def wrong(result, *, step_index):
        observation = env.producer.observe_scheduled_result(result, step_index=step_index)
        return observation.model_copy(
            update={
                "result_ref": result.to_ref().model_copy(
                    update={"artifact_hash": "f" * 64},
                )
            }
        )

    with pytest.raises(ValueError):
        _run(_loop(env, observe=wrong)[0], env)
    assert env.h.cancellation.is_cancelled and env.budget.snapshot().execution.total_calls == 1


@pytest.mark.parametrize("part", ["anchor", "cancellation", "used-budget"])
def test_a_loop_refuses_another_run_budget_or_cancellation_and_any_spent_budget(monkeypatch, part):
    env = _setup(monkeypatch)
    if part == "anchor":
        different = ExecutionLoopAnchorV1.model_validate(
            env.h.anchor.model_dump()
            | {
                "artifact_id": "foreign-anchor",
                "request_ref": env.h.anchor.request_ref.model_copy(
                    update={"agent_run_id": "foreign-run"},
                ),
            }
        )
        budget = ExecutionLoopBudgetV1(
            different,
            cancellation=env.h.cancellation,
            clock=env.h.clock,
            monotonic_ms=lambda: env.ticks[0],
        )
        loop, _ = _loop(env, budget=budget)
        token = env.h.cancellation
    else:
        if part == "used-budget":
            env.budget.reserve_model_step()
        loop, _ = _loop(env)
        token = ExecutionCancellation() if part == "cancellation" else env.h.cancellation
    with pytest.raises(ValueError):
        asyncio.run(loop.run(cancellation=token))
    assert env.tool.calls == []


def test_the_same_loop_instance_cannot_run_again(monkeypatch):
    env = _setup(monkeypatch)
    planner = ObservationDrivenPlannerStub(
        env,
        lambda request, _token: _proposal(env, request, action="finish"),
    )
    loop, _ = _loop(env, planner=planner)
    assert _run(loop, env).receipt.stop_reason == "completed"
    with pytest.raises(ValueError):
        _run(loop, env)
    assert env.budget.snapshot().model_steps_used == 1 and env.tool.calls == []


def test_two_current_queries_share_one_real_plan_batch_then_supply_both_observations(monkeypatch):
    env = _setup(monkeypatch)

    def current_queries(request, _token):
        if request.step_index == 2:
            assert len(request.observations) == 2
            return _proposal(env, request, action="finish")
        september = _proposal(env, request, month=9).queries[0]
        october = (
            _proposal(env, request, month=10)
            .queries[0]
            .model_copy(
                update={"candidate_id": "stub-query:october"},
            )
        )
        return _proposal(env, request).model_copy(update={"queries": (september, october)})

    loop, planner = _loop(env, planner=ObservationDrivenPlannerStub(env, current_queries))
    outcome = _run(loop, env)
    assert outcome.receipt.stop_reason == "completed" and len(outcome.receipt.steps) == 1
    step = outcome.receipt.steps[0]
    batch = _child_batch(env, step)
    prepared = env.compiled[0]
    assert batch.budget_usage.used_calls == outcome.receipt.budget.execution.total_calls == 2
    assert outcome.receipt.budget.model_steps_used == 2
    assert len(prepared.node_contexts) == len(batch.results) == len(env.observations) == 2
    assert [source.query_spec.period_start.month for source in env.tool.calls] == [9, 10]
    assert planner.requests[1].observations == tuple(env.observations)
    for result, observation in zip(batch.results, env.observations, strict=True):
        source = prepared.node_inputs[result.node_ref.node_id]
        context = prepared.node_contexts[result.node_ref.node_id]
        assert result.plan_ref == context.control.binding.plan_ref == step.plan_ref
        assert result.payload.source_query_refs == (source.query_spec.to_ref(),)
        assert observation.result_ref == result.to_ref() and observation.step_index == 1
        assert observation.points[0].value_decimal == result.payload.observations[0].value_decimal
    require_step_batch(step, batch)


@pytest.mark.parametrize(
    "part",
    [
        "payload",
        "provenance",
        "policy",
        "superstep",
        "retry_count",
        "timed_out",
        "cancellation_observed",
    ],
)
def test_native_admission_rejects_well_formed_non_timing_changes(monkeypatch, part):
    env = _setup(monkeypatch)
    actual = _native_batch(env).results[0]
    changes = {}
    if part in {"payload", "provenance"}:
        updates = {"value_decimal": actual.payload.observations[0].value_decimal + 1}
        if part == "provenance":
            provenance = actual.provenance[0].model_copy(update={"connector_version": "other"})
            changes["provenance"] = (provenance,)
            updates = {"source_provenance_refs": (provenance.provenance_hash,)}
        observations = tuple(row.model_copy(update=updates) for row in actual.payload.observations)
        payload = actual.payload.model_copy(update={"observations": observations})
        changes.update(payload=payload, payload_descriptor=describe_inline_payload_v2(payload))
    elif part == "policy":
        changes["policy_proof"] = actual.policy_proof.model_copy(update={"removed_row_count": 1})
    elif part == "superstep":
        changes["node_ref"] = actual.node_ref.model_copy(update={"superstep": 1})
    else:
        changes["execution_metrics"] = actual.execution_metrics.model_copy(
            update={
                part: 1 if part == "retry_count" else True,
            }
        )
    # The envelope is internally valid; the producer's issued-result proof must reject it.
    forged = ToolResultEnvelopeV2.model_validate(actual.model_dump() | changes)
    with pytest.raises(ValueError):
        env.producer.observe_scheduled_result(forged, step_index=1)
    observation = env.producer.observe_scheduled_result(actual, step_index=1)
    env.producer.require_observation(observation)
    assert observation.result_ref == actual.to_ref()


def test_raw_pre_scheduler_ref_cannot_replace_the_admitted_canonical_result(monkeypatch):
    env = _setup(monkeypatch)
    actual = _native_batch(env).results[0]
    raw = env.tool.raw_results[0]
    observation = env.producer.observe_scheduled_result(actual, step_index=1)
    assert observation.result_ref == actual.to_ref() != raw.to_ref()
    with pytest.raises(ValueError):
        env.producer.observe(raw.to_ref(), step_index=1)
    with pytest.raises(ArtifactResolverError):
        env.artifacts.resolve(
            raw.to_ref(),
            expected_kind="tool-result.v2",
            expected_type=ToolResultEnvelopeV2,
        )
