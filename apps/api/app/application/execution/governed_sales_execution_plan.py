"""Pure RoutePlan-side compiler for the governed monthly-sales Execution node."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.application.query_routing.analysis_directive_service import (
    validate_analysis_directive_v2_sidecar,
)
from app.application.execution.governed_monthly_sales_execution import (
    GovernedMonthlySalesExecutionInputV1,
)
from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    validate_execution_plan_structure,
)
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_DIMENSION_IDS,
    P0_SALES_METRIC_IDS,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
)
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    P0_SALES_MONTHLY_QUERY_VERSION,
    QueryCatalog,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlan

ANALYTICS_OBSERVATION_EVIDENCE_KIND = "analytics_observation"


def compile_governed_sales_execution_plan(
    *,
    route_plan: RoutePlan,
    directive_decision: AnalysisDirectiveDecisionV2,
    directive: AnalysisDirectiveV2,
    execution_input: GovernedMonthlySalesExecutionInputV1,
    query_spec: GovernedAnalyticsQuerySpecV1,
    catalog: QueryCatalog,
    anchor_date: date,
) -> ExecutionPlan:
    """Compile one fixed node; never parse query text or create free tool inputs."""

    resolved_route = RoutePlan.model_validate(route_plan.model_dump())
    resolved_directive = AnalysisDirectiveV2.model_validate(directive.model_dump())
    resolved_input = GovernedMonthlySalesExecutionInputV1.model_validate(
        execution_input.model_dump()
    )
    resolved_spec = GovernedAnalyticsQuerySpecV1.model_validate(query_spec.model_dump())
    validate_analysis_directive_v2_sidecar(
        resolved_route,
        directive_decision,
        resolved_directive,
    )
    _validate_fixed_semantics(resolved_route, resolved_directive)
    if resolved_input.analysis_directive != resolved_directive:
        raise ValueError("Execution input Directive does not match the Routing sidecar")
    if resolved_input.query_spec != resolved_spec:
        raise ValueError("Execution input QuerySpec does not match the resolved QuerySpec")
    resolved_spec.require_analysis_directive(resolved_directive)

    item = catalog.resolve_analytics(P0_SALES_MONTHLY_QUERY_ID)
    if (
        item.query_version != P0_SALES_MONTHLY_QUERY_VERSION
        or item.capability_id != resolved_spec.capability_id
        or item.metric_ids != P0_SALES_METRIC_IDS
        or item.dimension_ids != P0_SALES_DIMENSION_IDS
        or item.time_role_id != resolved_directive.time_role_ref.time_role_id
        or item.status_policy_refs
        != tuple(
            f"{value.status_policy_id}.{value.definition_version}"
            for value in resolved_directive.filter_policy_refs
        )
        or item.data_profile_ref != resolved_input.data_profile.to_ref()
        or item.source_binding_ref != resolved_input.source_binding.to_ref()
        or item.scope_grant_ref != resolved_input.scope_grant.to_execution_ref()
        or item.budget != resolved_spec.budget
    ):
        raise ValueError("Execution catalog, QuerySpec, and governed input do not close")
    if (
        item.authorized_source_id not in resolved_input.scope_grant.authorized_source_ids
        or item.capability_id not in resolved_input.scope_grant.authorized_capability_ids
    ):
        raise ValueError("Execution catalog exceeds the authorized source or capability scope")
    _validate_route_request_and_time(
        route_plan=resolved_route,
        execution_input=resolved_input,
        anchor_date=anchor_date,
    )

    requirements = tuple(f"metric:{value}" for value in P0_SALES_METRIC_IDS)
    identity = canonical_sha256(
        {
            "route_plan_hash": canonical_sha256(resolved_route),
            "directive_ref": resolved_directive.to_ref().model_dump(mode="json"),
            "query_spec_ref": resolved_spec.to_ref().model_dump(mode="json"),
            "execution_input_id": resolved_input.execution_input_id,
            "catalog_query_id": item.id,
            "catalog_budget": item.budget.model_dump(mode="json"),
        }
    )
    node_id = f"node:governed-monthly-sales:{identity[:24]}"
    plan = ExecutionPlan(
        execution_id=f"execution:governed-monthly-sales:{identity[:24]}",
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
                entity_refs=tuple(sorted(resolved_input.scope_grant.authorized_entity_ids)),
            )
        ],
        dependencies={node_id: []},
        approved_capabilities=[item.capability_id],
        source_binding_id=resolved_input.source_binding.binding_id,
        required_evidence_ids=list(requirements),
        requirement_types={value: ANALYTICS_OBSERVATION_EVIDENCE_KIND for value in requirements},
        max_calls=1,
        max_elapsed_ms=item.budget.timeout_ms,
    )
    return validate_execution_plan_structure(plan)


def route_time_scope_to_execution_bounds(
    time_scope: str,
    *,
    anchor_date: date,
) -> tuple[date, date]:
    """Convert one inclusive RoutePlan range to monthly half-open bounds."""

    if isinstance(anchor_date, datetime):
        raise ValueError("execution time anchor must be a calendar date")
    parts = time_scope.split("/")
    if len(parts) != 2:
        raise ValueError("RoutePlan time scope must be one inclusive ISO date range")
    try:
        period_start, inclusive_end = (date.fromisoformat(value) for value in parts)
    except ValueError as exc:
        raise ValueError("RoutePlan time scope must use valid ISO calendar dates") from exc
    if (
        period_start.isoformat() != parts[0]
        or inclusive_end.isoformat() != parts[1]
        or period_start.day != 1
        or inclusive_end < period_start
    ):
        raise ValueError("RoutePlan time scope must start on a month boundary and be ordered")
    end_exclusive = (
        date(inclusive_end.year + 1, 1, 1)
        if inclusive_end.month == 12
        else date(inclusive_end.year, inclusive_end.month + 1, 1)
    )
    if inclusive_end > anchor_date:
        raise ValueError("execution month range exceeds the exact DataProfile data_as_of")
    return period_start, end_exclusive


def _validate_fixed_semantics(plan: RoutePlan, directive: AnalysisDirectiveV2) -> None:
    if (
        plan.disposition != "proceed"
        or len(plan.goals) != 1
        or plan.goals[0].goal_type != "business.descriptive_analysis"
        or directive.analysis_kind != "descriptive_analysis"
        or tuple(value.metric_id for value in directive.metric_refs) != P0_SALES_METRIC_IDS
        or tuple(value.dimension_id for value in directive.dimension_refs) != P0_SALES_DIMENSION_IDS
        or directive.time_role_ref.time_role_id != "sales_order_period"
        or tuple(value.status_policy_id for value in directive.filter_policy_refs)
        != ("sales_order_metric_validity", "locked_sales_order_only")
    ):
        raise ValueError("unsupported typed Routing directive for monthly sales Execution")


def _validate_route_request_and_time(
    *,
    route_plan: RoutePlan,
    execution_input: GovernedMonthlySalesExecutionInputV1,
    anchor_date: date,
) -> None:
    grant = execution_input.scope_grant
    if (
        route_plan.request_ref.request_id != grant.request_id
        or route_plan.request_ref.trace_id != grant.trace_id
        or route_plan.scope.authorized_scope_grant_ref != grant.to_ref()
    ):
        raise ValueError("RoutePlan request or ScopeGrant does not match Execution input")
    profile_business_date = _business_date(
        execution_input.data_profile.data_as_of,
        execution_input.timezone,
    )
    if isinstance(anchor_date, datetime) or anchor_date != profile_business_date:
        raise ValueError("execution anchor must equal exact DataProfile data_as_of date")
    if route_plan.scope.scope_intent.time_scope is None:
        raise ValueError("monthly sales Execution requires a typed RoutePlan time scope")
    expected_bounds = route_time_scope_to_execution_bounds(
        route_plan.scope.scope_intent.time_scope,
        anchor_date=anchor_date,
    )
    parameter_values = {
        item.parameter_name: item.value for item in execution_input.parameter_bindings.parameters
    }
    if parameter_values != {
        "period_start": expected_bounds[0],
        "period_end_exclusive": expected_bounds[1],
    }:
        raise ValueError("Execution parameters do not match the RoutePlan time conversion")


def _business_date(value: datetime, timezone: str) -> date:
    return value.astimezone(ZoneInfo(timezone)).date()


__all__ = [
    "ANALYTICS_OBSERVATION_EVIDENCE_KIND",
    "compile_governed_sales_execution_plan",
    "route_time_scope_to_execution_bounds",
]
