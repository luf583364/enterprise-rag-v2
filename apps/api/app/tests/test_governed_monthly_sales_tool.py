from __future__ import annotations

import inspect
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.application.execution.agent_tools import AgentToolV2, ToolExecutionContextV2
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.governed_monthly_sales_execution import (
    GovernedMonthlySalesAggregateRowV1,
)
from app.application.execution.governed_monthly_sales_tool import (
    GovernedMonthlySalesToolError,
    GovernedMonthlySalesToolV2,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.evidence_v2 import (
    EvidenceCandidateV2,
    GovernedEvidenceBundleV2,
    GovernedEvidenceItemV2,
    RequirementCoverageV2,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    DependencySummary,
    RequestRef,
)
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    derive_batch_status_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.db.catalog import QueryCatalog, build_p0_sales_analytics_catalog
from app.domain.db.sql_builder import SqlQuery
from app.tests.test_governed_monthly_sales_execution import NOW, _compiled, _row


class RecordingExecutor:
    def __init__(self, rows: list[object]) -> None:
        self.rows = rows
        self.calls: list[SqlQuery] = []
        self.tokens: list[object] = []
        self.driver_cancellations: list[str] = []

    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: object | None = None,
    ) -> list[list]:
        self.calls.append(query)
        self.tokens.append(cancellation_token)
        if cancellation_token is not None:
            cancellation_token.register_cancel_callback(
                lambda: self.driver_cancellations.append("driver-cancelled")
            )
        return self.rows  # type: ignore[return-value]


class LeakingExecutor(RecordingExecutor):
    def execute(
        self,
        query: SqlQuery,
        *,
        cancellation_token: object | None = None,
    ) -> list[list]:
        self.calls.append(query)
        self.tokens.append(cancellation_token)
        raise RuntimeError("SELECT PHONE FROM DISSUSER.OR_ORDER via oracle")


def _runtime_fixture():
    compiled = _compiled()
    node = ExecutionNode(
        node_id="node:p0-monthly-sales",
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        requirement_ids=["requirement:p0-monthly-sales"],
        source_ids=compiled.resolved_policies.source_ids,
        entity_refs=compiled.resolved_policies.entity_ids,
    )
    plan = ExecutionPlan(
        execution_id="execution:p0-monthly-sales",
        shape="single",
        nodes=[node],
        dependencies={node.node_id: []},
        approved_capabilities=["descriptive_analytics"],
        source_binding_id=compiled.source_binding.binding_id,
        required_evidence_ids=["requirement:p0-monthly-sales"],
        requirement_types={"requirement:p0-monthly-sales": "aggregate_metric"},
        max_calls=1,
        max_elapsed_ms=compiled.query_spec.budget.timeout_ms,
    )
    request_ref = RequestRef(
        request_id=compiled.scope_grant.request_id,
        trace_id=compiled.scope_grant.trace_id,
        agent_run_id="run:p0-monthly-sales",
        actor_id=compiled.scope_grant.actor_id,
        workspace=compiled.scope_grant.workspace,
        query_envelope_hash="a" * 64,
        context_packet_id="context:p0-monthly-sales",
        context_packet_revision=1,
    )
    binding = bind_execution_plan_v2(
        plan,
        binding_id="execution-binding:p0-monthly-sales",
        grant=compiled.scope_grant,
        request_ref=request_ref,
        runtime_ref=compiled.runtime_lineage,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        route_plan_id="route:p0-monthly-sales",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
    )
    control = build_execution_control_context_v2(
        plan,
        context_id="execution-context:p0-monthly-sales",
        binding=binding,
        grant=compiled.scope_grant,
        query_spec=compiled.query_spec,
        data_profiles=(compiled.data_profile,),
        source_bindings=(compiled.source_binding,),
        row_policies=(compiled.row_policy,),
        field_policies=(compiled.field_policy,),
        validated_at=NOW,
    )
    context = ToolExecutionContextV2(
        control=control,
        effective_query="monthly governed sales",
        source_ids=compiled.resolved_policies.source_ids,
        entity_refs=compiled.resolved_policies.entity_ids,
        period_start=date(2022, 6, 1),
        period_end=date(2022, 7, 31),
    )
    catalog = build_p0_sales_analytics_catalog(
        profile=compiled.data_profile,
        grant=compiled.scope_grant,
    )
    return compiled, node, context, catalog


async def _execute(
    executor: RecordingExecutor,
    *,
    compiled=None,
    node=None,
    context=None,
    catalog: QueryCatalog | None = None,
    cancellation: ExecutionCancellation | None = None,
):
    base_compiled, base_node, base_context, base_catalog = _runtime_fixture()
    resolved = compiled or base_compiled
    resolved_node = node or base_node
    resolved_context = context or base_context
    tool = GovernedMonthlySalesToolV2(
        catalog=catalog or base_catalog,
        executor=executor,
        clock=lambda: NOW,
        monotonic_clock_ns=lambda: 1_000_000,
    )
    result = await tool.execute_v2(
        resolved_node,
        resolved_context,
        resolved,
        resolved.runtime_lineage,
        cancellation or ExecutionCancellation(),
        idempotency_key="idem:p0-monthly-sales",
        execution_round=1,
        superstep=0,
    )
    return tool, result


def _batch_from_tool_result(envelope: ToolResultEnvelopeV2) -> ExecutionResultBatchV2:
    results = (envelope,)
    return ExecutionResultBatchV2(
        batch_id="batch:real-governed-monthly-sales-tool",
        idempotency_key="batch:real-governed-monthly-sales-tool",
        request_ref=envelope.request_ref,
        plan_ref=envelope.plan_ref,
        scope_grant_ref=envelope.scope_grant_ref,
        runtime_lineage_ref=envelope.runtime_lineage_ref,
        execution_round=1,
        superstep=0,
        status=derive_batch_status_v2(results),
        results=results,
        dependency_summary=DependencySummary(
            total_nodes=1,
            terminal_nodes=1,
            dependency_blocked_nodes=0,
            max_parallel_nodes=1,
        ),
        budget_usage=BudgetUsage(
            max_calls=1,
            used_calls=1,
            max_elapsed_ms=5_000,
            elapsed_ms=1,
        ),
        failure_summary=summarize_failures_v2(results),
        content_summary=summarize_content_v2(results),
        started_at=NOW,
        completed_at=NOW,
    )


@pytest.mark.anyio
async def test_tool_executes_once_and_seals_six_decimal_null_safe_metrics() -> None:
    oracle_row = list(_row().model_dump().values())
    oracle_row[0] = "2022-06"
    oracle_row[1] = 3
    oracle_row[2] = "120.50"
    oracle_row[4] = 1
    oracle_row[5] = "20.00"
    oracle_row[6] = "18.00"
    executor = RecordingExecutor([oracle_row])
    cancellation = ExecutionCancellation()
    compiled, _, _, _ = _runtime_fixture()

    tool, result = await _execute(
        executor,
        compiled=compiled,
        cancellation=cancellation,
    )

    assert isinstance(tool, AgentToolV2)
    assert tool.capability_ref.capability_id == "descriptive_analytics"
    assert tool.capability_ref.capability_version == "v2"
    assert len(executor.calls) == 1
    assert executor.tokens == [cancellation]
    assert tuple(executor.calls[0].columns) != tuple(
        GovernedMonthlySalesAggregateRowV1.model_fields
    )
    assert all(len(value.encode("ascii")) <= 30 for value in executor.calls[0].columns)
    assert result.status == "ok"
    assert result.request_ref.request_id == compiled.scope_grant.request_id
    assert result.runtime_lineage_ref == compiled.runtime_lineage
    assert result.capability_ref == tool.capability_ref
    assert result.policy_proof.row_policy_refs == (compiled.row_policy.policy_id,)
    assert result.policy_proof.field_policy_refs == (compiled.field_policy.policy_id,)
    assert result.temporal_scope.period_start == date(2022, 6, 1)
    assert result.temporal_scope.period_end == date(2022, 7, 31)
    assert result.freshness.data_as_of == compiled.data_profile.data_as_of
    assert isinstance(result.payload, AnalyticsDataViewPayloadV1)
    assert len(result.payload.observations) == 6
    metrics = {item.metric_id: item for item in result.payload.observations}
    assert metrics["sales_amount_total"].value_decimal == Decimal("120.50")
    assert metrics["sales_actual_payable_total"].value_decimal is None
    assert metrics["sales_actual_payable_total"].null_state == "missing"
    assert "POLICY_FILTER_COUNTS_UNAVAILABLE" in result.limitation_codes
    assert result.provenance[0].provenance_hash in (
        metrics["sales_amount_total"].source_provenance_refs
    )


@pytest.mark.anyio
async def test_real_oracle_integer_shape_is_losslessly_normalized_to_decimal() -> None:
    executor = RecordingExecutor([["2022-06", 3, 120, 110, 1, 20, 18]])

    _, result = await _execute(executor)

    assert isinstance(result.payload, AnalyticsDataViewPayloadV1)
    metrics = {item.metric_id: item.value_decimal for item in result.payload.observations}
    assert metrics == {
        "sales_order_count": Decimal("3"),
        "sales_amount_total": Decimal("120"),
        "sales_actual_payable_total": Decimal("110"),
        "locked_sales_order_count": Decimal("1"),
        "locked_sales_amount_total": Decimal("20"),
        "locked_sales_actual_payable_total": Decimal("18"),
    }


@pytest.mark.anyio
async def test_real_tool_envelope_governance_codes_do_not_limit_complete_count_evidence() -> None:
    compiled, _, _, _ = _runtime_fixture()
    _, envelope = await _execute(RecordingExecutor([["2022-06", 3, 120, 110, 1, 20, 18]]))
    assert "POLICY_FILTER_COUNTS_UNAVAILABLE" in envelope.limitation_codes
    assert "SOURCE_CURRENCY_UNCONFIRMED" in envelope.limitation_codes
    batch = _batch_from_tool_result(envelope)
    observation = next(
        item for item in envelope.payload.observations if item.metric_id == "sales_order_count"
    )
    assert observation.limitation_codes == ()
    candidate = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id=observation.observation_id,
        query_spec=compiled.query_spec,
        requirement_id="requirement:p0-monthly-sales",
        candidate_id="candidate:real-tool:complete-count",
    )
    evidence_id = "evidence:real-tool:complete-count"
    item = GovernedEvidenceItemV2(
        evidence_id=evidence_id,
        candidate=candidate,
        admission_decision_ref="admission:real-tool:complete-count",
        admission_decision_hash="1" * 64,
        provenance_assessment_ref="provenance:real-tool:complete-count",
        provenance_assessment_hash="2" * 64,
        freshness_assessment_ref="freshness:real-tool:complete-count",
        freshness_assessment_hash="3" * 64,
    )
    coverage = RequirementCoverageV2.from_candidate(
        candidate=candidate,
        coverage_id="coverage:real-tool:complete-count",
        required_period_start=observation.period_start,
        required_period_end=observation.period_end,
        required_timezone=observation.timezone,
        required_distinct_items=1,
        status="covered",
        matching_item_ids=(evidence_id,),
        qualified_item_ids=(evidence_id,),
        reason_codes=("EVIDENCE_REQUIREMENT_COVERED",),
    )

    bundle = GovernedEvidenceBundleV2(
        bundle_id="bundle:real-tool:complete-count",
        execution_batch=batch,
        execution_batch_ref={
            "artifact_id": batch.batch_id,
            "artifact_schema_version": batch.schema_version,
            "revision": batch.revision,
            "artifact_hash": batch.batch_hash,
        },
        execution_envelope_hashes=(envelope.envelope_hash,),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        directive_ref=compiled.analysis_directive.to_ref(),
        query_specs=(compiled.query_spec,),
        items=(item,),
        requirement_coverage=(coverage,),
        built_at=NOW,
    )

    assert candidate.limitation_codes == envelope.limitation_codes
    assert bundle.requirement_coverage[0].qualified_item_ids == (evidence_id,)


@pytest.mark.anyio
async def test_same_cancellation_object_reaches_executor() -> None:
    executor = RecordingExecutor([list(_row().model_dump().values())])
    cancellation = ExecutionCancellation()

    tool, first = await _execute(executor, cancellation=cancellation)
    _, replay = await _execute(
        RecordingExecutor([list(_row().model_dump().values())]),
        cancellation=ExecutionCancellation(),
    )

    assert executor.tokens[0] is cancellation
    cancellation.cancel("TOOL_TIMEOUT")
    assert executor.driver_cancellations == ["driver-cancelled"]
    assert first.tool_call_id == replay.tool_call_id
    assert "abandon_on_cancel=True" in inspect.getsource(tool.execute_v2)


@pytest.mark.anyio
async def test_profile_policy_and_catalog_tamper_fail_before_execution() -> None:
    compiled, node, context, catalog = _runtime_fixture()

    bad_profile = compiled.model_copy(
        update={"data_profile": compiled.data_profile.model_copy(update={"content_hash": "f" * 64})}
    )
    executor = RecordingExecutor([list(_row().model_dump().values())])
    with pytest.raises(GovernedMonthlySalesToolError, match="INPUT_REJECTED"):
        await _execute(
            executor,
            compiled=bad_profile,
            node=node,
            context=context,
            catalog=catalog,
        )
    assert executor.calls == []

    bad_policy = compiled.model_copy(
        update={"field_policy": compiled.field_policy.model_copy(update={"content_hash": "e" * 64})}
    )
    with pytest.raises(GovernedMonthlySalesToolError, match="INPUT_REJECTED"):
        await _execute(
            executor,
            compiled=bad_policy,
            node=node,
            context=context,
            catalog=catalog,
        )
    assert executor.calls == []

    item = catalog.resolve_analytics(compiled.query_spec.query_id)
    catalog._analytics_items[item.id] = replace(item, query_version="tampered.v999")
    with pytest.raises(GovernedMonthlySalesToolError, match="INPUT_REJECTED"):
        await _execute(
            executor,
            compiled=compiled,
            node=node,
            context=context,
            catalog=catalog,
        )
    assert executor.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "unsafe_row",
    (
        [date(2022, 6, 1), Decimal("1")],
        [*list(_row().model_dump().values()), Decimal("999")],
        [
            date(2022, 6, 1),
            Decimal("3"),
            120.5,
            None,
            Decimal("1"),
            Decimal("20"),
            Decimal("18"),
        ],
        [
            date(2022, 6, 1),
            "3",
            Decimal("120.50"),
            None,
            Decimal("1"),
            Decimal("20"),
            Decimal("18"),
        ],
        [
            date(2022, 6, 1),
            Decimal("3"),
            True,
            None,
            Decimal("1"),
            Decimal("20"),
            Decimal("18"),
        ],
        [
            date(2022, 6, 1),
            Decimal("3"),
            "1E2",
            None,
            Decimal("1"),
            Decimal("20"),
            Decimal("18"),
        ],
        {**_row().model_dump(), "customer_phone": "13800000000"},
        [
            " 2022-06",
            Decimal("3"),
            Decimal("120.50"),
            None,
            Decimal("1"),
            Decimal("20"),
            Decimal("18"),
        ],
    ),
)
async def test_bad_result_shape_float_or_pii_is_rejected(unsafe_row: object) -> None:
    executor = RecordingExecutor([unsafe_row])

    with pytest.raises(GovernedMonthlySalesToolError) as captured:
        await _execute(executor)

    assert captured.value.code == "GOVERNED_ANALYTICS_RESULT_REJECTED"
    assert "phone" not in str(captured.value).lower()
    assert "dissuser" not in str(captured.value).lower()
    assert len(executor.calls) == 1


@pytest.mark.anyio
async def test_backend_error_is_safe_and_never_falls_back() -> None:
    executor = LeakingExecutor([])

    with pytest.raises(GovernedMonthlySalesToolError) as captured:
        await _execute(executor)

    assert captured.value.code == "GOVERNED_ANALYTICS_EXECUTION_FAILED"
    assert str(captured.value) == "GOVERNED_ANALYTICS_EXECUTION_FAILED"
    assert "select" not in str(captured.value).lower()
    assert "oracle" not in str(captured.value).lower()
    assert len(executor.calls) == 1
    source = inspect.getsource(GovernedMonthlySalesToolV2).lower()
    assert "businessservice" not in source
    assert "sqlite" not in source
    assert "fallback" not in source
