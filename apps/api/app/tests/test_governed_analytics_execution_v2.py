from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

import app.application.data_services.lf_runtime_closure as runtime_module
from app.application.execution.governed_analytics_execution_v2 import (
    FIXED_SALES_MONTHLY_REPORT_QUERY_IDS,
    combine_fixed_sales_monthly_report_execution_v2,
    compile_governed_lf_analytics_execution_v2,
)
from app.application.execution.standard_sales_report_plan_compiler import (
    SalesMetricCompilationSource,
    compile_standard_sales_report_plan,
)
from app.application.execution.governed_analytics_tool_v2 import (
    GovernedAnalyticsToolError,
    _map_rows_to_payload,
    _require_precise_time_support,
)
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.domain.agent_run.execution_result import RequestRef
from app.application.data_services.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.planning import MAX_EXECUTION_ELAPSED_MS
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
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.reporting.report_period_policy import resolve_report_period
from app.domain.reporting.request_plan_v1 import (
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)
from app.tests.test_lf_acceptance_query_catalog import _gate, _grant, _profile


def _ref(artifact_id: str, schema: str, seed: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=seed * 64,
    )


def _fixture(
    monkeypatch: pytest.MonkeyPatch,
    query_id: str,
    *,
    report_authorized: bool = False,
    sales_profile_updates: dict[str, object] | None = None,
):
    sales_profile = _profile("sales", **(sales_profile_updates or {}))
    logistics_profile = _profile("logistics")
    sales_gate = _gate(sales_profile, "sales")
    logistics_gate = _gate(logistics_profile, "logistics")
    sales_grant = _grant(sales_profile, LF_SALES_SOURCE_ID).model_copy(
        update={
            "row_policy_refs": ("row-policy:analyst-smoke-v1",),
            "field_policy_refs": ("field-policy:analyst-smoke-v1",),
            **(
                {
                    "requested_goal_types": (
                        "business.descriptive_analysis",
                        "delivery.report_request",
                    ),
                    "authorized_goal_types": (
                        "business.descriptive_analysis",
                        "delivery.report_request",
                    ),
                    "authorized_capability_ids": (
                        "descriptive_analytics",
                        "report_generation",
                    ),
                }
                if report_authorized
                else {}
            ),
        }
    )
    logistics_grant = _grant(logistics_profile, LF_LOGISTICS_SOURCE_ID).model_copy(
        update={
            "row_policy_refs": ("row-policy:analyst-smoke-v1",),
            "field_policy_refs": ("field-policy:analyst-smoke-v1",),
            **(
                {
                    "requested_goal_types": (
                        "business.descriptive_analysis",
                        "delivery.report_request",
                    ),
                    "authorized_goal_types": (
                        "business.descriptive_analysis",
                        "delivery.report_request",
                    ),
                    "authorized_capability_ids": (
                        "descriptive_analytics",
                        "report_generation",
                    ),
                }
                if report_authorized
                else {}
            ),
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


def _standard_report_compilation(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
    *,
    period_mode: str = "completed",
    sales_profile_updates: dict[str, object] | None = None,
):
    as_of = datetime(2025, 12, 15, 12, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    policy = resolve_report_period(
        granularity=granularity,
        period_mode=period_mode,
        as_of=as_of,
        timezone="Asia/Shanghai",
    )
    metric_sources = []
    common = None
    for query_id in FIXED_SALES_MONTHLY_REPORT_QUERY_IDS:
        values = _fixture(
            monkeypatch,
            query_id,
            report_authorized=True,
            sales_profile_updates=sales_profile_updates,
        )
        catalog, closure, grant, directive, runtime, row_refs, field_refs, policies = values
        common = catalog, grant, runtime, row_refs, field_refs
        metric_sources.append(
            SalesMetricCompilationSource(
                query_id=query_id,
                closure=closure,
                directive=directive,
                resolved_policies=policies,
            )
        )
    assert common is not None
    catalog, grant, runtime, row_refs, field_refs = common
    query_ref = _ref(grant.request_id, QUERY_ENVELOPE_SCHEMA_VERSION, "c")
    route_ref = _ref("route:standard-sales", ROUTE_PLAN_SCHEMA_VERSION, "d")
    request = StandardReportRequestV1(
        report_family_id="sales_standard_v1",
        main_period=ReportingPeriodRequestV1(
            period_type=granularity,
            period_start=policy.primary_window.start_at.date(),
            period_end=(policy.primary_window.end_at_exclusive - timedelta(microseconds=1)).date(),
        ),
        period_mode=period_mode,
        timezone="Asia/Shanghai",
        locale="zh-CN",
        report_profile_ref=VersionedArtifactRefV1(
            artifact_id=f"report-profile:sales_standard_v1:{granularity}",
            artifact_schema_version="report-profile.v1",
            revision=1,
            artifact_hash=canonical_sha256(
                {
                    "family": "sales_standard_v1",
                    "granularity": granularity,
                    "revision": 1,
                }
            ),
        ),
    )
    report_plan = ReportRequestPlanV1(
        report_request_plan_id=f"report-request-plan:{granularity}:{period_mode}",
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        query_envelope_ref=query_ref,
        route_plan_ref=route_ref,
        report_goal_id="goal:standard-sales-report",
        request=request,
    )
    compilation = compile_standard_sales_report_plan(
        report_request_plan=report_plan,
        period_policy=policy,
        catalog=catalog,
        metric_sources=tuple(metric_sources),
        grant=grant,
        runtime_lineage=runtime,
        row_policy_refs=row_refs,
        field_policy_refs=field_refs,
    )
    return compilation, report_plan, policy, tuple(metric_sources), common


@pytest.mark.parametrize(
    ("granularity", "expected_nodes", "expected_roles"),
    [
        ("day", 27, {"primary", "previous_period", "trend"}),
        ("week", 63, {"primary", "previous_period", "trend"}),
        ("month", 45, {"primary", "previous_period", "trend", "year_over_year"}),
    ],
)
def test_standard_sales_profiles_compile_exact_registered_window_nodes(
    monkeypatch: pytest.MonkeyPatch,
    granularity: str,
    expected_nodes: int,
    expected_roles: set[str],
) -> None:
    compilation, report_plan, _, _, _ = _standard_report_compilation(monkeypatch, granularity)

    assert len(compilation.inputs) == expected_nodes
    assert len(compilation.plan.nodes) == expected_nodes
    assert compilation.plan.max_calls == expected_nodes
    assert compilation.plan.max_elapsed_ms == MAX_EXECUTION_ELAPSED_MS
    assert all(item.query_spec.budget.timeout_ms == 15_000 for item in compilation.inputs)
    assert tuple(compilation.node_inputs) == tuple(node.node_id for node in compilation.plan.nodes)
    assert {item.report_window.window_role for item in compilation.inputs} == expected_roles
    assert all(item.report_window is not None for item in compilation.inputs)
    assert all(
        item.report_window.report_request_plan_ref.model_dump() == report_plan.to_ref().model_dump()
        for item in compilation.inputs
    )
    assert all(node.tool_name == "descriptive_analytics" for node in compilation.plan.nodes)
    assert all(node.tool_name != "report_generate" for node in compilation.plan.nodes)
    assert compilation.plan.execution_id.startswith("execution:standard-report:sales_standard_v1:")
    assert all(
        item.execution_input_id.startswith("input:standard-report:sales_standard_v1:")
        for item in compilation.inputs
    )


def test_current_to_date_keeps_exact_aware_primary_and_prior_period_local_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, _, policy, _, _ = _standard_report_compilation(
        monkeypatch,
        "day",
        period_mode="current_to_date",
    )
    primary = [
        item.report_window
        for item in compilation.inputs
        if item.report_window is not None and item.report_window.window_role == "primary"
    ][0]
    comparison = [
        item.report_window
        for item in compilation.inputs
        if item.report_window is not None and item.report_window.window_role == "previous_period"
    ][0]

    assert primary.start_at == policy.primary_window.start_at
    assert primary.end_at_exclusive == policy.primary_window.end_at_exclusive
    assert comparison.start_at == datetime(2025, 12, 14, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert primary.end_at_exclusive.replace(tzinfo=None) - primary.start_at.replace(
        tzinfo=None
    ) == comparison.end_at_exclusive.replace(tzinfo=None) - comparison.start_at.replace(tzinfo=None)


def test_standard_sales_compiler_rejects_reordered_metrics_and_period_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, report_plan, policy, metric_sources, common = _standard_report_compilation(
        monkeypatch, "day"
    )
    assert compilation.plan.nodes
    catalog, grant, runtime, row_refs, field_refs = common
    with pytest.raises(ValueError, match="missing, duplicated, or reordered"):
        compile_standard_sales_report_plan(
            report_request_plan=report_plan,
            period_policy=policy,
            catalog=catalog,
            metric_sources=tuple(reversed(metric_sources)),
            grant=grant,
            runtime_lineage=runtime,
            row_policy_refs=row_refs,
            field_policy_refs=field_refs,
        )
    wrong_policy = resolve_report_period(
        granularity="day",
        period_mode="completed",
        as_of=datetime(2025, 12, 16, 12, tzinfo=ZoneInfo("Asia/Shanghai")),
        timezone="Asia/Shanghai",
    )
    with pytest.raises(ValueError, match="profile or period"):
        compile_standard_sales_report_plan(
            report_request_plan=report_plan,
            period_policy=wrong_policy,
            catalog=catalog,
            metric_sources=metric_sources,
            grant=grant,
            runtime_lineage=runtime,
            row_policy_refs=row_refs,
            field_policy_refs=field_refs,
        )


def test_report_window_projection_preserves_exact_day_without_month_alias() -> None:
    monkeypatch = pytest.MonkeyPatch()
    try:
        compilation, _, _, _, _ = _standard_report_compilation(monkeypatch, "day")
        execution_input = compilation.inputs[0]
        window = execution_input.report_window
        assert window is not None
        payload = _map_rows_to_payload(
            execution_input,
            rows=((window.start_at.date().replace(day=1), Decimal("3")),),
            data_view_id="view:report-day",
            source_provenance_hash="f" * 64,
        )
        observation = payload.observations[0]
        assert observation.report_window == window
        assert observation.period_start == window.start_at.date()
        assert (
            observation.period_end == (window.end_at_exclusive - timedelta(microseconds=1)).date()
        )
        assert observation.dimension_coordinates[0].coordinate_value.endswith("-12")
        with pytest.raises(GovernedAnalyticsToolError, match="RESULT_REJECTED"):
            _map_rows_to_payload(
                execution_input,
                rows=((date(2025, 11, 1), Decimal("3")),),
                data_view_id="view:wrong-month",
                source_provenance_hash="f" * 64,
            )
    finally:
        monkeypatch.undo()


def test_report_window_rejects_a_connector_without_precise_datetime_support() -> None:
    monkeypatch = pytest.MonkeyPatch()
    try:
        compilation, _, _, _, _ = _standard_report_compilation(
            monkeypatch,
            "day",
            period_mode="current_to_date",
        )
        with pytest.raises(GovernedAnalyticsToolError, match="PRECISE_TIME_UNAVAILABLE"):
            _require_precise_time_support(object(), compilation.inputs[0], db_slot="missing")
    finally:
        monkeypatch.undo()


def test_monthly_optional_trend_and_yoy_are_omitted_without_source_coverage() -> None:
    monkeypatch = pytest.MonkeyPatch()
    try:
        compilation, _, _, _, _ = _standard_report_compilation(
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
        roles = {
            item.report_window.window_role
            for item in compilation.inputs
            if item.report_window is not None
        }
        assert roles == {"primary", "previous_period"}
        assert len(compilation.plan.nodes) == 6
    finally:
        monkeypatch.undo()
