"""One native V2 batch with exact per-node monthly scopes, without database/model I/O."""

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.execution_result_validator import ExecutionResultValidationError
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionPlan, validate_execution_plan_structure
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import ExecutionLoopAnchorV1
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ToolResultEnvelopeV2
from app.tests.test_governed_query_candidate_v1 import _candidate, _compile, _root
from app.tests.test_plan_executor_v2 import V2_NOW, _NodeInput, _V2Tool, _case


class _ScopedTool(_V2Tool):
    def __init__(self, *, failing_month=None, after_call=None):
        super().__init__()
        self.contexts = []
        self.failing_month = failing_month
        self.after_call = after_call

    async def execute_v2(self, node, context, typed_input, *args, **kwargs):
        self.contexts.append(context)
        assert context.control.binding.query_spec_ref == typed_input.query_spec.to_ref()
        assert context.period_start == typed_input.query_spec.period_start
        assert context.period_end == typed_input.query_spec.period_end_exclusive - timedelta(days=1)
        if context.period_start.month == self.failing_month:
            raise RuntimeError("fixture failure")
        result = await super().execute_v2(node, context, _NodeInput(value="1"), *args, **kwargs)
        accepted = ToolResultEnvelopeV2.model_validate(
            result.model_copy(
                update={
                    "requirement_bindings": tuple(
                        item.model_copy(
                            update={
                                "subject_refs": typed_input.analysis_directive.subject_refs,
                            }
                        )
                        for item in result.requirement_bindings
                    ),
                }
            ).model_dump()
        )
        if self.after_call is not None:
            self.after_call()
        return accepted


def _two_periods(monkeypatch, *, revalidate_after=None):
    values = _root(monkeypatch, revalidate_after=revalidate_after)
    root = values[2]
    compiled = tuple(
        _compile(
            values,
            _candidate(
                root,
                candidate_id=f"candidate:{month}",
                period_start=date(2025, month, 1),
                period_end_exclusive=date(2025, month + 1, 1),
            ),
            execution_input_id=f"input:{month}",
        )
        for month in (9, 10)
    )
    children, plans = zip(*compiled)
    nodes = [
        single.nodes[0].model_copy(
            update={
                "inputs": {
                    "execution_input_id": child.execution_input_id,
                    "execution_input_hash": child.content_hash,
                }
            }
        )
        for child, single in zip(children, plans)
    ]
    required = list(dict.fromkeys(r for plan in plans for r in plan.required_evidence_ids))
    plan = validate_execution_plan_structure(
        ExecutionPlan(
            execution_id="execution:two-periods",
            shape="composite",
            nodes=nodes,
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=plans[0].approved_capabilities,
            source_binding_id=root.source_binding.binding_id,
            required_evidence_ids=required,
            requirement_types=plans[0].requirement_types,
            max_calls=2,
            max_elapsed_ms=1000,
        )
    )
    request = RequestRef(
        request_id=root.scope_grant.request_id,
        trace_id=root.scope_grant.trace_id,
        actor_id=root.scope_grant.actor_id,
        workspace=root.scope_grant.workspace,
        agent_run_id="run:two-periods",
        query_envelope_hash=root.query_envelope_ref.artifact_hash,
        context_packet_id="context:two-periods",
        context_packet_revision=1,
    )
    clock = [root.scope_grant.issued_at + timedelta(seconds=1)]

    def context_for(child):
        authority = dict(
            grant=child.scope_grant,
            query_spec=child.query_spec,
            data_profiles=(child.data_profile,),
            source_bindings=(child.source_binding,),
            row_policies=child.row_policy_refs,
            field_policies=child.field_policy_refs,
        )
        binding = bind_execution_plan_v2(
            plan,
            binding_id=f"binding:{child.execution_input_id}",
            request_ref=request,
            runtime_ref=child.runtime_lineage,
            route_plan_id=child.route_plan_ref.artifact_id,
            route_plan_revision=child.route_plan_ref.revision,
            route_plan_hash=child.route_plan_ref.artifact_hash,
            **authority,
        )
        control = build_execution_control_context_v2(
            plan,
            context_id=f"control:{child.execution_input_id}",
            binding=binding,
            validated_at=clock[0],
            **authority,
        )
        return ToolExecutionContextV2(
            control=control,
            effective_query="controlled fixture",
            source_ids=(child.query_spec.source_id,),
            entity_refs=binding.authorized_entity_ids,
            period_start=child.query_spec.period_start,
            period_end=child.query_spec.period_end_exclusive - timedelta(days=1),
        )

    contexts = {node.node_id: context_for(child) for node, child in zip(nodes, children)}
    return SimpleNamespace(
        values=values,
        root=root,
        children=children,
        plan=plan,
        contexts=contexts,
        context=contexts[nodes[0].node_id],
        context_for=context_for,
        clock=clock,
        inputs={node.node_id: child for node, child in zip(nodes, children)},
        lineage=root.runtime_lineage,
        options=ExecutionRunOptions(idempotency_key="two-periods", expected_plan_revision=1),
    )


def _executor(case, tool):
    return PlanExecutor([], tools_v2=[tool], clock=lambda: case.clock[0])


async def _dispatch(case, executor, *, contexts=None):
    return await executor.execute_v2(
        case.plan,
        case.context,
        case.inputs,
        case.lineage,
        node_contexts=case.contexts if contexts is None else contexts,
        idempotency_key=case.options.idempotency_key,
    )


def test_two_period_nodes_use_own_exact_control_in_one_real_scheduler_batch(monkeypatch):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    batch = asyncio.run(_dispatch(case, _executor(case, tool)))
    assert batch.status == "completed"
    assert [result.status for result in batch.results] == ["ok", "ok"]
    assert len({result.plan_ref for result in batch.results}) == 1
    assert batch.plan_ref == case.context.control.binding.plan_ref
    assert {context.period_start for context in tool.contexts} == {
        date(2025, 9, 1),
        date(2025, 10, 1),
    }
    assert batch.budget_usage.used_calls == len(tool.calls) == 2


@pytest.mark.parametrize("mutation", ["swapped", "missing", "extra", "period", "source", "forged"])
def test_invalid_node_scope_map_is_rejected_before_dispatch(monkeypatch, mutation):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    contexts = dict(case.contexts)
    first, second = list(contexts)
    if mutation == "swapped":
        contexts[first], contexts[second] = contexts[second], contexts[first]
    elif mutation == "missing":
        del contexts[second]
    elif mutation == "extra":
        contexts["node:extra"] = contexts[first]
    elif mutation == "period":
        contexts[second] = contexts[second].model_copy(update={"period_start": date(2025, 9, 1)})
    elif mutation == "source":
        contexts[second] = contexts[second].model_copy(update={"source_ids": ("other-source",)})
    else:
        control = contexts[second].control.model_copy(update={"content_hash": "a" * 64})
        contexts[second] = contexts[second].model_copy(update={"control": control})
    with pytest.raises(ValueError):
        asyncio.run(_dispatch(case, _executor(case, tool), contexts=contexts))
    assert not tool.contexts and not tool.calls


def test_same_physical_period_with_different_complete_query_spec_ref_is_rejected(monkeypatch):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    alternate, _ = _compile(
        case.values, _candidate(case.root), execution_input_id="input:alternate"
    )
    assert alternate.query_spec.period_start == case.children[1].query_spec.period_start
    assert alternate.query_spec.to_ref() != case.children[1].query_spec.to_ref()
    contexts = dict(case.contexts)
    contexts[case.plan.nodes[1].node_id] = case.context_for(alternate)
    with pytest.raises(ValueError):
        asyncio.run(_dispatch(case, _executor(case, tool), contexts=contexts))
    assert not tool.contexts


def test_swapping_both_input_and_context_cannot_change_hashed_node_binding(monkeypatch):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    first, second = list(case.inputs)
    inputs = {first: case.inputs[second], second: case.inputs[first]}
    contexts = {first: case.contexts[second], second: case.contexts[first]}
    with pytest.raises(ValueError):
        asyncio.run(
            _executor(case, tool).execute_v2(
                case.plan,
                case.context,
                inputs,
                case.lineage,
                node_contexts=contexts,
            )
        )
    assert not tool.contexts and not tool.calls


def test_valid_control_from_different_grant_is_rejected_before_dispatch(monkeypatch):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    other = _root(monkeypatch, role="viewer")
    child, _ = _compile(other)
    contexts = dict(case.contexts)
    contexts[case.plan.nodes[1].node_id] = case.context_for(child)
    assert contexts[case.plan.nodes[1].node_id].control.grant != case.context.control.grant
    with pytest.raises(ValueError):
        asyncio.run(_dispatch(case, _executor(case, tool), contexts=contexts))
    assert not tool.contexts


def test_terminal_result_uses_failing_nodes_own_context(monkeypatch):
    from app.application.execution import plan_executor as module

    case, tool = _two_periods(monkeypatch), _ScopedTool(failing_month=10)
    original = module._expected_requirement_bindings
    seen = []

    def expected(node, plan, context, **kwargs):
        seen.append((node.node_id, context.control.binding.query_spec_ref))
        return original(node, plan, context, **kwargs)

    monkeypatch.setattr(module, "_expected_requirement_bindings", expected)
    batch = asyncio.run(_dispatch(case, _executor(case, tool)))
    assert [result.status for result in batch.results] == ["ok", "failed"]
    second = case.plan.nodes[1].node_id
    assert (second, case.inputs[second].query_spec.to_ref()) in seen


def test_runtime_replay_hash_includes_complete_per_node_context_map(monkeypatch):
    case, tool = _two_periods(monkeypatch), _ScopedTool()
    runtime = CurrentOrchestrationRuntime(_executor(case, tool), clock=lambda: case.clock[0])

    async def execute():
        kwargs = dict(node_contexts=case.contexts)
        batch = await runtime.execute_v2(
            case.plan, case.context, case.options, case.inputs, case.lineage, **kwargs
        )
        replay = await runtime.execute_v2(
            case.plan, case.context, case.options, case.inputs, case.lineage, **kwargs
        )
        assert replay == batch
        changed = dict(case.contexts)
        second = case.plan.nodes[1].node_id
        changed[second] = changed[second].model_copy(
            update={"effective_query": "different internal context"}
        )
        with pytest.raises(ExecutionResultValidationError, match="IDEMPOTENCY_CONFLICT"):
            await runtime.execute_v2(
                case.plan,
                case.context,
                case.options,
                case.inputs,
                case.lineage,
                node_contexts=changed,
            )

    asyncio.run(execute())
    assert len(tool.calls) == 2


def test_cached_node_contexts_revalidate_authorization_before_return(monkeypatch):
    case = _two_periods(monkeypatch, revalidate_after=timedelta(seconds=2))
    tool = _ScopedTool()
    runtime = CurrentOrchestrationRuntime(_executor(case, tool), clock=lambda: case.clock[0])

    async def execute():
        await runtime.execute_v2(
            case.plan,
            case.context,
            case.options,
            case.inputs,
            case.lineage,
            node_contexts=case.contexts,
        )
        case.clock[0] += timedelta(seconds=2)
        with pytest.raises(ExecutionScopeViolation):
            await runtime.execute_v2(
                case.plan,
                case.context,
                case.options,
                case.inputs,
                case.lineage,
                node_contexts=case.contexts,
            )

    asyncio.run(execute())
    assert len(tool.calls) == 2


def test_shared_budget_keeps_multi_period_nodes_serial_and_rechecks_before_each_dispatch(
    monkeypatch,
):
    case = _two_periods(monkeypatch, revalidate_after=timedelta(seconds=2))
    cancellation = ExecutionCancellation()
    anchor = ExecutionLoopAnchorV1(
        artifact_id="anchor:two-periods",
        request_ref=case.context.control.binding.request_ref,
        root_plan_ref=case.context.control.binding.plan_ref,
        directive_ref=case.root.analysis_directive.to_ref(),
        scope_grant_ref=case.root.scope_grant.to_execution_ref(),
        runtime_lineage_ref=case.lineage,
        execution_budget=dict(max_calls=3, max_elapsed_ms=15000),
        max_model_steps=3,
        max_parallel_tools=1,
        max_evidence_replans=1,
        started_at=case.clock[0],
        deadline_at=case.clock[0] + timedelta(seconds=15),
    )
    budget = ExecutionLoopBudgetV1(
        anchor, cancellation=cancellation, clock=lambda: case.clock[0], monotonic_ms=lambda: 0
    )

    def advance():
        case.clock[0] += timedelta(seconds=2)

    tool = _ScopedTool(after_call=advance)
    executor = PlanExecutor(
        [], tools_v2=[tool], clock=lambda: case.clock[0], monotonic_ms=lambda: 0
    )
    batch = asyncio.run(
        executor.execute_v2(
            case.plan,
            case.context,
            case.inputs,
            case.lineage,
            node_contexts=case.contexts,
            loop_budget=budget,
            cancellation=cancellation,
        )
    )
    assert [result.status for result in batch.results] == ["ok", "denied"]
    assert batch.results[1].error.code == "SCOPE_GRANT_REVALIDATION_REQUIRED"
    assert batch.dependency_summary.max_parallel_nodes == 1
    assert (
        len(tool.calls)
        == batch.budget_usage.used_calls
        == budget.snapshot().execution.total_calls
        == 1
    )


def test_none_omits_new_keyword_for_existing_executor_and_unrelated_typed_input():
    plan, context, lineage, options = _case()
    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    class ExistingExecutor:
        async def execute_v2(
            self,
            plan,
            context,
            node_inputs,
            lineage,
            *,
            idempotency_key,
            execution_round,
            superstep,
            cancellation,
        ):
            return await executor.execute_v2(
                plan,
                context,
                node_inputs,
                lineage,
                idempotency_key=idempotency_key,
                execution_round=execution_round,
                superstep=superstep,
                cancellation=cancellation,
            )

    runtime = CurrentOrchestrationRuntime(ExistingExecutor(), clock=lambda: V2_NOW)
    batch = asyncio.run(
        runtime.execute_v2(plan, context, options, {"analytics": _NodeInput(value="1")}, lineage)
    )
    assert batch.status == "completed" and len(tool.calls) == 1
