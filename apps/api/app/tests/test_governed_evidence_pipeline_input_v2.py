from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.application.execution.governed_analytics_execution_v2 import (
    FIXED_SALES_MONTHLY_REPORT_QUERY_IDS,
    combine_fixed_sales_monthly_report_execution_v2,
    compile_governed_lf_analytics_execution_v2,
)
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.application.evidence.governed_sales_evidence_pipeline import (
    build_governed_sales_evidence_pipeline,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    CapabilityRef,
    DependencySummary,
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PlanRef,
    PolicyProof,
    RequestRef,
    RequirementBinding,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    derive_batch_status_v2,
    describe_inline_payload_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.tests.test_governed_analytics_execution_v2 import _fixture, _ref

NOW = datetime(2026, 8, 24, 12, tzinfo=UTC)
COORDINATED_AT = NOW + timedelta(minutes=2)


def _compiled(monkeypatch: pytest.MonkeyPatch):
    query_id = "sales_order_count_by_month"
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch,
        query_id,
    )
    execution_input, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id="input:evidence-v2-sales-count-2024",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
        route_plan_ref=_ref("route:evidence-v2-sales-count", ROUTE_PLAN_SCHEMA_VERSION, "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2024, 1, 1),
        period_end_exclusive=date(2025, 1, 1),
    )
    return execution_input, plan


def _month(offset: int) -> date:
    return date(2024, offset + 1, 1)


def _batch(execution_input, plan: ExecutionPlan, *, month_count: int):
    request_ref = RequestRef(
        request_id=execution_input.scope_grant.request_id,
        trace_id=execution_input.scope_grant.trace_id,
        agent_run_id="agent-run:evidence-v2-sales-count",
        actor_id=execution_input.scope_grant.actor_id,
        workspace=execution_input.scope_grant.workspace,
        query_envelope_hash=execution_input.query_envelope_ref.artifact_hash,
        context_packet_id="context:evidence-v2-sales-count",
        context_packet_revision=1,
    )
    plan_ref = PlanRef(
        route_plan_id=execution_input.route_plan_ref.artifact_id,
        route_plan_revision=execution_input.route_plan_ref.revision,
        route_plan_hash=execution_input.route_plan_ref.artifact_hash,
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )
    provenance = SourceProvenance(
        source_kind="governed_database",
        source_id=execution_input.query_spec.source_id,
        source_version=execution_input.source_binding.binding_version,
        release_id=execution_input.runtime_lineage.release_id,
        snapshot_id=execution_input.data_profile.profile_id,
        connector_id="oracle-lf-readonly",
        connector_version="v1",
        data_profile_id=execution_input.data_profile.profile_id,
        data_profile_version=execution_input.data_profile.profile_version,
        retrieved_at=NOW + timedelta(seconds=20),
    )
    payload = _map_rows_to_payload(
        execution_input,
        rows=tuple((_month(offset), Decimal(offset + 1)) for offset in range(month_count)),
        data_view_id="data-view:evidence-v2-sales-count",
        source_provenance_hash=provenance.provenance_hash,
    )
    requirement_id = "metric:sales_order_count"
    envelope = ToolResultEnvelopeV2(
        tool_call_id="call:evidence-v2-sales-count",
        idempotency_key="batch:evidence-v2-sales-count:node:attempt:1",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=execution_input.scope_grant.to_execution_ref(),
        runtime_lineage_ref=execution_input.runtime_lineage,
        node_ref=NodeRef(
            node_id=plan.nodes[0].node_id,
            attempt=1,
            execution_round=1,
            superstep=0,
        ),
        capability_ref=CapabilityRef(
            capability_id=execution_input.query_spec.capability_id,
            capability_version="v1",
            adapter_id="governed-lf-analytics",
            adapter_version="v2",
        ),
        status="ok",
        requirement_bindings=(
            RequirementBinding(
                requirement_id=requirement_id,
                evidence_kind="analytics_observation",
                subject_refs=execution_input.analysis_directive.subject_refs,
            ),
        ),
        policy_proof=PolicyProof(
            grant_id=execution_input.scope_grant.grant_id,
            grant_version=execution_input.scope_grant.grant_version,
            grant_hash=execution_input.scope_grant.grant_hash,
            authorized_capability_id=execution_input.query_spec.capability_id,
            authorized_source_ids=execution_input.scope_grant.authorized_source_ids,
            authorized_entity_refs=execution_input.scope_grant.authorized_entity_ids,
            decision="allowed",
            row_policy_refs=tuple(
                item.artifact_id for item in execution_input.query_spec.row_policy_refs
            ),
            field_policy_refs=tuple(
                item.artifact_id for item in execution_input.query_spec.field_policy_refs
            ),
            output_classification="confidential",
            policy_snapshot_version=execution_input.runtime_lineage.policy_snapshot_version,
        ),
        provenance=(provenance,),
        temporal_scope=TemporalScope(
            period_start=payload.observations[0].period_start,
            period_end=payload.observations[-1].period_end,
            timezone=execution_input.timezone,
        ),
        freshness=Freshness(
            status="known",
            data_as_of=execution_input.data_profile.data_as_of,
        ),
        payload_descriptor=describe_inline_payload_v2(payload),
        payload=payload,
        execution_metrics=ExecutionMetrics(
            started_at=NOW + timedelta(seconds=10),
            completed_at=NOW + timedelta(seconds=30),
            duration_ms=20_000,
        ),
    )
    results = (envelope,)
    return ExecutionResultBatchV2(
        batch_id="batch:evidence-v2-sales-count",
        idempotency_key="batch:evidence-v2-sales-count",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=execution_input.scope_grant.to_execution_ref(),
        runtime_lineage_ref=execution_input.runtime_lineage,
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
            max_elapsed_ms=30_000,
            elapsed_ms=20_000,
        ),
        failure_summary=summarize_failures_v2(results),
        content_summary=summarize_content_v2(results),
        started_at=NOW + timedelta(seconds=10),
        completed_at=NOW + timedelta(seconds=30),
    )


def _run(execution_input, plan: ExecutionPlan, batch: ExecutionResultBatchV2):
    return build_governed_sales_evidence_pipeline(
        pipeline_id="pipeline:evidence-v2-sales-count",
        execution_batch=batch,
        execution_input=execution_input,
        execution_plan=plan,
        analysis_directive=execution_input.analysis_directive,
        analysis_budget=AnalysisBudget(
            max_claims=24,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        ),
        coordinated_at=COORDINATED_AT,
    )


def test_input_v2_closes_one_approved_metric_across_twelve_complete_months(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    execution_input, plan = _compiled(monkeypatch)
    result = _run(execution_input, plan, _batch(execution_input, plan, month_count=12))

    assert len(result.evidence_bundle.items) == 12
    assert result.evidence_bundle.query_specs == (execution_input.query_spec,)
    coverage = result.evidence_bundle.requirement_coverage[0]
    assert coverage.requirement_id == "metric:sales_order_count"
    assert coverage.required_period_start == date(2024, 1, 1)
    assert coverage.required_period_end == date(2024, 12, 31)
    assert coverage.required_distinct_items == 12
    assert len(coverage.matching_item_ids) == 12
    observations = tuple(
        item.candidate.content.observation for item in result.evidence_bundle.items
    )
    assert tuple(item.period_start for item in observations) == tuple(
        _month(offset) for offset in range(12)
    )
    assert tuple(item.value_decimal for item in observations) == tuple(
        Decimal(offset + 1) for offset in range(12)
    )
    assert all(
        item.filter_policy_refs == execution_input.query_spec.filter_policy_refs
        for item in observations
    )
    assert result.sufficiency_decision.outcome == "sufficient"
    assert result.analysis_input.handoff_mode == "full"


def test_input_v2_rejects_missing_requested_month(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    execution_input, plan = _compiled(monkeypatch)
    batch = _batch(execution_input, plan, month_count=11)

    with pytest.raises(ValueError, match="row count.*request month count"):
        _run(execution_input, plan, batch)


def test_fixed_sales_report_closes_each_metric_against_the_same_three_node_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    route_ref = _ref("route:evidence-v2-fixed-sales-report", ROUTE_PLAN_SCHEMA_VERSION, "d")
    compiled = []
    for query_id in FIXED_SALES_MONTHLY_REPORT_QUERY_IDS:
        catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
            monkeypatch,
            query_id,
        )
        compiled.append(
            compile_governed_lf_analytics_execution_v2(
                execution_input_id=f"input:evidence-v2-report:{query_id}",
                catalog=catalog,
                query_id=query_id,
                closure=closure,
                grant=grant,
                query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
                route_plan_ref=route_ref,
                directive=directive,
                runtime_lineage=runtime,
                row_policy_refs=row_refs,
                field_policy_refs=field_refs,
                resolved_policies=policies,
                period_start=date(2025, 5, 1),
                period_end_exclusive=date(2025, 7, 1),
            )
        )
    inputs, plan = combine_fixed_sales_monthly_report_execution_v2(tuple(compiled))
    request_ref = RequestRef(
        request_id=inputs[0].scope_grant.request_id,
        trace_id=inputs[0].scope_grant.trace_id,
        agent_run_id="agent-run:evidence-v2-fixed-sales-report",
        actor_id=inputs[0].scope_grant.actor_id,
        workspace=inputs[0].scope_grant.workspace,
        query_envelope_hash=inputs[0].query_envelope_ref.artifact_hash,
        context_packet_id="context:evidence-v2-fixed-sales-report",
        context_packet_revision=1,
    )
    plan_ref = PlanRef(
        route_plan_id=route_ref.artifact_id,
        route_plan_revision=route_ref.revision,
        route_plan_hash=route_ref.artifact_hash,
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )
    results = []
    for index, (node, execution_input) in enumerate(zip(plan.nodes, inputs, strict=True), start=1):
        provenance = SourceProvenance(
            source_kind="governed_database",
            source_id=execution_input.query_spec.source_id,
            source_version=execution_input.source_binding.binding_version,
            release_id=execution_input.runtime_lineage.release_id,
            snapshot_id=execution_input.data_profile.profile_id,
            connector_id="oracle-lf-readonly",
            connector_version="v1",
            data_profile_id=execution_input.data_profile.profile_id,
            data_profile_version=execution_input.data_profile.profile_version,
            retrieved_at=NOW + timedelta(seconds=20),
        )
        payload = _map_rows_to_payload(
            execution_input,
            rows=(
                (date(2025, 5, 1), Decimal(index * 10)),
                (date(2025, 6, 1), Decimal(index * 10 + 1)),
            ),
            data_view_id=f"data-view:evidence-v2-report:{index}",
            source_provenance_hash=provenance.provenance_hash,
        )
        requirement_id = node.requirement_ids[0]
        results.append(
            ToolResultEnvelopeV2(
                tool_call_id=f"call:evidence-v2-report:{index}",
                idempotency_key=f"batch:evidence-v2-report:{node.node_id}:attempt:1",
                request_ref=request_ref,
                plan_ref=plan_ref,
                scope_grant_ref=execution_input.scope_grant.to_execution_ref(),
                runtime_lineage_ref=execution_input.runtime_lineage,
                node_ref=NodeRef(
                    node_id=node.node_id,
                    attempt=1,
                    execution_round=1,
                    superstep=0,
                ),
                capability_ref=CapabilityRef(
                    capability_id=execution_input.query_spec.capability_id,
                    capability_version="v1",
                    adapter_id="governed-lf-analytics",
                    adapter_version="v2",
                ),
                status="ok",
                requirement_bindings=(
                    RequirementBinding(
                        requirement_id=requirement_id,
                        evidence_kind="analytics_observation",
                        subject_refs=execution_input.analysis_directive.subject_refs,
                    ),
                ),
                policy_proof=PolicyProof(
                    grant_id=execution_input.scope_grant.grant_id,
                    grant_version=execution_input.scope_grant.grant_version,
                    grant_hash=execution_input.scope_grant.grant_hash,
                    authorized_capability_id=execution_input.query_spec.capability_id,
                    authorized_source_ids=execution_input.scope_grant.authorized_source_ids,
                    authorized_entity_refs=execution_input.scope_grant.authorized_entity_ids,
                    decision="allowed",
                    row_policy_refs=tuple(
                        item.artifact_id for item in execution_input.query_spec.row_policy_refs
                    ),
                    field_policy_refs=tuple(
                        item.artifact_id for item in execution_input.query_spec.field_policy_refs
                    ),
                    output_classification="confidential",
                    policy_snapshot_version=(
                        execution_input.runtime_lineage.policy_snapshot_version
                    ),
                ),
                provenance=(provenance,),
                temporal_scope=TemporalScope(
                    period_start=date(2025, 5, 1),
                    period_end=date(2025, 6, 30),
                    timezone=execution_input.timezone,
                ),
                freshness=Freshness(
                    status="known",
                    data_as_of=execution_input.data_profile.data_as_of,
                ),
                payload_descriptor=describe_inline_payload_v2(payload),
                payload=payload,
                execution_metrics=ExecutionMetrics(
                    started_at=NOW + timedelta(seconds=10),
                    completed_at=NOW + timedelta(seconds=30),
                    duration_ms=20_000,
                ),
            )
        )
    result_tuple = tuple(results)
    batch = ExecutionResultBatchV2(
        batch_id="batch:evidence-v2-fixed-sales-report",
        idempotency_key="batch:evidence-v2-fixed-sales-report",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=inputs[0].scope_grant.to_execution_ref(),
        runtime_lineage_ref=inputs[0].runtime_lineage,
        execution_round=1,
        superstep=0,
        status=derive_batch_status_v2(result_tuple),
        results=result_tuple,
        dependency_summary=DependencySummary(
            total_nodes=3,
            terminal_nodes=3,
            dependency_blocked_nodes=0,
            max_parallel_nodes=3,
        ),
        budget_usage=BudgetUsage(
            max_calls=3,
            used_calls=3,
            max_elapsed_ms=30_000,
            elapsed_ms=20_000,
        ),
        failure_summary=summarize_failures_v2(result_tuple),
        content_summary=summarize_content_v2(result_tuple),
        started_at=NOW + timedelta(seconds=10),
        completed_at=NOW + timedelta(seconds=30),
    )

    pipeline_results = tuple(
        build_governed_sales_evidence_pipeline(
            pipeline_id=f"pipeline:evidence-v2-report:{item.query_spec.query_id}",
            execution_batch=batch,
            execution_input=item,
            execution_plan=plan,
            analysis_directive=item.analysis_directive,
            analysis_budget=AnalysisBudget(
                max_claims=24,
                max_comparison_cells=128,
                max_output_tokens=2_048,
                max_duration_ms=5_000,
            ),
            coordinated_at=COORDINATED_AT,
        )
        for item in inputs
    )

    assert len(pipeline_results) == 3
    assert all(
        len(item.evidence_bundle.execution_envelope_hashes) == 3 for item in pipeline_results
    )
    assert tuple(
        item.evidence_bundle.requirement_coverage[0].metric_id for item in pipeline_results
    ) == tuple(item.query_spec.metric_refs[0].metric_id for item in inputs)
