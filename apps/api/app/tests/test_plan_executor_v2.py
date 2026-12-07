import asyncio
from datetime import timedelta
from threading import Event

import anyio
import pytest
from pydantic import Field, ValidationError

from app.application.execution.agent_tools import (
    AgentToolV2,
    ToolExecutionContext,
    ToolExecutionContextV2,
    ToolResultEnvelope,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.execution_result_validator import ExecutionResultValidationError
from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    CapabilityRef,
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PolicyProof,
    RequestRef,
    RequirementBinding,
    SourceProvenance,
)
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.agent_run.governed_analytics_policy import P0_SALES_SOURCE_IDS
from app.domain.query_routing.query_envelope import ContractModel
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context
from app.tests.test_governed_monthly_sales_execution import NOW as V2_NOW, _compiled
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation


class _NodeInput(ContractModel):
    value: str = Field(min_length=1)


class _AlternateNodeInput(ContractModel):
    value: str = Field(min_length=1)


class _V2Tool:
    tool_name = "descriptive_analytics"
    capability_ref = CapabilityRef(
        capability_id="descriptive_analytics",
        capability_version="v2",
        adapter_id="test-v2-tool",
        adapter_version="v1",
    )

    def __init__(
        self,
        *,
        delay_seconds: float = 0,
        raises: bool = False,
        tamper_request: bool = False,
        block_until_cancel: bool = False,
    ) -> None:
        self.calls: list[tuple[_NodeInput, RuntimeLineageRefV1, ExecutionCancellation]] = []
        self.delay_seconds = delay_seconds
        self.raises = raises
        self.tamper_request = tamper_request
        self.block_until_cancel = block_until_cancel
        self.cancel_callback_reasons: list[str | None] = []
        self.cancel_released = Event()

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2:
        assert isinstance(typed_input, _NodeInput)
        self.calls.append((typed_input, runtime_lineage_ref, cancellation))
        if self.block_until_cancel:

            def observe_cancel() -> None:
                self.cancel_callback_reasons.append(cancellation.reason_code)
                self.cancel_released.set()

            cancellation.register_cancel_callback(observe_cancel)
            await anyio.to_thread.run_sync(
                self.cancel_released.wait,
                2,
                abandon_on_cancel=True,
            )
        if self.delay_seconds:
            await anyio.sleep(self.delay_seconds)
        if self.raises:
            raise RuntimeError("private V2 provider details")
        request_ref = context.control.binding.request_ref
        if self.tamper_request:
            request_ref = request_ref.model_copy(update={"agent_run_id": "run-other"})
        payload = AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="orders", value=typed_input.value),),
            row_count=1,
        )
        binding = context.control.binding
        requirement_bindings = tuple(
            RequirementBinding(
                requirement_id=requirement_id,
                evidence_kind=context.control.plan.requirement_types.get(
                    requirement_id, "unspecified"
                ),
                subject_refs=tuple(node.entity_refs or context.entity_refs),
            )
            for requirement_id in node.requirement_ids
        )
        return ToolResultEnvelopeV2(
            tool_call_id=f"call-{node.node_id}",
            idempotency_key=f"{idempotency_key}:{node.node_id}:attempt-1",
            request_ref=request_ref,
            plan_ref=context.control.binding.plan_ref,
            scope_grant_ref=binding.scope_grant_ref,
            runtime_lineage_ref=runtime_lineage_ref,
            node_ref=NodeRef(
                node_id=node.node_id,
                attempt=1,
                execution_round=execution_round,
                superstep=superstep,
            ),
            capability_ref=self.capability_ref,
            status="ok",
            requirement_bindings=requirement_bindings,
            policy_proof=PolicyProof(
                grant_id=binding.scope_grant_ref.grant_id,
                grant_version=binding.scope_grant_ref.grant_version,
                grant_hash=binding.scope_grant_ref.grant_hash,
                authorized_capability_id=self.capability_ref.capability_id,
                authorized_source_ids=binding.authorized_source_ids,
                authorized_entity_refs=binding.authorized_entity_ids,
                decision="filtered",
                row_policy_refs=tuple(item.artifact_id for item in binding.row_policy_refs),
                field_policy_refs=tuple(item.artifact_id for item in binding.field_policy_refs),
                output_classification="confidential",
                policy_snapshot_version=runtime_lineage_ref.policy_snapshot_version,
            ),
            provenance=(
                SourceProvenance(
                    source_kind="analytics_snapshot",
                    source_id=node.source_ids[0],
                    source_version="snapshot-v2",
                    release_id=runtime_lineage_ref.release_id,
                    snapshot_id="snapshot-v2",
                    connector_id="test-v2-tool",
                    connector_version="v1",
                    data_profile_id=runtime_lineage_ref.runtime_data_profile_refs[0].artifact_id,
                    data_profile_version="p0-sales-test-v1",
                    retrieved_at=NOW,
                ),
            ),
            freshness=Freshness(status="known", data_as_of=NOW),
            payload_descriptor=describe_inline_payload_v2(payload),
            payload=payload,
            limitation_codes=("POLICY_FILTER_COUNTS_UNAVAILABLE",),
            execution_metrics=ExecutionMetrics(
                started_at=NOW,
                completed_at=NOW,
                duration_ms=0,
            ),
        )


class _CapacityLimitedV2Tool(_V2Tool):
    def __init__(self, *, delay_seconds: float) -> None:
        super().__init__()
        self._delay_seconds = delay_seconds
        self._capacity = anyio.Semaphore(1)
        self.active_calls = 0
        self.max_active_calls = 0

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2:
        async with self._capacity:
            self.active_calls += 1
            self.max_active_calls = max(self.max_active_calls, self.active_calls)
            try:
                await anyio.sleep(self._delay_seconds)
                return await super().execute_v2(
                    node,
                    context,
                    typed_input,
                    runtime_lineage_ref,
                    cancellation,
                    idempotency_key=idempotency_key,
                    execution_round=execution_round,
                    superstep=superstep,
                )
            finally:
                self.active_calls -= 1


class _V1Tool:
    tool_name = "descriptive_analytics"

    def __init__(self) -> None:
        self.calls = 0

    async def execute(
        self, node: ExecutionNode, context: ToolExecutionContext
    ) -> ToolResultEnvelope:
        self.calls += 1
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status="ok",
            source_versions={"analytics": "snapshot-v1"},
            permission_scope=context.role,
            typed_payload=AggregateMetricsPayload(
                metrics=(AggregateMetric(metric_id="orders", value=1),),
                row_count=1,
            ),
        )


class _UnavailablePreciseTimeV2Tool(_V2Tool):
    supports_timezone_aware_datetime_parameters = False


def _case(
    nodes: list[ExecutionNode] | None = None,
    *,
    execution_id: str = "exec-v2-1",
    max_elapsed_ms: int = 1_000,
    context_source_ids: tuple[str, ...] = P0_SALES_SOURCE_IDS,
):
    compiled = _compiled()
    resolved_nodes = nodes or [
        ExecutionNode(
            node_id="analytics",
            tool_name="descriptive_analytics",
            capability_id="descriptive_analytics",
            requirement_ids=["data"],
            source_ids=P0_SALES_SOURCE_IDS,
        )
    ]
    plan = ExecutionPlan(
        execution_id=execution_id,
        shape="single" if len(resolved_nodes) == 1 else "composite",
        nodes=resolved_nodes,
        dependencies={node.node_id: list(node.depends_on) for node in resolved_nodes},
        approved_capabilities=["descriptive_analytics"],
        source_binding_id=compiled.source_binding.binding_id,
        required_evidence_ids=sorted(
            {item for node in resolved_nodes for item in node.requirement_ids}
        ),
        requirement_types={"data": "aggregate_metric"},
        max_calls=max(1, len(resolved_nodes)),
        max_elapsed_ms=max_elapsed_ms,
    )
    request = RequestRef(
        request_id=compiled.scope_grant.request_id,
        trace_id=compiled.scope_grant.trace_id,
        agent_run_id="run:p0-sales-v2",
        actor_id=compiled.scope_grant.actor_id,
        workspace=compiled.scope_grant.workspace,
        query_envelope_hash="a" * 64,
        context_packet_id="context:p0-sales-v2",
        context_packet_revision=1,
    )
    binding = bind_execution_plan_v2(
        plan,
        binding_id=f"binding:{execution_id}",
        grant=compiled.scope_grant,
        request_ref=request,
        runtime_ref=compiled.runtime_lineage,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        route_plan_id="route:p0-sales-v2",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
    )
    control = build_execution_control_context_v2(
        plan,
        context_id=f"context:{execution_id}",
        binding=binding,
        grant=compiled.scope_grant,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        validated_at=V2_NOW,
    )
    context = ToolExecutionContextV2(
        control=control,
        effective_query="safe test query",
        source_ids=context_source_ids,
    )
    lineage = compiled.runtime_lineage
    options = ExecutionRunOptions(
        idempotency_key="shared-key",
        expected_plan_revision=plan.revision,
    )
    return plan, context, lineage, options


def test_execute_v2_injects_exact_frozen_input_lineage_and_cancellation() -> None:
    plan, context, lineage, options = _case()
    typed_input = _NodeInput(value="1")
    cancellation = ExecutionCancellation()
    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {"analytics": typed_input},
            lineage,
            idempotency_key=options.idempotency_key,
            cancellation=cancellation,
        )
    )

    assert isinstance(tool, AgentToolV2)
    assert tool.calls == [(typed_input, lineage, cancellation)]
    assert isinstance(batch, ExecutionResultBatchV2)
    assert batch.results[0].request_ref == context.control.binding.request_ref
    assert batch.results[0].runtime_lineage_ref == lineage
    assert batch.results[0].requirement_bindings[0].requirement_id == "data"


def test_v2_context_and_execute_v2_reject_v1_control_before_replay() -> None:
    plan, context, lineage, options = _case()
    v1_plan = bound_plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )
    v1_context = tool_context(v1_plan)
    with pytest.raises(ValidationError):
        ToolExecutionContextV2(
            control=v1_context.control,
            effective_query="cross-schema",
        )

    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)
    runtime = CurrentOrchestrationRuntime(executor, clock=lambda: V2_NOW)

    async def run() -> None:
        await runtime.execute_v2(
            plan,
            context,
            options,
            {"analytics": _NodeInput(value="1")},
            lineage,
        )
        with pytest.raises(TypeError, match="ToolExecutionContextV2"):
            await runtime.execute_v2(
                plan,
                v1_context,  # type: ignore[arg-type]
                options,
                {"analytics": _NodeInput(value="1")},
                lineage,
            )
        with pytest.raises(TypeError, match="ToolExecutionContextV2"):
            await executor.execute_v2(
                plan,
                v1_context,  # type: ignore[arg-type]
                {"analytics": _NodeInput(value="1")},
                lineage,
            )

    asyncio.run(run())
    assert len(tool.calls) == 1


def test_execute_v2_enforces_v2_scope_gate_before_tool_invocation() -> None:
    plan, context, lineage, _ = _case(context_source_ids=("forged-source",))
    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {"analytics": _NodeInput(value="1")},
            lineage,
        )
    )

    assert tool.calls == []
    assert batch.results[0].status == "denied"
    assert batch.results[0].error is not None
    assert batch.results[0].error.code == "SOURCE_SCOPE_MISMATCH"


def test_execute_v2_rejects_missing_mutable_or_tampered_node_inputs_before_tool() -> None:
    plan, context, lineage, _ = _case()
    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    invalid_inputs = (
        {},
        {"analytics": {"value": "1"}},
        {"analytics": _NodeInput(value="1").model_copy(update={"value": ""})},
    )
    for node_inputs in invalid_inputs:
        with pytest.raises(ValueError, match="node input"):
            asyncio.run(executor.execute_v2(plan, context, node_inputs, lineage))

    assert tool.calls == []


def test_execute_v2_rejects_reordered_unplanned_or_duplicate_report_inputs_before_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, report_plan, policy, _, common = _standard_report_compilation(monkeypatch, "day")
    _, grant, runtime, row_refs, field_refs = common
    first = compilation.inputs[0]
    request = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:standard-sales-report",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=report_plan.query_envelope_ref.artifact_hash,
        context_packet_id="context:standard-sales-report",
        context_packet_revision=1,
    )
    binding = bind_execution_plan_v2(
        compilation.plan,
        binding_id="binding:standard-sales-report",
        grant=grant,
        request_ref=request,
        runtime_ref=runtime,
        query_spec=first.query_spec,
        data_profiles=(first.data_profile,),
        source_bindings=(first.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        route_plan_id=report_plan.route_plan_ref.artifact_id,
        route_plan_revision=report_plan.route_plan_ref.revision,
        route_plan_hash=report_plan.route_plan_ref.artifact_hash,
    )
    control = build_execution_control_context_v2(
        compilation.plan,
        context_id="control:standard-sales-report",
        binding=binding,
        grant=grant,
        query_spec=first.query_spec,
        data_profiles=(first.data_profile,),
        source_bindings=(first.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        validated_at=grant.issued_at,
    )
    context = ToolExecutionContextV2(
        control=control,
        effective_query="governed sales daily report",
        source_ids=first.resolved_policies.source_ids,
        entity_refs=first.resolved_policies.entity_ids,
        period_start=policy.primary_window.start_at.date(),
        period_end=(policy.primary_window.end_at_exclusive - timedelta(microseconds=1)).date(),
    )
    executor = PlanExecutor([], tools_v2=[_V2Tool()], clock=lambda: grant.issued_at)
    ordered = compilation.node_inputs
    items = list(ordered.items())
    invalid = (
        dict(items[:-1]),
        dict(reversed(items)),
        {**ordered, items[1][0]: items[0][1]},
    )
    for node_inputs in invalid:
        with pytest.raises(ValueError, match="node input|report"):
            asyncio.run(
                executor.execute_v2(
                    compilation.plan,
                    context,
                    node_inputs,
                    runtime,
                )
            )

    unavailable = _UnavailablePreciseTimeV2Tool()
    unavailable_executor = PlanExecutor(
        [],
        tools_v2=[unavailable],
        clock=lambda: grant.issued_at,
    )
    batch = asyncio.run(
        unavailable_executor.execute_v2(
            compilation.plan,
            context,
            ordered,
            runtime,
        )
    )
    assert unavailable.calls == []
    assert {item.status for item in batch.results} == {"denied"}
    assert {item.error.code for item in batch.results if item.error is not None} == {
        "PRECISE_DATETIME_UNAVAILABLE"
    }


@pytest.mark.parametrize(
    ("tool", "cancelled", "expected_status", "expected_code"),
    [
        (_V2Tool(raises=True), False, "failed", "TOOL_EXECUTION_FAILED"),
        (_V2Tool(block_until_cancel=True), False, "timeout", "TOOL_TIMEOUT"),
        (_V2Tool(), True, "cancelled", "OWNER_CANCELLED"),
        (_V2Tool(tamper_request=True), False, "failed", "TOOL_RESULT_VALIDATION_FAILED"),
    ],
)
def test_execute_v2_seals_safe_failure_timeout_cancel_and_validation_envelopes(
    tool: _V2Tool,
    cancelled: bool,
    expected_status: str,
    expected_code: str,
) -> None:
    plan, context, lineage, _ = _case()
    if expected_status == "timeout":
        plan, context, lineage, _ = _case(max_elapsed_ms=100)
    cancellation = ExecutionCancellation()
    if cancelled:
        cancellation.cancel("OWNER_CANCELLED")
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {"analytics": _NodeInput(value="1")},
            lineage,
            cancellation=cancellation,
        )
    )

    result = batch.results[0]
    assert result.status == expected_status
    assert result.error is not None and result.error.code == expected_code
    assert result.payload is None
    assert "private V2 provider details" not in batch.model_dump_json()
    if expected_status == "timeout":
        assert tool.cancel_callback_reasons == ["TOOL_TIMEOUT"]
        assert tool.cancel_released.is_set()
        assert result.payload_descriptor.payload_kind == "analytics_data_view.v1"


def test_execute_v2_normalizes_provider_error_after_inflight_cancel() -> None:
    plan, context, lineage, _ = _case()
    cancellation = ExecutionCancellation()
    tool = _V2Tool(block_until_cancel=True, raises=True)
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    async def execute_and_cancel() -> ExecutionResultBatchV2:
        async def cancel_after_provider_starts() -> None:
            while not tool.calls:
                await anyio.sleep(0)
            cancellation.cancel("OWNER_CANCELLED")

        async with anyio.create_task_group() as task_group:
            task_group.start_soon(cancel_after_provider_starts)
            return await executor.execute_v2(
                plan,
                context,
                {"analytics": _NodeInput(value="1")},
                lineage,
                cancellation=cancellation,
            )

    batch = asyncio.run(execute_and_cancel())

    result = batch.results[0]
    assert result.status == "cancelled"
    assert result.error is not None and result.error.code == "OWNER_CANCELLED"
    assert cancellation.reason_code == "OWNER_CANCELLED"
    assert tool.cancel_callback_reasons == ["OWNER_CANCELLED"]
    assert tool.cancel_released.is_set()
    assert "private V2 provider details" not in batch.model_dump_json()


def test_current_runtime_v2_replays_exact_closure_and_rejects_input_conflict() -> None:
    plan, context, lineage, options = _case()
    v1_tool = _V1Tool()
    v2_tool = _V2Tool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([v1_tool], tools_v2=[v2_tool], clock=lambda: V2_NOW),
        clock=lambda: V2_NOW,
    )

    async def run():
        v1_plan = bound_plan(
            [
                ExecutionNode(
                    node_id="analytics",
                    tool_name="descriptive_analytics",
                    requirement_ids=["data"],
                    source_ids=("sales_smoke",),
                )
            ],
            now=V2_NOW,
        )
        v1_context = tool_context(v1_plan, validated_at=V2_NOW)
        v1 = await runtime.execute(v1_plan, v1_context, options)
        first = await runtime.execute_v2(
            plan, context, options, {"analytics": _NodeInput(value="1")}, lineage
        )
        replay = await runtime.execute_v2(
            plan, context, options, {"analytics": _NodeInput(value="1")}, lineage
        )
        with pytest.raises(
            ExecutionResultValidationError,
            match="IDEMPOTENCY_CONFLICT",
        ):
            await runtime.execute_v2(
                plan, context, options, {"analytics": _NodeInput(value="2")}, lineage
            )
        return v1, first, replay

    v1, first, replay = asyncio.run(run())

    assert v1.schema_version != first.schema_version
    assert first == replay
    assert v1_tool.calls == 1
    assert len(v2_tool.calls) == 1


def test_current_runtime_v2_rejects_all_idempotency_closure_conflicts() -> None:
    plan, context, lineage, options = _case()
    tool = _V2Tool()
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW),
        clock=lambda: V2_NOW,
    )
    different_plan, different_context, _, _ = _case(execution_id="exec-v2-other")
    different_context_value = context.model_copy(update={"effective_query": "different query"})
    different_runtime = RuntimeLineageRefV1.build(
        release_id="rel-other",
        runtime_data_profile_refs=lineage.runtime_data_profile_refs,
        capability_registry_version=lineage.capability_registry_version,
        source_binding_versions=lineage.source_binding_versions,
        policy_snapshot_version=lineage.policy_snapshot_version,
    )

    async def run() -> None:
        await runtime.execute_v2(
            plan,
            context,
            options,
            {"analytics": _NodeInput(value="1")},
            lineage,
        )
        conflicts = (
            (plan, context, options, {"analytics": _NodeInput(value="2")}, lineage),
            (
                plan,
                context,
                options,
                {"analytics": _AlternateNodeInput(value="1")},
                lineage,
            ),
            (
                plan,
                context,
                options.model_copy(update={"execution_round": 2}),
                {"analytics": _NodeInput(value="1")},
                lineage,
            ),
            (
                plan,
                context,
                options,
                {"analytics": _NodeInput(value="1")},
                different_runtime,
            ),
            (
                different_plan,
                different_context,
                options,
                {"analytics": _NodeInput(value="1")},
                lineage,
            ),
            (
                plan,
                different_context_value,
                options,
                {"analytics": _NodeInput(value="1")},
                lineage,
            ),
        )
        for candidate in conflicts:
            with pytest.raises(
                ExecutionResultValidationError,
                match="IDEMPOTENCY_CONFLICT",
            ):
                await runtime.execute_v2(*candidate)

    asyncio.run(run())

    assert len(tool.calls) == 1


def test_execute_v2_rejects_runtime_lineage_not_bound_to_current_context() -> None:
    plan, context, lineage, _ = _case()
    tool = _V2Tool()
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)
    wrong = RuntimeLineageRefV1.build(
        release_id="rel-other",
        runtime_data_profile_refs=lineage.runtime_data_profile_refs,
        capability_registry_version=lineage.capability_registry_version,
        source_binding_versions=lineage.source_binding_versions,
        policy_snapshot_version=lineage.policy_snapshot_version,
    )

    with pytest.raises(ValueError, match="runtime lineage"):
        asyncio.run(
            executor.execute_v2(
                plan,
                context,
                {"analytics": _NodeInput(value="1")},
                wrong,
            )
        )
    assert tool.calls == []


def test_execute_v2_reuses_dependency_scheduler_and_blocks_downstream_tool() -> None:
    first = ExecutionNode(
        node_id="first",
        tool_name="descriptive_analytics",
        requirement_ids=["data"],
        source_ids=("sales_smoke",),
    )
    second = ExecutionNode(
        node_id="second",
        tool_name="descriptive_analytics",
        requirement_ids=["data"],
        depends_on=["first"],
        source_ids=("sales_smoke",),
    )
    first = first.model_copy(update={"source_ids": P0_SALES_SOURCE_IDS})
    second = second.model_copy(update={"source_ids": P0_SALES_SOURCE_IDS})
    plan, context, lineage, _ = _case([first, second])
    tool = _V2Tool(raises=True)
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {"first": _NodeInput(value="1"), "second": _NodeInput(value="2")},
            lineage,
        )
    )

    assert [item.status for item in batch.results] == ["failed", "denied"]
    assert batch.results[1].error is not None
    assert batch.results[1].error.code == "DEPENDENCY_UNAVAILABLE"
    assert len(tool.calls) == 1


def test_execute_v2_timeout_cancels_shared_token_for_parallel_providers() -> None:
    nodes = [
        ExecutionNode(
            node_id=node_id,
            tool_name="descriptive_analytics",
            requirement_ids=["data"],
            source_ids=P0_SALES_SOURCE_IDS,
        )
        for node_id in ("first", "second")
    ]
    plan, context, lineage, _ = _case(nodes, max_elapsed_ms=100)
    cancellation = ExecutionCancellation()
    tool = _V2Tool(block_until_cancel=True)
    executor = PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW)

    batch = asyncio.run(
        executor.execute_v2(
            plan,
            context,
            {node.node_id: _NodeInput(value=node.node_id) for node in nodes},
            lineage,
            cancellation=cancellation,
        )
    )

    statuses = {item.status for item in batch.results}
    assert "timeout" in statuses
    assert statuses <= {"timeout", "cancelled"}
    assert cancellation.reason_code == "TOOL_TIMEOUT"
    assert tool.cancel_callback_reasons == ["TOOL_TIMEOUT", "TOOL_TIMEOUT"]


def test_execute_v2_composite_budget_allows_capacity_queued_nodes_to_complete() -> None:
    nodes = [
        ExecutionNode(
            node_id=node_id,
            tool_name="descriptive_analytics",
            requirement_ids=["data"],
            source_ids=P0_SALES_SOURCE_IDS,
        )
        for node_id in ("first", "second", "third")
    ]
    plan, context, lineage, _ = _case(nodes, max_elapsed_ms=500)
    tool = _CapacityLimitedV2Tool(delay_seconds=0.04)

    batch = asyncio.run(
        PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW).execute_v2(
            plan,
            context,
            {node.node_id: _NodeInput(value=node.node_id) for node in nodes},
            lineage,
        )
    )

    assert [item.status for item in batch.results] == ["ok", "ok", "ok"]
    assert tool.max_active_calls == 1
    assert batch.budget_usage.elapsed_ms >= 100


def test_execute_v2_composite_budget_cancels_capacity_queue_at_total_deadline() -> None:
    nodes = [
        ExecutionNode(
            node_id=node_id,
            tool_name="descriptive_analytics",
            requirement_ids=["data"],
            source_ids=P0_SALES_SOURCE_IDS,
        )
        for node_id in ("first", "second", "third")
    ]
    plan, context, lineage, _ = _case(nodes, max_elapsed_ms=150)
    cancellation = ExecutionCancellation()
    tool = _CapacityLimitedV2Tool(delay_seconds=0.1)

    batch = asyncio.run(
        PlanExecutor([], tools_v2=[tool], clock=lambda: V2_NOW).execute_v2(
            plan,
            context,
            {node.node_id: _NodeInput(value=node.node_id) for node in nodes},
            lineage,
            cancellation=cancellation,
        )
    )

    assert batch.results[0].status == "ok"
    assert "timeout" in {item.status for item in batch.results[1:]}
    assert cancellation.reason_code == "TOOL_TIMEOUT"
