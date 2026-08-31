from __future__ import annotations

from datetime import date

import pytest

import app.application.lf_runtime_closure as runtime_module
from app.application.governed_analytics_execution_v2 import (
    FIXED_SALES_MONTHLY_REPORT_QUERY_IDS,
    combine_fixed_sales_monthly_report_execution_v2,
    compile_governed_lf_analytics_execution_v2,
)
from app.application.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.domain.agent_run.execution_result import RequestRef
from app.application.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    P0_TIME_ROLE_DEFINITIONS_V1,
    governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.source_binding import (
    LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2,
    LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2,
)
from app.domain.db.catalog import (
    LF_ACCEPTANCE_QUERY_IDS,
    LF_LOGISTICS_SOURCE_ID,
    LF_SALES_SOURCE_ID,
    build_lf_acceptance_analytics_catalog,
)
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.tests.test_lf_acceptance_query_catalog import _gate, _grant, _profile


def _ref(artifact_id: str, schema: str, seed: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=seed * 64,
    )


def _fixture(monkeypatch: pytest.MonkeyPatch, query_id: str):
    sales_profile = _profile("sales")
    logistics_profile = _profile("logistics")
    sales_gate = _gate(sales_profile, "sales")
    logistics_gate = _gate(logistics_profile, "logistics")
    sales_grant = _grant(sales_profile, LF_SALES_SOURCE_ID).model_copy(
        update={
            "row_policy_refs": ("row-policy:analyst-smoke-v1",),
            "field_policy_refs": ("field-policy:analyst-smoke-v1",),
        }
    )
    logistics_grant = _grant(logistics_profile, LF_LOGISTICS_SOURCE_ID).model_copy(
        update={
            "row_policy_refs": ("row-policy:analyst-smoke-v1",),
            "field_policy_refs": ("field-policy:analyst-smoke-v1",),
        }
    )
    catalog = build_lf_acceptance_analytics_catalog(
        sales_profile=sales_profile,
        logistics_profile=logistics_profile,
        sales_data_quality_gate=sales_gate,
        logistics_data_quality_gate=logistics_gate,
        sales_grant=sales_grant,
        logistics_grant=logistics_grant,
    )
    is_sales = query_id.startswith("sales_")
    profile = sales_profile if is_sales else logistics_profile
    gate = sales_gate if is_sales else logistics_gate
    grant = sales_grant if is_sales else logistics_grant
    template = (
        LF_SALES_ORDER_SOURCE_BINDING_TEMPLATE_V2
        if is_sales
        else LF_LOGISTICS_SHIPMENT_SOURCE_BINDING_TEMPLATE_V2
    )
    binding = template.publish(profile=profile, status="enabled")
    source_id = LF_SALES_SOURCE_ID if is_sales else LF_LOGISTICS_SOURCE_ID
    source_queries = LF_ACCEPTANCE_QUERY_IDS[:3] if is_sales else LF_ACCEPTANCE_QUERY_IDS[3:]
    policy = runtime_module._LfRuntimeSourcePolicy(
        source_id=source_id,
        source_role="sales" if is_sales else "logistics",
        owner="DISSUSER" if is_sales else "EXPUSER",
        table="LF_CESHI",
        profile_version=profile.profile_version,
        binding_version=binding.binding_version,
        schema_fingerprint=profile.schema_fingerprint,
        profile_ref=profile.to_ref(),
        binding_ref=binding.to_ref(),
        gate_ref=gate.to_ref(),
        quality_policy_ref=gate.policy_ref,
        binding_template=template,
        query_ids=source_queries,
        fact_grain="sales_order_head" if is_sales else "logistics_shipment",
        dedupe_key_ids=("source_order_id",) if is_sales else ("source_shipment_id",),
    )
    monkeypatch.setattr(runtime_module, "_LF_RUNTIME_POLICIES", {source_id: policy})
    row_refs = runtime_module._refs_for_grant_ids(
        grant.row_policy_refs,
        descriptors=runtime_module._LF_ROW_POLICY_DESCRIPTORS,
    )
    field_refs = runtime_module._refs_for_grant_ids(
        grant.field_policy_refs,
        descriptors=runtime_module._LF_FIELD_POLICY_DESCRIPTORS,
    )
    closure = ResolvedLfRuntimeClosure(
        query_id=query_id,
        source_id=source_id,
        data_profile=profile,
        source_binding=binding,
        data_quality_gate=gate,
        schema_fingerprint=profile.schema_fingerprint,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )
    item = catalog.resolve_analytics(query_id)
    metric = governed_metric_by_id(item.metric_ids[0])
    dimension = governed_dimension_by_id(item.dimension_ids[0])
    time_role = next(
        value for value in P0_TIME_ROLE_DEFINITIONS_V1 if value.time_role_id == item.time_role_id
    )
    statuses = tuple(
        governed_status_policy_by_id(value.rsplit(".", 1)[0]) for value in item.status_policy_refs
    )
    directive = AnalysisDirectiveV2(
        directive_id=f"directive:{query_id}",
        analysis_kind="descriptive_analysis",
        resolved_query=f"fixed LF query {query_id}",
        metric_refs=(
            MetricRefV2(metric_id=metric.metric_id, definition_version=metric.definition_version),
        ),
        dimension_refs=(
            DimensionRefV2(
                dimension_id=dimension.dimension_id, definition_version=dimension.definition_version
            ),
        ),
        time_role_ref=TimeRoleRefV2(
            time_role_id=time_role.time_role_id, definition_version=time_role.definition_version
        ),
        filter_policy_refs=tuple(
            StatusPolicyRefV1(
                status_policy_id=value.status_policy_id, definition_version=value.definition_version
            )
            for value in statuses
        ),
        semantic_registry_version="analytics-registry.v1",
    )
    policies = ResolvedGovernedAnalyticsPoliciesV1(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        source_ids=(source_id,),
        entity_ids=(),
        metric_ids=item.metric_ids,
        dimension_ids=item.dimension_ids,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )
    runtime = RuntimeLineageRefV1.build(
        release_id="release:lf-compiler-test",
        runtime_data_profile_refs=(profile.to_ref(),),
        capability_registry_version=grant.capability_registry_version,
        source_binding_versions=(binding.binding_version,),
        policy_snapshot_version="policy-snapshot:lf-test.v1",
    )
    return catalog, closure, grant, directive, runtime, row_refs, field_refs, policies


@pytest.mark.parametrize("query_id", LF_ACCEPTANCE_QUERY_IDS)
def test_compiler_builds_one_closed_input_and_single_node_plan(
    monkeypatch: pytest.MonkeyPatch,
    query_id: str,
) -> None:
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch, query_id
    )
    execution_input, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id=f"input:{query_id}",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
        route_plan_ref=_ref(f"route:{query_id}", ROUTE_PLAN_SCHEMA_VERSION, "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2025, 1, 1),
        period_end_exclusive=date(2025, 3, 1),
    )

    assert execution_input.query_spec.query_id == query_id
    assert execution_input.query_spec.period_start == date(2025, 1, 1)
    assert execution_input.query_spec.period_end_exclusive == date(2025, 3, 1)
    assert execution_input.row_policy_refs == row_refs
    assert execution_input.field_policy_refs == field_refs
    assert plan.shape == "single"
    assert len(plan.nodes) == 1
    assert plan.nodes[0].inputs == {}
    assert plan.nodes[0].source_ids == (closure.source_id,)
    assert plan.max_calls == 1


def test_compiler_rejects_unknown_query_and_partial_month(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = _fixture(monkeypatch, LF_ACCEPTANCE_QUERY_IDS[0])
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = values
    kwargs = {
        "execution_input_id": "input:invalid",
        "catalog": catalog,
        "query_id": LF_ACCEPTANCE_QUERY_IDS[0],
        "closure": closure,
        "grant": grant,
        "query_envelope_ref": _ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
        "route_plan_ref": _ref("route:invalid", ROUTE_PLAN_SCHEMA_VERSION, "d"),
        "directive": directive,
        "runtime_lineage": runtime,
        "row_policy_refs": row_refs,
        "field_policy_refs": field_refs,
        "resolved_policies": policies,
        "period_start": date(2025, 1, 2),
        "period_end_exclusive": date(2025, 3, 1),
    }
    with pytest.raises(ValueError, match="whole-month"):
        compile_governed_lf_analytics_execution_v2(**kwargs)
    kwargs["period_start"] = date(2025, 1, 1)
    kwargs["query_id"] = "caller_sql"
    with pytest.raises(ValueError, match="five fixed"):
        compile_governed_lf_analytics_execution_v2(**kwargs)


def test_fixed_sales_monthly_report_combines_three_single_metric_nodes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    route_ref = _ref("route:fixed-sales-monthly", ROUTE_PLAN_SCHEMA_VERSION, "d")
    compiled = []
    for query_id in FIXED_SALES_MONTHLY_REPORT_QUERY_IDS:
        catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
            monkeypatch, query_id
        )
        compiled.append(
            compile_governed_lf_analytics_execution_v2(
                execution_input_id=f"input:fixed-report:{query_id}",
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
                period_start=date(2025, 6, 1),
                period_end_exclusive=date(2025, 7, 1),
            )
        )

    inputs, plan = combine_fixed_sales_monthly_report_execution_v2(tuple(compiled))

    assert len(inputs) == 3
    assert all(len(item.query_spec.metric_refs) == 1 for item in inputs)
    assert plan.shape == "composite"
    assert len(plan.nodes) == 3
    assert plan.max_calls == 3
    assert plan.required_evidence_ids == [
        "metric:sales_order_count",
        "metric:sales_amount_total",
        "metric:sales_actual_payable_total",
    ]


def test_execution_control_accepts_only_the_exact_lf_logical_policy_refs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query_id = LF_ACCEPTANCE_QUERY_IDS[0]
    catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = _fixture(
        monkeypatch, query_id
    )
    execution_input, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id=f"input:{query_id}:control",
        catalog=catalog,
        query_id=query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=_ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c"),
        route_plan_ref=_ref(f"route:{query_id}", ROUTE_PLAN_SCHEMA_VERSION, "d"),
        directive=directive,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
        resolved_policies=policies,
        period_start=date(2025, 1, 1),
        period_end_exclusive=date(2025, 3, 1),
    )
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id="run:lf-control",
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash="c" * 64,
        context_packet_id="context:lf-control",
        context_packet_revision=1,
    )
    binding = bind_execution_plan_v2(
        plan,
        binding_id="binding:lf-control",
        grant=grant,
        request_ref=request_ref,
        runtime_ref=runtime,
        query_spec=execution_input.query_spec,
        data_profiles=(closure.data_profile,),
        source_bindings=(closure.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        route_plan_id="route:lf-control",
        route_plan_revision=1,
        route_plan_hash="d" * 64,
    )
    context = build_execution_control_context_v2(
        plan,
        context_id="control:lf-control",
        binding=binding,
        grant=grant,
        query_spec=execution_input.query_spec,
        data_profiles=(closure.data_profile,),
        source_bindings=(closure.source_binding,),
        row_policies=row_refs,
        field_policies=field_refs,
        validated_at=grant.issued_at,
    )

    assert context.binding.row_policy_refs == row_refs
    with pytest.raises(ValueError, match="row-policy"):
        bind_execution_plan_v2(
            plan,
            binding_id="binding:lf-invalid",
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime,
            query_spec=execution_input.query_spec,
            data_profiles=(closure.data_profile,),
            source_bindings=(closure.source_binding,),
            row_policies=(row_refs[0].model_copy(update={"artifact_schema_version": "wrong.v1"}),),
            field_policies=field_refs,
            route_plan_id="route:lf-control",
            route_plan_revision=1,
            route_plan_hash="d" * 64,
        )
