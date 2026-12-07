from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.application.execution.governed_monthly_sales_execution import (
    PARTIAL_PERIOD_DATA_AS_OF,
    GovernedMonthlySalesAggregateRowV1,
    GovernedMonthlySalesExecutionInputV1,
    map_monthly_sales_rows_to_data_view,
)
from app.application.evidence.governed_sales_evidence_pipeline import (
    build_governed_sales_evidence_pipeline,
    build_governed_standard_sales_evidence_pipelines,
)
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.evidence_v2 import (
    EvidenceCandidateNormalizationRequest,
    EvidenceCandidateV2,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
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
    AnalyticsDataViewPayloadV1,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    derive_batch_status_v2,
    describe_inline_payload_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.agent_run.governed_analytics_policy import P0_SALES_METRIC_IDS
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.analytics.metric_registry import SOURCE_CURRENCY_UNCONFIRMED_LIMITATION
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_governed_monthly_sales_execution import NOW, _compiled, _row
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation
from app.tests.test_lf_acceptance_query_catalog import NOW as LF_NOW

COORDINATED_AT = NOW + timedelta(minutes=2)
AMOUNT_METRICS = {
    "sales_amount_total",
    "sales_actual_payable_total",
    "locked_sales_amount_total",
    "locked_sales_actual_payable_total",
}


def _shift_month(value: date, offset: int) -> date:
    month_index = value.year * 12 + value.month - 1 + offset
    return date(month_index // 12, month_index % 12 + 1, 1)


def _requirements() -> tuple[str, ...]:
    return tuple(f"metric:{value}" for value in P0_SALES_METRIC_IDS)


def _plan(compiled: GovernedMonthlySalesExecutionInputV1) -> ExecutionPlan:
    requirements = _requirements()
    return ExecutionPlan(
        execution_id="execution:p0-sales-evidence",
        revision=1,
        shape="single",
        nodes=[
            ExecutionNode(
                node_id="node:p0-sales-monthly",
                tool_name="descriptive_analytics",
                capability_id=compiled.query_spec.capability_id,
                requirement_ids=list(requirements),
                source_ids=tuple(sorted(compiled.scope_grant.authorized_source_ids)),
            )
        ],
        dependencies={"node:p0-sales-monthly": []},
        approved_capabilities=[compiled.query_spec.capability_id],
        source_binding_id=compiled.source_binding.binding_id,
        required_evidence_ids=list(requirements),
        requirement_types={value: "analytics_observation" for value in requirements},
        max_calls=1,
        max_elapsed_ms=5_000,
    )


def _request_ref(compiled: GovernedMonthlySalesExecutionInputV1) -> RequestRef:
    grant = compiled.scope_grant
    return RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="agent-run:p0-sales-evidence",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=canonical_sha256({"request_id": grant.request_id}),
        context_packet_id="context:p0-sales-evidence",
        context_packet_revision=1,
    )


def _plan_ref(plan: ExecutionPlan) -> PlanRef:
    return PlanRef(
        route_plan_id="route:p0-sales-evidence",
        route_plan_revision=1,
        route_plan_hash=canonical_sha256({"route_plan_id": "route:p0-sales-evidence"}),
        execution_plan_id=plan.execution_id,
        execution_plan_revision=plan.revision,
        execution_plan_hash=canonical_sha256(plan),
    )


def _provenance(
    compiled: GovernedMonthlySalesExecutionInputV1,
    *,
    runtime: RuntimeLineageRefV1 | None = None,
) -> SourceProvenance:
    runtime = runtime or compiled.runtime_lineage
    return SourceProvenance(
        source_kind="governed_database",
        source_id=compiled.scope_grant.authorized_source_ids[0],
        source_version=compiled.source_binding.binding_version,
        release_id=runtime.release_id,
        snapshot_id=compiled.data_profile.profile_id,
        connector_id="oracle-sales-readonly",
        connector_version="v1",
        data_profile_id=compiled.data_profile.profile_id,
        data_profile_version=compiled.data_profile.profile_version,
        retrieved_at=NOW + timedelta(seconds=20),
    )


def _payload(
    compiled: GovernedMonthlySalesExecutionInputV1,
    provenance: SourceProvenance,
    *,
    rows: tuple[GovernedMonthlySalesAggregateRowV1, ...] | None = None,
) -> AnalyticsDataViewPayloadV1:
    if rows is None:
        parameters = {
            item.parameter_name: item.value for item in compiled.parameter_bindings.parameters
        }
        period_end_exclusive = parameters["period_end_exclusive"]
        current = parameters["period_start"]
        generated_rows: list[GovernedMonthlySalesAggregateRowV1] = []
        while current < period_end_exclusive:
            generated_rows.append(_row(period_month=current))
            current = date(
                current.year + (1 if current.month == 12 else 0),
                1 if current.month == 12 else current.month + 1,
                1,
            )
        rows = tuple(generated_rows)
    return map_monthly_sales_rows_to_data_view(
        execution_input=compiled,
        rows=rows,
        data_view_id="data-view:p0-sales-evidence",
        source_provenance_hash=provenance.provenance_hash,
    )


def _batch(
    *,
    compiled: GovernedMonthlySalesExecutionInputV1 | None = None,
    plan: ExecutionPlan | None = None,
    payload: AnalyticsDataViewPayloadV1 | None = None,
    runtime: RuntimeLineageRefV1 | None = None,
    requirements: tuple[str, ...] | None = None,
    warning_codes: tuple[str, ...] = (),
    limitation_codes: tuple[str, ...] = (),
) -> tuple[GovernedMonthlySalesExecutionInputV1, ExecutionPlan, ExecutionResultBatchV2]:
    compiled = compiled or _compiled()
    plan = plan or _plan(compiled)
    runtime = runtime or compiled.runtime_lineage
    request_ref = _request_ref(compiled)
    plan_ref = _plan_ref(plan)
    provenance = _provenance(compiled, runtime=runtime)
    payload = payload or _payload(compiled, provenance)
    requirements = requirements or _requirements()
    envelope = ToolResultEnvelopeV2(
        tool_call_id="call:p0-sales-evidence",
        idempotency_key="batch:p0-sales-evidence:node:attempt:1",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=compiled.scope_grant.to_execution_ref(),
        runtime_lineage_ref=runtime,
        node_ref=NodeRef(
            node_id=plan.nodes[0].node_id,
            attempt=1,
            execution_round=1,
            superstep=0,
        ),
        capability_ref=CapabilityRef(
            capability_id=compiled.query_spec.capability_id,
            capability_version="v1",
            adapter_id="governed-monthly-sales",
            adapter_version="v1",
        ),
        status="ok",
        requirement_bindings=tuple(
            RequirementBinding(
                requirement_id=value,
                evidence_kind="analytics_observation",
                subject_refs=compiled.analysis_directive.subject_refs,
            )
            for value in requirements
        ),
        policy_proof=PolicyProof(
            grant_id=compiled.scope_grant.grant_id,
            grant_version=compiled.scope_grant.grant_version,
            grant_hash=compiled.scope_grant.grant_hash,
            authorized_capability_id=compiled.query_spec.capability_id,
            authorized_source_ids=compiled.scope_grant.authorized_source_ids,
            authorized_entity_refs=compiled.scope_grant.authorized_entity_ids,
            decision="allowed",
            row_policy_refs=tuple(item.artifact_id for item in compiled.query_spec.row_policy_refs),
            field_policy_refs=tuple(
                item.artifact_id for item in compiled.query_spec.field_policy_refs
            ),
            output_classification="confidential",
            policy_snapshot_version=runtime.policy_snapshot_version,
        ),
        provenance=(provenance,),
        temporal_scope=TemporalScope(
            period_start=min(item.period_start for item in payload.observations),
            period_end=max(item.period_end for item in payload.observations),
            timezone=compiled.timezone,
        ),
        freshness=Freshness(status="known", data_as_of=compiled.data_profile.data_as_of),
        payload_descriptor=describe_inline_payload_v2(payload),
        payload=payload,
        warning_codes=warning_codes,
        limitation_codes=limitation_codes,
        execution_metrics=ExecutionMetrics(
            started_at=NOW + timedelta(seconds=10),
            completed_at=NOW + timedelta(seconds=30),
            duration_ms=20_000,
        ),
    )
    results = (envelope,)
    batch = ExecutionResultBatchV2(
        batch_id="batch:p0-sales-evidence",
        idempotency_key="batch:p0-sales-evidence",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=compiled.scope_grant.to_execution_ref(),
        runtime_lineage_ref=runtime,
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
    return compiled, plan, batch


def _run(
    compiled: GovernedMonthlySalesExecutionInputV1,
    plan: ExecutionPlan,
    batch: ExecutionResultBatchV2,
):
    return build_governed_sales_evidence_pipeline(
        pipeline_id="pipeline:p0-sales-evidence",
        execution_batch=batch,
        execution_input=compiled,
        execution_plan=plan,
        analysis_directive=compiled.analysis_directive,
        analysis_budget=AnalysisBudget(
            max_claims=24,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        ),
        coordinated_at=COORDINATED_AT,
    )


def _standard_batch(
    compilation,
    *,
    limitation_codes: tuple[str, ...] = (),
) -> ExecutionResultBatchV2:
    first = compilation.inputs[0]
    grant = first.scope_grant
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="agent-run:standard-sales-evidence",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=first.query_envelope_ref.artifact_hash,
        context_packet_id="context:standard-sales-evidence",
        context_packet_revision=1,
    )
    plan_ref = PlanRef(
        route_plan_id=first.route_plan_ref.artifact_id,
        route_plan_revision=first.route_plan_ref.revision,
        route_plan_hash=first.route_plan_ref.artifact_hash,
        execution_plan_id=compilation.plan.execution_id,
        execution_plan_revision=compilation.plan.revision,
        execution_plan_hash=canonical_sha256(compilation.plan),
    )
    results = []
    for ordinal, (node, execution_input) in enumerate(
        zip(compilation.plan.nodes, compilation.inputs, strict=True),
        start=1,
    ):
        window = execution_input.report_window
        assert window is not None
        provenance = SourceProvenance(
            source_kind="analytics_snapshot",
            source_id=execution_input.query_spec.source_id,
            source_version=execution_input.data_profile.profile_version,
            release_id=execution_input.runtime_lineage.release_id,
            snapshot_id=execution_input.data_profile.profile_id,
            connector_id="governed-lf-analytics-v2",
            connector_version="v1",
            data_profile_id=execution_input.data_profile.profile_id,
            data_profile_version=execution_input.data_profile.profile_version,
            retrieved_at=LF_NOW + timedelta(seconds=10),
        )
        payload = _map_rows_to_payload(
            execution_input,
            rows=((window.start_at.date().replace(day=1), Decimal(ordinal)),),
            data_view_id=f"view:standard-sales:{ordinal}",
            source_provenance_hash=provenance.provenance_hash,
        )
        results.append(
            ToolResultEnvelopeV2(
                tool_call_id=f"call:standard-sales:{ordinal}",
                idempotency_key=f"batch:standard-sales:{ordinal}:attempt:1",
                request_ref=request_ref,
                plan_ref=plan_ref,
                scope_grant_ref=grant.to_execution_ref(),
                runtime_lineage_ref=execution_input.runtime_lineage,
                node_ref=NodeRef(
                    node_id=node.node_id,
                    attempt=1,
                    execution_round=1,
                    superstep=0,
                ),
                capability_ref=CapabilityRef(
                    capability_id=execution_input.query_spec.capability_id,
                    capability_version="v2",
                    adapter_id="governed-lf-analytics",
                    adapter_version="v2",
                ),
                status="ok",
                requirement_bindings=(
                    RequirementBinding(
                        requirement_id=node.requirement_ids[0],
                        evidence_kind="analytics_observation",
                        subject_refs=execution_input.analysis_directive.subject_refs,
                    ),
                ),
                policy_proof=PolicyProof(
                    grant_id=grant.grant_id,
                    grant_version=grant.grant_version,
                    grant_hash=grant.grant_hash,
                    authorized_capability_id=execution_input.query_spec.capability_id,
                    authorized_source_ids=grant.authorized_source_ids,
                    authorized_entity_refs=grant.authorized_entity_ids,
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
                    period_start=window.start_at.date(),
                    period_end=(window.end_at_exclusive - timedelta(microseconds=1)).date(),
                    timezone=window.timezone,
                ),
                freshness=Freshness(
                    status="known", data_as_of=execution_input.data_profile.data_as_of
                ),
                payload_descriptor=describe_inline_payload_v2(payload),
                payload=payload,
                limitation_codes=limitation_codes,
                execution_metrics=ExecutionMetrics(
                    started_at=LF_NOW + timedelta(seconds=5),
                    completed_at=LF_NOW + timedelta(seconds=10),
                    duration_ms=5_000,
                ),
            )
        )
    sealed = tuple(results)
    return ExecutionResultBatchV2(
        batch_id="batch:standard-sales-evidence",
        idempotency_key="batch:standard-sales-evidence",
        request_ref=request_ref,
        plan_ref=plan_ref,
        scope_grant_ref=grant.to_execution_ref(),
        runtime_lineage_ref=first.runtime_lineage,
        execution_round=1,
        superstep=0,
        status=derive_batch_status_v2(sealed),
        results=sealed,
        dependency_summary=DependencySummary(
            total_nodes=len(sealed),
            terminal_nodes=len(sealed),
            dependency_blocked_nodes=0,
            max_parallel_nodes=len(sealed),
        ),
        budget_usage=BudgetUsage(
            max_calls=len(sealed),
            used_calls=len(sealed),
            max_elapsed_ms=30_000,
            elapsed_ms=10_000,
        ),
        failure_summary=summarize_failures_v2(sealed),
        content_summary=summarize_content_v2(sealed),
        started_at=LF_NOW + timedelta(seconds=5),
        completed_at=LF_NOW + timedelta(seconds=10),
    )


def _standard_result(compilation):
    batch = _standard_batch(compilation)
    return build_governed_standard_sales_evidence_pipelines(
        pipeline_id="pipeline:standard-sales",
        execution_batch=batch,
        execution_inputs=compilation.inputs,
        execution_plan=compilation.plan,
        analysis_budget=AnalysisBudget(
            max_claims=64,
            max_comparison_cells=128,
            max_output_tokens=4_096,
            max_duration_ms=5_000,
        ),
        coordinated_at=LF_NOW + timedelta(seconds=11),
    )


def test_standard_pipeline_preserves_tool_limitations_in_analysis_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, *_ = _standard_report_compilation(monkeypatch, "month")
    batch = _standard_batch(
        compilation,
        limitation_codes=("POLICY_FILTER_COUNTS_UNAVAILABLE",),
    )

    result = build_governed_standard_sales_evidence_pipelines(
        pipeline_id="pipeline:standard-sales:tool-limited",
        execution_batch=batch,
        execution_inputs=compilation.inputs,
        execution_plan=compilation.plan,
        analysis_budget=AnalysisBudget(
            max_claims=64,
            max_comparison_cells=128,
            max_output_tokens=4_096,
            max_duration_ms=5_000,
        ),
        coordinated_at=LF_NOW + timedelta(seconds=11),
    )

    assert all(
        "POLICY_FILTER_COUNTS_UNAVAILABLE" in item.analysis_input.limitations
        for item in result.metric_results
    )


@pytest.mark.parametrize("granularity", ["day", "week", "month"])
def test_standard_profiles_preserve_exact_roles_core_kpis_and_citations(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
) -> None:
    compilation, *_ = _standard_report_compilation(monkeypatch, granularity)
    result = _standard_result(compilation)

    assert len(result.metric_results) == 3
    assert {
        item.analysis_input.directive.metric_refs[0].metric_id for item in result.metric_results
    } == {"sales_order_count", "sales_amount_total", "sales_actual_payable_total"}
    expected_roles = (
        {"primary", "previous_period", "trend", "year_over_year"}
        if granularity == "month"
        else {"primary", "previous_period", "trend"}
    )
    for metric_result in result.metric_results:
        bundle = metric_result.evidence_bundle
        assert {
            item.candidate.content.observation.report_window.window_role for item in bundle.items
        } == expected_roles
        assert {item.evidence_id for item in bundle.items} == {
            item.evidence_id for item in metric_result.citation_catalog.citations
        }
        assert all(
            item.candidate.content.observation.report_window.period_type == granularity
            for item in bundle.items
        )


def test_missing_optional_month_sections_are_typed_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, *_ = _standard_report_compilation(
        monkeypatch,
        "month",
        sales_profile_updates={
            "date_ranges": (
                {
                    "time_role_id": "sales_order_period",
                    "range_start": datetime(2025, 1, 1, tzinfo=ZoneInfo("UTC")),
                    "range_end": datetime(2025, 12, 31, 16, 42, 29, tzinfo=ZoneInfo("UTC")),
                    "non_null_row_count": 10,
                },
            )
        },
    )
    result = _standard_result(compilation)

    assert tuple(item.section_id for item in result.omitted_sections) == (
        "trend",
        "year_over_year",
    )
    assert tuple(item.reason_code for item in result.omitted_sections) == (
        "REPORT_SECTION_TREND_OMITTED_MISSING_EVIDENCE",
        "REPORT_SECTION_YEAR_OVER_YEAR_OMITTED_MISSING_EVIDENCE",
    )
    assert all(item.analysis_input.handoff_mode == "limited" for item in result.metric_results)
    assert all(
        set(section.reason_code for section in result.omitted_sections)
        <= set(item.analysis_input.limitations)
        for item in result.metric_results
    )


def test_standard_evidence_fails_closed_for_missing_core_kpi_or_source_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, *_ = _standard_report_compilation(monkeypatch, "day")
    batch = _standard_batch(compilation)
    with pytest.raises(ValueError, match="complete compiled DAG"):
        build_governed_standard_sales_evidence_pipelines(
            pipeline_id="pipeline:missing-core",
            execution_batch=batch,
            execution_inputs=compilation.inputs[:-1],
            execution_plan=compilation.plan,
            analysis_budget=AnalysisBudget(
                max_claims=64,
                max_comparison_cells=128,
                max_output_tokens=4_096,
                max_duration_ms=5_000,
            ),
            coordinated_at=LF_NOW + timedelta(seconds=11),
        )

    first = batch.results[0]
    bad_provenance = first.provenance[0].model_copy(update={"source_version": "wrong.v1"})
    bad_results = (first.model_copy(update={"provenance": (bad_provenance,)}), *batch.results[1:])
    bad_batch = batch.model_copy(
        update={
            "results": bad_results,
            "failure_summary": summarize_failures_v2(bad_results),
            "content_summary": summarize_content_v2(bad_results),
        }
    )
    with pytest.raises(ValueError, match="provenance"):
        build_governed_standard_sales_evidence_pipelines(
            pipeline_id="pipeline:source-version-mismatch",
            execution_batch=bad_batch,
            execution_inputs=compilation.inputs,
            execution_plan=compilation.plan,
            analysis_budget=AnalysisBudget(
                max_claims=64,
                max_comparison_cells=128,
                max_output_tokens=4_096,
                max_duration_ms=5_000,
            ),
            coordinated_at=LF_NOW + timedelta(seconds=11),
        )


def test_pipeline_preserves_six_observations_and_builds_limited_closed_handoff() -> None:
    compiled = _compiled()
    provenance = _provenance(compiled)
    payload = _payload(
        compiled,
        provenance,
        rows=(
            _row(),
            _row(
                period_month=_row().period_month.replace(month=7),
                sales_order_count=Decimal("4"),
                sales_amount_total=Decimal("150.25"),
            ),
        ),
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)
    result = _run(compiled, plan, batch)

    assert len(result.evidence_bundle.items) == 12
    assert {item.candidate.requirement_id for item in result.evidence_bundle.items} == set(
        _requirements()
    )
    source_values = {
        (item.metric_id, item.period_start): item.value_decimal
        for item in batch.results[0].payload.observations
    }
    evidence_values = {
        (
            item.candidate.content.observation.metric_id,
            item.candidate.content.observation.period_start,
        ): item.candidate.content.observation.value_decimal
        for item in result.evidence_bundle.items
    }
    assert evidence_values == source_values
    coverage = {item.metric_id: item for item in result.evidence_bundle.requirement_coverage}
    assert {key for key, value in coverage.items() if value.status == "limited"} == AMOUNT_METRICS
    assert {key for key, value in coverage.items() if value.status == "covered"} == (
        set(P0_SALES_METRIC_IDS) - AMOUNT_METRICS
    )
    assert all(item.required_distinct_items == 2 for item in coverage.values())
    assert all(len(item.matching_item_ids) == 2 for item in coverage.values())
    assert all(item.required_period_start == date(2022, 6, 1) for item in coverage.values())
    assert all(item.required_period_end == date(2022, 7, 31) for item in coverage.values())
    assert result.sufficiency_decision.outcome == "stop_with_limitations"
    assert result.analysis_input.handoff_mode == "limited"
    assert result.analysis_input.limitations == (SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,)
    assert len(result.citation_catalog.citations) == 12
    assert result.citation_catalog.bundle_ref == result.evidence_bundle.to_ref()


def test_pipeline_closes_120_months_without_changing_observation_values() -> None:
    period_start = date(2012, 7, 1)
    compiled = _compiled(
        period_start=period_start,
        period_end_exclusive=_shift_month(period_start, 120),
    )
    provenance = _provenance(compiled)
    rows = tuple(
        _row(
            period_month=_shift_month(period_start, offset),
            sales_actual_payable_total=Decimal("100.1234567890123456789"),
        )
        for offset in range(120)
    )
    payload = _payload(compiled, provenance, rows=rows)
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)

    result = _run(compiled, plan, batch)

    assert len(result.evidence_bundle.items) == 720
    source_values = {
        observation.observation_id: observation.value_decimal
        for observation in batch.results[0].payload.observations
    }
    evidence_values = {
        item.candidate.content.observation.observation_id: (
            item.candidate.content.observation.value_decimal
        )
        for item in result.evidence_bundle.items
    }
    assert evidence_values == source_values
    assert all(
        item.candidate.batch_ref.artifact_hash == batch.batch_hash
        for item in result.evidence_bundle.items
    )


def test_bulk_normalizer_matches_safe_single_candidate_api_and_rejects_stale_envelope() -> None:
    compiled, _, batch = _batch()
    envelope = batch.results[0]
    observation = envelope.payload.observations[0]
    request = EvidenceCandidateNormalizationRequest(
        observation_id=observation.observation_id,
        requirement_id=f"metric:{observation.metric_id}",
        candidate_id="candidate:normalization-equivalence",
    )

    single = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id=request.observation_id,
        query_spec=compiled.query_spec,
        requirement_id=request.requirement_id,
        candidate_id=request.candidate_id,
    )
    bulk = EvidenceCandidateV2.normalize_many_from_execution(
        batch=batch,
        envelope=envelope,
        query_spec=compiled.query_spec,
        requests=(request,),
    )

    assert bulk == (single,)
    assert single.batch_ref.artifact_hash == batch.batch_hash
    stale_envelope = envelope.model_copy(update={"tool_call_id": "call:stale-envelope"})
    with pytest.raises(ValueError, match="envelope must belong"):
        EvidenceCandidateV2.normalize_many_from_execution(
            batch=batch,
            envelope=stale_envelope,
            query_spec=compiled.query_spec,
            requests=(request,),
        )


def test_pipeline_rejects_missing_month_from_120_month_payload() -> None:
    period_start = date(2012, 7, 1)
    compiled = _compiled(
        period_start=period_start,
        period_end_exclusive=_shift_month(period_start, 120),
    )
    provenance = _provenance(compiled)
    payload = _payload(compiled, provenance)
    missing_month = _shift_month(period_start, 37)
    observations = tuple(
        observation
        for observation in payload.observations
        if observation.period_start != missing_month
    )
    resealed_payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(compiled.query_spec,),
        semantic_closures=payload.semantic_closures,
        data_view_id="data-view:missing-month-120",
        observations=observations,
        row_count=payload.row_count,
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=resealed_payload)

    with pytest.raises(ValueError, match="every requested metric per month"):
        _run(compiled, plan, batch)


def test_partial_cutoff_partitions_qualified_and_limited_months_per_metric() -> None:
    compiled = _compiled(data_as_of=NOW.replace(year=2022, month=7, day=6))
    provenance = _provenance(compiled)
    payload = _payload(
        compiled,
        provenance,
        rows=(_row(), _row(period_month=_row().period_month.replace(month=7))),
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)

    result = _run(compiled, plan, batch)

    coverage = {item.metric_id: item for item in result.evidence_bundle.requirement_coverage}
    june_suffix = ":2022-06"
    july_suffix = ":2022-07"
    for metric_id in set(P0_SALES_METRIC_IDS) - AMOUNT_METRICS:
        item = coverage[metric_id]
        assert item.status == "limited"
        assert len(item.qualified_item_ids) == 1
        assert item.qualified_item_ids[0].endswith(june_suffix)
        assert len(item.limited_item_ids) == 1
        assert item.limited_item_ids[0].endswith(july_suffix)
        assert item.reason_codes == (PARTIAL_PERIOD_DATA_AS_OF,)
    for metric_id in AMOUNT_METRICS:
        item = coverage[metric_id]
        assert item.status == "limited"
        assert item.qualified_item_ids == ()
        assert len(item.limited_item_ids) == 2
        assert item.reason_codes == (
            PARTIAL_PERIOD_DATA_AS_OF,
            SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
        )
    assert result.sufficiency_decision.unresolved_requirement_ids == _requirements()
    assert result.sufficiency_decision.reason_codes == (
        PARTIAL_PERIOD_DATA_AS_OF,
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    )
    assert result.analysis_input.limitations == result.sufficiency_decision.reason_codes


def test_request_containing_only_complete_month_does_not_invent_partial_limitation() -> None:
    compiled = _compiled(
        data_as_of=NOW.replace(year=2022, month=7, day=6),
        period_end_exclusive=_row().period_month.replace(month=7),
    )
    compiled, plan, batch = _batch(compiled=compiled)

    result = _run(compiled, plan, batch)

    coverage = {item.metric_id: item for item in result.evidence_bundle.requirement_coverage}
    assert all(
        coverage[metric_id].status == "covered"
        for metric_id in set(P0_SALES_METRIC_IDS) - AMOUNT_METRICS
    )
    assert all(coverage[metric_id].status == "limited" for metric_id in AMOUNT_METRICS)
    assert PARTIAL_PERIOD_DATA_AS_OF not in result.sufficiency_decision.reason_codes
    assert result.analysis_input.limitations == (SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,)


def test_envelope_governance_codes_are_preserved_without_polluting_count_coverage() -> None:
    compiled, plan, batch = _batch(
        warning_codes=("POLICY_AUDIT_WARNING",),
        limitation_codes=(
            "POLICY_FILTER_COUNTS_UNAVAILABLE",
            SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
        ),
    )

    result = _run(compiled, plan, batch)

    coverage = {item.metric_id: item for item in result.evidence_bundle.requirement_coverage}
    assert coverage["sales_order_count"].status == "covered"
    assert coverage["sales_order_count"].limited_item_ids == ()
    assert coverage["locked_sales_order_count"].status == "covered"
    assert all(coverage[metric_id].status == "limited" for metric_id in AMOUNT_METRICS)
    count_item = next(
        item
        for item in result.evidence_bundle.items
        if item.candidate.content.observation.metric_id == "sales_order_count"
    )
    assert count_item.candidate.content.observation.limitation_codes == ()
    assert count_item.candidate.warning_codes == ("POLICY_AUDIT_WARNING",)
    assert count_item.candidate.limitation_codes == (
        "POLICY_FILTER_COUNTS_UNAVAILABLE",
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    )
    assert result.sufficiency_decision.reason_codes == (SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,)
    assert result.analysis_input.limitations == (
        "POLICY_AUDIT_WARNING",
        "POLICY_FILTER_COUNTS_UNAVAILABLE",
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    )


@pytest.mark.parametrize("missing_month", (6, 7, 8))
def test_pipeline_rejects_missing_requested_first_middle_or_last_month(
    missing_month: int,
) -> None:
    compiled = _compiled(period_end_exclusive=date(2022, 9, 1))
    provenance = _provenance(compiled)
    payload = _payload(
        compiled,
        provenance,
        rows=tuple(
            _row(period_month=date(2022, month, 1)) for month in (6, 7, 8) if month != missing_month
        ),
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)

    with pytest.raises(ValueError, match="governed request month count"):
        _run(compiled, plan, batch)


def test_pipeline_rejects_extra_month_even_when_it_has_all_six_metrics() -> None:
    compiled = _compiled(period_end_exclusive=date(2022, 9, 1))
    provenance = _provenance(compiled)
    payload = _payload(
        compiled,
        provenance,
        rows=tuple(_row(period_month=date(2022, month, 1)) for month in (6, 7, 8)),
    )
    august = tuple(item for item in payload.observations if item.period_start == date(2022, 8, 1))
    september = tuple(
        item.model_copy(
            update={
                "observation_id": f"{item.observation_id}:extra-september",
                "period_start": date(2022, 9, 1),
                "period_end": date(2022, 9, 30),
                "dimension_coordinates": (
                    item.dimension_coordinates[0].model_copy(
                        update={"coordinate_value": "2022-09"}
                    ),
                ),
            }
        )
        for item in august
    )
    extra_payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(compiled.query_spec,),
        semantic_closures=(compiled.semantic_closure,),
        data_view_id="data-view:extra-request-month",
        observations=(*payload.observations, *september),
        row_count=4,
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=extra_payload)

    with pytest.raises(ValueError, match="governed request month count|exactly match"):
        _run(compiled, plan, batch)


def test_pipeline_rejects_request_exceeding_120_month_evidence_bound() -> None:
    compiled = _compiled(period_end_exclusive=date(2032, 7, 1))
    compiled, plan, batch = _batch(compiled=compiled)

    with pytest.raises(ValueError, match="120-month Evidence bound"):
        _run(compiled, plan, batch)


@pytest.mark.parametrize("tamper", ("drop_partial", "invent_partial"))
def test_pipeline_rejects_dropped_or_invented_partial_period_limitation(tamper: str) -> None:
    cutoff = (
        NOW.replace(year=2022, month=7, day=6)
        if tamper == "drop_partial"
        else NOW.replace(year=2022, month=8, day=21)
    )
    compiled = _compiled(data_as_of=cutoff)
    provenance = _provenance(compiled)
    payload = _payload(
        compiled,
        provenance,
        rows=(_row(), _row(period_month=_row().period_month.replace(month=7))),
    )
    observations = list(payload.observations)
    target_index = next(
        index
        for index, item in enumerate(observations)
        if item.metric_id == "sales_order_count" and item.period_start.month == 7
    )
    expected = () if tamper == "drop_partial" else (PARTIAL_PERIOD_DATA_AS_OF,)
    observations[target_index] = observations[target_index].model_copy(
        update={"limitation_codes": expected}
    )
    resealed_payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(compiled.query_spec,),
        semantic_closures=(compiled.semantic_closure,),
        data_view_id=f"data-view:{tamper}",
        observations=tuple(observations),
        row_count=payload.row_count,
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=resealed_payload)

    with pytest.raises(ValueError, match="limitations do not match"):
        _run(compiled, plan, batch)


@pytest.mark.parametrize("shape", ["missing", "duplicate", "extra", "wrong_coordinate"])
def test_pipeline_rejects_missing_duplicate_or_extra_metric_observation(shape: str) -> None:
    compiled = _compiled()
    provenance = _provenance(compiled)
    original = _payload(
        compiled,
        provenance,
        rows=(_row(), _row(period_month=_row().period_month.replace(month=7))),
    )
    observations = list(original.observations)
    if shape == "missing":
        observations.pop()
    elif shape == "duplicate":
        observations[-1] = observations[0].model_copy(update={"observation_id": "duplicate"})
    elif shape == "extra":
        observations.append(observations[0].model_copy(update={"observation_id": "extra"}))
    else:
        coordinate = (
            observations[-1]
            .dimension_coordinates[0]
            .model_copy(update={"coordinate_value": "2022-06"})
        )
        observations[-1] = observations[-1].model_copy(
            update={"dimension_coordinates": (coordinate,)}
        )
    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(compiled.query_spec,),
        semantic_closures=(compiled.semantic_closure,),
        data_view_id=f"data-view:{shape}",
        observations=tuple(observations),
        row_count=2,
    )
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)

    with pytest.raises(
        ValueError,
        match="every requested metric|every observed month|coordinate|unique",
    ):
        _run(compiled, plan, batch)


def test_pipeline_rejects_stale_resealed_fake_value() -> None:
    compiled, plan, batch = _batch()
    envelope = batch.results[0]
    payload = envelope.payload
    observations = list(payload.observations)
    observations[0] = observations[0].model_copy(update={"value_decimal": Decimal("999")})
    tampered_payload = payload.model_copy(update={"observations": tuple(observations)})
    tampered_envelope = envelope.model_copy(update={"payload": tampered_payload})
    tampered_batch = batch.model_copy(update={"results": (tampered_envelope,)})

    with pytest.raises(ValidationError, match="payload content hash mismatch"):
        _run(compiled, plan, tampered_batch)


def test_pipeline_rejects_resealed_freshness_beyond_data_profile_watermark() -> None:
    compiled, plan, batch = _batch()
    envelope = batch.results[0]
    forged_envelope = envelope.model_copy(
        update={
            "freshness": Freshness(
                status="known",
                data_as_of=compiled.data_profile.data_as_of.replace(year=2030),
            )
        }
    )
    forged_batch = batch.model_copy(update={"results": (forged_envelope,)})

    with pytest.raises(ValueError, match="resolved DataProfile watermark"):
        _run(compiled, plan, forged_batch)


def test_pipeline_rejects_generic_requirement_instead_of_metric_bindings() -> None:
    compiled = _compiled()
    plan = _plan(compiled).model_copy(
        update={
            "nodes": [
                _plan(compiled)
                .nodes[0]
                .model_copy(update={"requirement_ids": ["monthly-sales-generic"]})
            ],
            "required_evidence_ids": ["monthly-sales-generic"],
            "requirement_types": {"monthly-sales-generic": "analytics_observation"},
        }
    )
    compiled, plan, batch = _batch(
        compiled=compiled,
        plan=plan,
        requirements=("monthly-sales-generic",),
    )

    with pytest.raises(ValueError, match="one typed requirement per governed metric"):
        _run(compiled, plan, batch)


def test_pipeline_rejects_cross_runtime_and_missing_currency_limitation() -> None:
    compiled, plan, batch = _batch()
    other_runtime = RuntimeLineageRefV1.build(
        release_id="release:other",
        runtime_data_profile_refs=compiled.runtime_lineage.runtime_data_profile_refs,
        capability_registry_version=(compiled.runtime_lineage.capability_registry_version),
        source_binding_versions=compiled.runtime_lineage.source_binding_versions,
        policy_snapshot_version=compiled.runtime_lineage.policy_snapshot_version,
    )
    _, _, other_batch = _batch(compiled=compiled, plan=plan, runtime=other_runtime)
    with pytest.raises(ValueError, match="runtime lineage"):
        _run(compiled, plan, other_batch)

    envelope = batch.results[0]
    payload = envelope.payload
    observations = list(payload.observations)
    amount_index = next(
        index for index, value in enumerate(observations) if value.metric_id in AMOUNT_METRICS
    )
    observations[amount_index] = observations[amount_index].model_copy(
        update={"limitation_codes": ()}
    )
    tampered = payload.model_copy(update={"observations": tuple(observations)})
    tampered_envelope = envelope.model_copy(update={"payload": tampered})
    tampered_batch = batch.model_copy(update={"results": (tampered_envelope,)})
    with pytest.raises(ValidationError):
        _run(compiled, plan, tampered_batch)
