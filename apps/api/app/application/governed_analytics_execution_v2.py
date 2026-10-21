"""Pure compiler for the five fixed LF governed-analytics queries.

This module resolves no storage, executes no SQL and registers no runtime node.
It only seals an already-resolved LF closure into the existing QuerySpecV2,
ExecutionInputV2 and single-node ExecutionPlan contracts.
"""

from __future__ import annotations

from datetime import date, datetime

from app.application.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
    GovernedReportWindowV1,
)
from app.application.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    validate_execution_plan_structure,
)
from app.domain.agent_run.execution_result_v2 import (
    ANALYTICS_DATA_VIEW_V1_RESULT_SCHEMA_VERSION,
    AnalyticsFieldPolicyProjectionV1,
    AnalyticsSemanticClosureV1,
)
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.governed_parameter_bindings import (
    GovernedDateParameterV1,
    GovernedDateTimeParameterV1,
    GovernedParameterBindingsV1,
    GovernedParameterSchemaArtifactV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    P0_TIME_ROLE_DEFINITIONS_V1,
    lf_governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.analytics.sales_model import LogicalFieldRefV1
from app.domain.db.catalog import LF_ACCEPTANCE_QUERY_IDS, QueryCatalog
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

ANALYTICS_OBSERVATION_EVIDENCE_KIND = "analytics_observation"
FIXED_SALES_MONTHLY_REPORT_QUERY_IDS = (
    "sales_order_count_by_month",
    "sales_amount_total_by_month",
    "sales_actual_payable_by_month",
)


def compile_governed_lf_analytics_execution_v2(
    *,
    execution_input_id: str,
    catalog: QueryCatalog,
    query_id: str,
    closure: ResolvedLfRuntimeClosure,
    grant: AuthorizedScopeGrant,
    query_envelope_ref: VersionedArtifactRefV1,
    route_plan_ref: VersionedArtifactRefV1,
    directive: AnalysisDirectiveV2,
    runtime_lineage: RuntimeLineageRefV1,
    row_policy_refs: tuple[VersionedArtifactRefV1, ...],
    field_policy_refs: tuple[VersionedArtifactRefV1, ...],
    resolved_policies: ResolvedGovernedAnalyticsPoliciesV1,
    period_start: date | datetime,
    period_end_exclusive: date | datetime,
    timezone: str = "Asia/Shanghai",
    report_window: GovernedReportWindowV1 | None = None,
) -> tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan]:
    """Compile one fixed LF query into existing input and plan contracts."""

    _require_period_bounds(period_start, period_end_exclusive, report_window=report_window)
    if query_id not in LF_ACCEPTANCE_QUERY_IDS:
        raise ValueError("governed LF compiler accepts only the five fixed query IDs")
    item = catalog.resolve_analytics(query_id)
    if closure.query_id != query_id or closure.source_id != item.authorized_source_id:
        raise ValueError("LF runtime closure does not match the fixed catalog query")
    if (
        item.data_profile_ref != closure.data_profile.to_ref()
        or item.source_binding_ref != closure.source_binding.to_ref()
        or item.scope_grant_ref != grant.to_execution_ref()
        or item.capability_id not in grant.authorized_capability_ids
        or item.authorized_source_id not in grant.authorized_source_ids
    ):
        raise ValueError("LF catalog exceeds the resolved data or authorization closure")
    if row_policy_refs != closure.row_policy_refs or field_policy_refs != closure.field_policy_refs:
        raise ValueError("LF compiler policy refs must equal the resolved runtime closure")
    if (
        resolved_policies.request_id != grant.request_id
        or resolved_policies.trace_id != grant.trace_id
        or resolved_policies.source_ids != (item.authorized_source_id,)
        or resolved_policies.entity_ids != tuple(sorted(grant.authorized_entity_ids))
        or resolved_policies.metric_ids != item.metric_ids
        or resolved_policies.dimension_ids != item.dimension_ids
        or resolved_policies.row_policy_refs != row_policy_refs
        or resolved_policies.field_policy_refs != field_policy_refs
    ):
        raise ValueError("LF resolved policies do not exactly match catalog and grant")

    requested_versions = {ref.metric_id: ref.definition_version for ref in directive.metric_refs}
    metric_definitions = tuple(
        lf_governed_metric_by_id(value, definition_version=requested_versions.get(value))
        for value in item.metric_ids
    )
    dimension_definitions = tuple(governed_dimension_by_id(value) for value in item.dimension_ids)
    time_role_definition = next(
        (value for value in P0_TIME_ROLE_DEFINITIONS_V1 if value.time_role_id == item.time_role_id),
        None,
    )
    if time_role_definition is None:
        raise ValueError("fixed catalog time role is not published")
    status_policy_definitions = tuple(
        governed_status_policy_by_id(value.rsplit(".", 1)[0]) for value in item.status_policy_refs
    )

    parameter_schemas = tuple(
        GovernedParameterSchemaArtifactV1.create(
            query_id=item.id,
            query_version=item.query_version,
            parameter_name=parameter.name,
            value_type="datetime" if isinstance(period_start, datetime) else "date",
        )
        for parameter in item.parameters
    )
    parameter_type = (
        GovernedDateTimeParameterV1
        if isinstance(period_start, datetime)
        else GovernedDateParameterV1
    )
    parameters = (
        parameter_type(parameter_name="period_start", value=period_start),
        parameter_type(
            parameter_name="period_end_exclusive",
            value=period_end_exclusive,
        ),
    )
    catalog.require_analytics_parameter_names(
        item.id,
        tuple(parameter.parameter_name for parameter in parameters),
    )
    parameter_bindings = GovernedParameterBindingsV1.create(
        parameter_schemas=parameter_schemas,
        binding_id=f"parameter-bindings:{execution_input_id}",
        revision=1,
        query_id=item.id,
        query_version=item.query_version,
        parameters=parameters,
        analysis_directive_ref=directive.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        runtime_lineage_ref=runtime_lineage,
    )
    result_schema_ref = _result_schema_ref(item.id, item.query_version, item.result_fields)
    query_spec = GovernedAnalyticsQuerySpecV2.create_from_catalog_item(
        catalog_item=item,
        analysis_directive=directive,
        metric_definitions=metric_definitions,
        dimension_definitions=dimension_definitions,
        time_role_definition=time_role_definition,
        status_policy_definitions=status_policy_definitions,
        source_bindings=(closure.source_binding,),
        data_quality_gate=closure.data_quality_gate,
        row_policy_refs=row_policy_refs,
        field_policy_refs=field_policy_refs,
        parameter_bindings=parameter_bindings,
        spec_id=f"query-spec:{execution_input_id}",
        revision=1,
        result_schema_ref=result_schema_ref,
    )
    projection = AnalyticsFieldPolicyProjectionV1(
        query_spec_ref=query_spec.to_ref(),
        field_policy_refs=field_policy_refs,
        allowed_dimension_refs=query_spec.dimension_refs,
        allowed_logical_field_refs=_required_logical_fields(
            metric_definitions=metric_definitions,
            dimension_definitions=dimension_definitions,
            time_role_definition=time_role_definition,
            status_policy_definitions=status_policy_definitions,
        ),
    )
    semantic_closure = AnalyticsSemanticClosureV1(
        query_spec=query_spec,
        metric_definitions=metric_definitions,
        dimension_definitions=dimension_definitions,
        time_role_definition=time_role_definition,
        status_policy_definitions=status_policy_definitions,
        field_policy_projection=projection,
        data_profile_refs=query_spec.data_profile_refs,
        source_bindings=(closure.source_binding,),
        data_quality_gate=closure.data_quality_gate,
        parameter_bindings_ref=parameter_bindings.to_ref(),
    )
    execution_input = GovernedAnalyticsExecutionInputV2.create(
        execution_input_id=execution_input_id,
        revision=1,
        query_envelope_ref=query_envelope_ref,
        route_plan_ref=route_plan_ref,
        scope_grant=grant,
        analysis_directive=directive,
        query_spec=query_spec,
        parameter_schemas=parameter_schemas,
        parameter_bindings=parameter_bindings,
        data_profile=closure.data_profile,
        source_binding=closure.source_binding,
        data_quality_gate=closure.data_quality_gate,
        row_policy_refs=row_policy_refs,
        field_policy_refs=field_policy_refs,
        resolved_policies=resolved_policies,
        field_policy_projection=projection,
        semantic_closure=semantic_closure,
        runtime_lineage=runtime_lineage,
        timezone=timezone,
        report_window=report_window,
    )
    return execution_input, _single_node_plan(
        execution_input=execution_input,
        route_plan_ref=route_plan_ref,
        item=item,
    )


def _single_node_plan(*, execution_input, route_plan_ref, item) -> ExecutionPlan:
    requirements = tuple(f"metric:{metric_id}" for metric_id in item.metric_ids)
    identity = canonical_sha256(
        {
            "route_plan_ref": route_plan_ref.model_dump(mode="json", round_trip=True),
            "directive_ref": execution_input.analysis_directive.to_ref().model_dump(
                mode="json", round_trip=True
            ),
            "query_spec_ref": execution_input.query_spec.to_ref().model_dump(
                mode="json", round_trip=True
            ),
            "execution_input_ref": execution_input.to_ref().model_dump(
                mode="json", round_trip=True
            ),
        }
    )
    node_id = f"node:governed-analytics:{identity[:24]}"
    return validate_execution_plan_structure(
        ExecutionPlan(
            execution_id=f"execution:governed-analytics:{identity[:24]}",
            revision=1,
            shape="single",
            nodes=[
                ExecutionNode(
                    node_id=node_id,
                    tool_name="descriptive_analytics",
                    capability_id=item.capability_id,
                    inputs={},
                    depends_on=[],
                    requirement_ids=list(requirements),
                    source_ids=(item.authorized_source_id,),
                    entity_refs=tuple(sorted(execution_input.scope_grant.authorized_entity_ids)),
                )
            ],
            dependencies={node_id: []},
            approved_capabilities=[item.capability_id],
            source_binding_id=execution_input.source_binding.binding_id,
            required_evidence_ids=list(requirements),
            requirement_types={
                requirement: ANALYTICS_OBSERVATION_EVIDENCE_KIND for requirement in requirements
            },
            max_calls=1,
            max_elapsed_ms=item.budget.timeout_ms,
        )
    )


def combine_fixed_sales_monthly_report_execution_v2(
    compiled: tuple[tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan], ...],
) -> tuple[tuple[GovernedAnalyticsExecutionInputV2, ...], ExecutionPlan]:
    """Combine exactly three existing single-metric inputs into one existing DAG contract."""

    if len(compiled) != 3:
        raise ValueError("fixed sales monthly report requires exactly three compiled inputs")
    inputs = tuple(item[0] for item in compiled)
    plans = tuple(item[1] for item in compiled)
    if tuple(item.query_spec.query_id for item in inputs) != FIXED_SALES_MONTHLY_REPORT_QUERY_IDS:
        raise ValueError("fixed sales monthly report query order/set mismatch")
    if any(plan.shape != "single" or len(plan.nodes) != 1 for plan in plans):
        raise ValueError("fixed sales monthly report sources must be single-node plans")
    first = inputs[0]
    for item in inputs[1:]:
        if (
            item.query_envelope_ref != first.query_envelope_ref
            or item.route_plan_ref != first.route_plan_ref
            or item.scope_grant != first.scope_grant
            or item.runtime_lineage != first.runtime_lineage
            or item.data_profile != first.data_profile
            or item.source_binding != first.source_binding
            or item.data_quality_gate != first.data_quality_gate
            or item.parameter_bindings.parameters != first.parameter_bindings.parameters
        ):
            raise ValueError("fixed sales monthly report inputs do not share one closure")
    nodes = tuple(plan.nodes[0] for plan in plans)
    required_evidence = tuple(
        requirement for plan in plans for requirement in plan.required_evidence_ids
    )
    identity = canonical_sha256(
        {
            "template": "sales_monthly_v1",
            "input_refs": tuple(
                item.to_ref().model_dump(mode="json", round_trip=True) for item in inputs
            ),
            "node_ids": tuple(node.node_id for node in nodes),
        }
    )
    plan = validate_execution_plan_structure(
        ExecutionPlan(
            execution_id=f"execution:fixed-sales-monthly:{identity[:24]}",
            revision=1,
            shape="composite",
            nodes=list(nodes),
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=sorted(
                {capability for item in plans for capability in item.approved_capabilities}
            ),
            source_binding_id=first.source_binding.binding_id,
            required_evidence_ids=list(required_evidence),
            requirement_types={
                requirement: ANALYTICS_OBSERVATION_EVIDENCE_KIND
                for requirement in required_evidence
            },
            max_calls=3,
            max_elapsed_ms=max(item.max_elapsed_ms for item in plans),
        )
    )
    return inputs, plan


def _required_logical_fields(
    *,
    metric_definitions,
    dimension_definitions,
    time_role_definition,
    status_policy_definitions,
) -> tuple[LogicalFieldRefV1, ...]:
    fields = []
    for metric in metric_definitions:
        fields.extend(metric.dedupe_key_refs)
        if metric.logical_source_field is not None:
            fields.append(metric.logical_source_field)
    fields.extend(item.logical_source_field for item in dimension_definitions)
    fields.append(time_role_definition.logical_source_field)
    for policy in status_policy_definitions:
        fields.extend(policy.required_non_null_fields)
    unique = {
        (item.source_entity, item.logical_field_id, item.definition_version): item
        for item in fields
    }
    return tuple(unique[key] for key in sorted(unique))


def _result_schema_ref(
    query_id: str,
    query_version: str,
    result_fields: tuple[str, ...],
) -> VersionedArtifactRefV1:
    payload = {
        "query_id": query_id,
        "query_version": query_version,
        "result_fields": result_fields,
    }
    return VersionedArtifactRefV1(
        artifact_id=f"analytics-result-schema:{query_id}:{query_version}",
        artifact_schema_version=ANALYTICS_DATA_VIEW_V1_RESULT_SCHEMA_VERSION,
        revision=1,
        artifact_hash=canonical_sha256(payload),
    )


def _require_period_bounds(
    period_start: date | datetime,
    period_end_exclusive: date | datetime,
    *,
    report_window: GovernedReportWindowV1 | None,
) -> None:
    if type(period_start) is not type(period_end_exclusive) or period_start >= period_end_exclusive:
        raise ValueError("governed LF periods must be ordered and use one temporal type")
    if report_window is None:
        if (
            isinstance(period_start, datetime)
            or period_start.day != 1
            or period_end_exclusive.day != 1
        ):
            raise ValueError("governed LF periods must be ordered whole-month boundaries")
        return
    if not isinstance(period_start, datetime) or (
        period_start.tzinfo is None
        or period_start.utcoffset() is None
        or period_end_exclusive.tzinfo is None
        or period_end_exclusive.utcoffset() is None
    ):
        raise ValueError("report LF periods must be exact timezone-aware instants")
    if (period_start, period_end_exclusive) != (
        report_window.start_at,
        report_window.end_at_exclusive,
    ):
        raise ValueError("report LF periods must equal the report window")


__all__ = [
    "FIXED_SALES_MONTHLY_REPORT_QUERY_IDS",
    "combine_fixed_sales_monthly_report_execution_v2",
    "compile_governed_lf_analytics_execution_v2",
]
