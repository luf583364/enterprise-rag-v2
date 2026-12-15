"""Pure compiler for the five fixed LF governed-analytics queries.

This module resolves no storage, executes no SQL and registers no runtime node.
It only seals an already-resolved LF closure into the existing QuerySpecV2,
ExecutionInputV2 and single-node ExecutionPlan contracts.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import uuid4

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.dynamic_analysis_execution_loop import PreparedExecutionStepV1
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)

from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
    GovernedReportWindowV1,
)
from app.application.data_services.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.application.data_services.lf_analytics_request import select_lf_metric_request
from app.domain.agent_run.execution_loop import (
    GovernedQueryCandidateV1,
    ExecutionLoopAnchorV1,
    ExecutionStepProposalV1,
)
from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    validate_execution_plan_structure,
)
from app.domain.agent_run.planning import AgentExecutionBudget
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


def dynamic_analytics_query_eligible(
    query_envelope_schema: str,
    query_id: str,
    *,
    is_report: bool = False,
) -> bool:
    """Limit the initial dynamic adapter to approved natural-language sales queries."""
    return (
        not is_report
        and query_envelope_schema in {"query-envelope.v1", "query-envelope.v3"}
        and query_id in {"sales_order_count_by_month", "sales_amount_total_by_month"}
    )


def dynamic_analytics_execution_budget(plan: ExecutionPlan) -> AgentExecutionBudget:
    """Freeze the existing server defaults once; child plans retain their own limits."""
    defaults = AgentExecutionBudget()
    return AgentExecutionBudget(
        max_calls=defaults.max_calls,
        max_elapsed_ms=min(defaults.max_elapsed_ms, plan.max_elapsed_ms),
        max_calls_by_tool={"descriptive_analytics": defaults.max_calls},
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
        provider_data_version=closure.provider_data_version,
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


def compile_governed_query_candidate_v1(
    *,
    candidate: GovernedQueryCandidateV1,
    root_input: GovernedAnalyticsExecutionInputV2,
    catalog: QueryCatalog,
    closure: ResolvedLfRuntimeClosure,
    execution_input_id: str,
    now: datetime,
) -> tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan]:
    """Compile a scoped logical candidate; no model, lookup or dispatch occurs.

    Both operations retrieve the registered monthly facts. Analysis owns period
    aggregates; the original proposal retains its requested operation.
    """
    candidate = GovernedQueryCandidateV1.model_validate(candidate.model_dump())
    root = GovernedAnalyticsExecutionInputV2.model_validate(root_input.model_dump())
    directive, spec, grant = root.analysis_directive, root.query_spec, root.scope_grant
    if (
        candidate.metric_ref.metric_id not in {"sales_amount_total", "sales_order_count"}
        or candidate.dimension_ref.dimension_id != "sales_month"
        or directive.metric_refs != (candidate.metric_ref,)
        or directive.dimension_refs != (candidate.dimension_ref,)
    ):
        raise ValueError("candidate must match the original single approved metric and dimension")
    if root.report_window is not None or execution_input_id == root.execution_input_id:
        raise ValueError("candidate requires a distinct child input and a monthly root input")
    if (
        not isinstance(now, datetime)
        or now.tzinfo is None
        or now.utcoffset() is None
        or not grant.issued_at <= now < grant.expires_at
        or grant.authorization_revalidate_at is not None
        and now >= grant.authorization_revalidate_at
    ):
        raise ValueError("candidate requires current authorization before compilation")
    try:
        start, end = (
            date.fromisoformat(value) for value in (directive.time_scope or "").split("/")
        )
        end_exclusive = end + timedelta(days=1)
    except (ValueError, OverflowError) as exc:
        raise ValueError("candidate requires an explicit original time scope") from exc
    if (
        isinstance(spec.period_start, datetime)
        or isinstance(spec.period_end_exclusive, datetime)
        or not start <= candidate.period_start < candidate.period_end_exclusive <= end_exclusive
        or not spec.period_start
        <= candidate.period_start
        < candidate.period_end_exclusive
        <= spec.period_end_exclusive
    ):
        raise ValueError("candidate period exceeds its original Directive or QuerySpec")
    selection = select_lf_metric_request(candidate.metric_ref.metric_id)
    if (
        spec.query_id != selection.query_id
        or closure.query_id != selection.query_id
        or closure.data_profile.to_ref() != root.data_profile.to_ref()
        or closure.source_binding.to_ref() != root.source_binding.to_ref()
        or closure.data_quality_gate.to_ref() != root.data_quality_gate.to_ref()
        or closure.schema_fingerprint != root.data_profile.schema_fingerprint
        or closure.row_policy_refs != root.row_policy_refs
        or closure.field_policy_refs != root.field_policy_refs
    ):
        raise ValueError("candidate cannot replace its original source or policy closure")
    child, plan = compile_governed_lf_analytics_execution_v2(
        execution_input_id=execution_input_id,
        catalog=catalog,
        query_id=selection.query_id,
        closure=closure,
        grant=grant,
        query_envelope_ref=root.query_envelope_ref,
        route_plan_ref=root.route_plan_ref,
        directive=directive,
        runtime_lineage=root.runtime_lineage,
        row_policy_refs=root.row_policy_refs,
        field_policy_refs=root.field_policy_refs,
        resolved_policies=root.resolved_policies,
        period_start=candidate.period_start,
        period_end_exclusive=candidate.period_end_exclusive,
        timezone=root.timezone,
    )
    if child.query_spec.query_catalog_ref != spec.query_catalog_ref:
        raise ValueError("candidate catalog must match its exact original catalog reference")
    return child, plan


def governed_analytics_query_fingerprint_v1(
    execution_input: GovernedAnalyticsExecutionInputV2,
) -> str:
    """Physical query identity, excluding proposal/step/artifact scheduling IDs."""
    source = GovernedAnalyticsExecutionInputV2.model_validate(execution_input.model_dump())
    spec = source.query_spec.model_dump(mode="json", round_trip=True)
    identity = {
        name: spec[name]
        for name in (
            "query_id",
            "query_version",
            "query_template_hash",
            "query_catalog_ref",
            "source_id",
            "entity_id",
            "metric_refs",
            "dimension_refs",
            "time_role_ref",
            "filter_policy_refs",
            "metric_definition_refs",
            "dimension_definition_refs",
            "time_role_definition_ref",
            "status_policy_definition_refs",
            "source_binding_refs",
            "data_profile_refs",
            "data_quality_gate_ref",
            "scope_grant_ref",
            "row_policy_refs",
            "field_policy_refs",
            "expected_fact_grain",
            "dedupe_key_refs",
            "result_schema_ref",
            "budget",
        )
    }
    identity.update(
        fingerprint_schema="governed-analytics-physical-query-fingerprint.v1",
        parameters=source.parameter_bindings.model_dump(mode="json", round_trip=True)["parameters"],
        runtime_lineage=source.runtime_lineage.model_dump(mode="json", round_trip=True),
        timezone=source.timezone,
    )
    return canonical_sha256(identity)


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


def prepare_governed_analysis_step_v1(
    proposal: ExecutionStepProposalV1,
    *,
    root_input: GovernedAnalyticsExecutionInputV2,
    anchor: ExecutionLoopAnchorV1,
    catalog: QueryCatalog,
    closure: ResolvedLfRuntimeClosure,
    now: datetime,
) -> PreparedExecutionStepV1:
    """Compile only the current proposal through the original monthly compiler/control gates."""
    proposal = ExecutionStepProposalV1.model_validate(proposal.model_dump())
    if proposal.action != "execute" or len(proposal.queries) > anchor.execution_budget.max_calls:
        raise ValueError("step must contain a bounded current query set")
    compiled = tuple(
        compile_governed_query_candidate_v1(
            candidate=candidate,
            root_input=root_input,
            catalog=catalog,
            closure=closure,
            execution_input_id="dynamic-input:" + uuid4().hex,
            now=now,
        )
        for candidate in proposal.queries
    )
    inputs = tuple(source for source, _plan in compiled)
    nodes = [
        plan.nodes[0].model_copy(
            update={
                "inputs": {
                    "execution_input_id": source.execution_input_id,
                    "execution_input_hash": source.content_hash,
                }
            }
        )
        for source, plan in compiled
    ]
    first = compiled[0][1]
    identity = canonical_sha256(
        {
            "step": proposal.to_ref().model_dump(mode="json"),
            "inputs": [source.to_ref().model_dump(mode="json") for source in inputs],
        }
    )
    plan = validate_execution_plan_structure(
        ExecutionPlan(
            execution_id="dynamic-plan:" + identity[:32],
            revision=1,
            shape="single" if len(nodes) == 1 else "composite",
            nodes=nodes,
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=first.approved_capabilities,
            source_binding_id=first.source_binding_id,
            required_evidence_ids=sorted(
                {value for _source, item in compiled for value in item.required_evidence_ids}
            ),
            requirement_types=first.requirement_types,
            max_calls=len(nodes),
            max_elapsed_ms=max(item.max_elapsed_ms for _source, item in compiled),
        )
    )
    contexts = {}
    for node, source in zip(nodes, inputs, strict=True):
        authority = dict(
            grant=source.scope_grant,
            query_spec=source.query_spec,
            data_profiles=(source.data_profile,),
            source_bindings=(source.source_binding,),
            row_policies=source.row_policy_refs,
            field_policies=source.field_policy_refs,
        )
        binding = bind_execution_plan_v2(
            plan,
            binding_id="binding:" + source.execution_input_id,
            request_ref=anchor.request_ref,
            runtime_ref=anchor.runtime_lineage_ref,
            route_plan_id=anchor.root_plan_ref.route_plan_id,
            route_plan_revision=anchor.root_plan_ref.route_plan_revision,
            route_plan_hash=anchor.root_plan_ref.route_plan_hash,
            **authority,
        )
        control = build_execution_control_context_v2(
            plan,
            context_id="control:" + source.execution_input_id,
            binding=binding,
            validated_at=now,
            **authority,
        )
        contexts[node.node_id] = ToolExecutionContextV2(
            control=control,
            effective_query=root_input.analysis_directive.resolved_query,
            source_ids=(source.query_spec.source_id,),
            entity_refs=source.resolved_policies.entity_ids,
            period_start=source.query_spec.period_start,
            period_end=source.query_spec.period_end_exclusive - timedelta(days=1),
        )
    return PreparedExecutionStepV1(
        plan=plan,
        context=contexts[nodes[0].node_id],
        node_inputs={node.node_id: source for node, source in zip(nodes, inputs, strict=True)},
        node_contexts=contexts,
    )


def require_governed_analysis_step_v1(
    prepared: PreparedExecutionStepV1,
    proposal: ExecutionStepProposalV1,
    *,
    anchor: ExecutionLoopAnchorV1,
) -> tuple[str, ...]:
    """Revalidate the sales adapter output against its exact bounded logical calls."""
    if len(prepared.plan.nodes) != len(proposal.queries):
        raise ValueError("compiled sales step changed the current candidate count")
    fingerprints = []
    for node, candidate in zip(prepared.plan.nodes, proposal.queries, strict=True):
        source = GovernedAnalyticsExecutionInputV2.model_validate(
            prepared.node_inputs[node.node_id].model_dump()
        )
        spec = source.query_spec
        if (
            node.tool_name != "descriptive_analytics"
            or source.scope_grant.to_execution_ref() != anchor.scope_grant_ref
            or source.runtime_lineage != anchor.runtime_lineage_ref
            or source.analysis_directive.to_ref().ref_hash != anchor.directive_ref.ref_hash
            or spec.metric_refs != (candidate.metric_ref,)
            or spec.dimension_refs != (candidate.dimension_ref,)
            or spec.period_start != candidate.period_start
            or spec.period_end_exclusive != candidate.period_end_exclusive
        ):
            raise ValueError("compiled query differs from the model's bounded candidate")
        fingerprints.append(governed_analytics_query_fingerprint_v1(source))
    return tuple(fingerprints)


__all__ = [
    "FIXED_SALES_MONTHLY_REPORT_QUERY_IDS",
    "combine_fixed_sales_monthly_report_execution_v2",
    "compile_governed_lf_analytics_execution_v2",
    "compile_governed_query_candidate_v1",
    "governed_analytics_query_fingerprint_v1",
    "prepare_governed_analysis_step_v1",
    "require_governed_analysis_step_v1",
    "dynamic_analytics_query_eligible",
    "dynamic_analytics_execution_budget",
]
