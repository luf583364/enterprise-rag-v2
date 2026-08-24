"""Pure compiler for the five fixed LF governed-analytics queries.

This module resolves no storage, executes no SQL and registers no runtime node.
It only seals an already-resolved LF closure into the existing QuerySpecV2,
ExecutionInputV2 and single-node ExecutionPlan contracts.
"""

from __future__ import annotations

from datetime import date, datetime

from app.application.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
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
    GovernedParameterBindingsV1,
    GovernedParameterSchemaArtifactV1,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    P0_TIME_ROLE_DEFINITIONS_V1,
    governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.analytics.sales_model import LogicalFieldRefV1
from app.domain.db.catalog import LF_ACCEPTANCE_QUERY_IDS, QueryCatalog
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

ANALYTICS_OBSERVATION_EVIDENCE_KIND = "analytics_observation"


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
    period_start: date,
    period_end_exclusive: date,
    timezone: str = "Asia/Shanghai",
) -> tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan]:
    """Compile one fixed LF query into existing input and plan contracts."""

    _require_whole_month_bounds(period_start, period_end_exclusive)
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
    if (
        row_policy_refs != closure.row_policy_refs
        or field_policy_refs != closure.field_policy_refs
    ):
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

    metric_definitions = tuple(governed_metric_by_id(value) for value in item.metric_ids)
    dimension_definitions = tuple(governed_dimension_by_id(value) for value in item.dimension_ids)
    time_role_definition = next(
        (
            value
            for value in P0_TIME_ROLE_DEFINITIONS_V1
            if value.time_role_id == item.time_role_id
        ),
        None,
    )
    if time_role_definition is None:
        raise ValueError("fixed catalog time role is not published")
    status_policy_definitions = tuple(
        governed_status_policy_by_id(value.rsplit(".", 1)[0])
        for value in item.status_policy_refs
    )

    parameter_schemas = tuple(
        GovernedParameterSchemaArtifactV1.create(
            query_id=item.id,
            query_version=item.query_version,
            parameter_name=parameter.name,
        )
        for parameter in item.parameters
    )
    parameters = (
        GovernedDateParameterV1(parameter_name="period_start", value=period_start),
        GovernedDateParameterV1(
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
                    entity_refs=tuple(
                        sorted(execution_input.scope_grant.authorized_entity_ids)
                    ),
                )
            ],
            dependencies={node_id: []},
            approved_capabilities=[item.capability_id],
            source_binding_id=execution_input.source_binding.binding_id,
            required_evidence_ids=list(requirements),
            requirement_types={
                requirement: ANALYTICS_OBSERVATION_EVIDENCE_KIND
                for requirement in requirements
            },
            max_calls=1,
            max_elapsed_ms=item.budget.timeout_ms,
        )
    )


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


def _require_whole_month_bounds(period_start: date, period_end_exclusive: date) -> None:
    if (
        isinstance(period_start, datetime)
        or isinstance(period_end_exclusive, datetime)
        or not isinstance(period_start, date)
        or not isinstance(period_end_exclusive, date)
        or period_start >= period_end_exclusive
        or period_start.day != 1
        or period_end_exclusive.day != 1
    ):
        raise ValueError("governed LF periods must be ordered whole-month boundaries")


__all__ = ["compile_governed_lf_analytics_execution_v2"]
