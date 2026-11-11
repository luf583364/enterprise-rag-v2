"""Compile governed sales report profiles into the existing analytics DAG."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import Field, model_validator

from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
    GovernedReportWindowV1,
    GovernedReportWindowV2,
)
from app.application.execution.governed_analytics_execution_v2 import (
    ANALYTICS_OBSERVATION_EVIDENCE_KIND,
    FIXED_SALES_MONTHLY_REPORT_QUERY_IDS,
    compile_governed_lf_analytics_execution_v2,
)
from app.application.data_services.lf_runtime_closure import ResolvedLfRuntimeClosure
from app.domain.agent_run.execution_plan import (
    ExecutionPlan,
    validate_execution_plan_structure,
)
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.planning import MAX_EXECUTION_ELAPSED_MS
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.db.catalog import QueryCatalog
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    AuthorizedScopeGrantRefV2,
    AuthorizedScopeGrantV2,
)
from app.domain.reporting.report_period_policy import (
    ReportPeriodPolicyResult,
    ReportPeriodWindow,
)
from app.domain.reporting.request_plan_v1 import (
    AdHocReportRequestV1,
    ReportRequestPlanV1,
    StandardReportRequestV1,
)
from app.domain.reporting.request_plan_v2 import StandardReportRequestV2

REPORT_GENERATION_CAPABILITY_ID = "report_generation"
REPORT_REQUEST_GOAL_TYPE = "delivery.report_request"
_STANDARD_REPORT_COMPOSITE_BUDGET_POLICY = "bounded-sum-cap-v1"


class StandardReportWindowUnavailableError(ValueError):
    def __init__(self, role: str):
        self.code = (
            "STANDARD_REPORT_PRIMARY_WINDOW_OUTSIDE_SOURCE_COVERAGE"
            if role == "primary"
            else "STANDARD_REPORT_COMPARISON_WINDOW_OUTSIDE_SOURCE_COVERAGE"
        )
        super().__init__(f"standard sales {role} window is outside DataProfile coverage")


@dataclass(frozen=True)
class SalesMetricCompilationSource:
    query_id: str
    closure: ResolvedLfRuntimeClosure
    directive: AnalysisDirectiveV2
    resolved_policies: ResolvedGovernedAnalyticsPoliciesV1


@dataclass(frozen=True)
class StandardSalesReportCompilation:
    inputs: tuple[GovernedAnalyticsExecutionInputV2, ...]
    plan: ExecutionPlan

    @property
    def node_inputs(self) -> dict[str, GovernedAnalyticsExecutionInputV2]:
        return {
            node.node_id: execution_input
            for node, execution_input in zip(self.plan.nodes, self.inputs, strict=True)
        }


# Neutral public names for independent report families.  The legacy Sales
# names remain aliases for compatibility with Phase 1 callers.
ReportMetricCompilationSource = SalesMetricCompilationSource
StandardReportCompilation = StandardSalesReportCompilation


class AdHocReportNoExecutionHandoff(ContractModel):
    disposition: Literal["no_execution"] = "no_execution"
    report_request_plan_ref: VersionedArtifactRefV1
    authorized_analysis_output_ref: VersionedArtifactRefV1
    scope_grant_ref: AuthorizedScopeGrantRefV2
    reason_codes: tuple[str, ...] = Field(default=("AD_HOC_ANALYSIS_ALREADY_COMPLETE",))

    @model_validator(mode="after")
    def _refs_are_exact(self) -> "AdHocReportNoExecutionHandoff":
        if self.report_request_plan_ref.artifact_schema_version != "report-request-plan.v1":
            raise ValueError("ad hoc handoff requires a ReportRequestPlanV1 ref")
        return self


def compile_standard_sales_report_plan(
    *,
    report_request_plan: ReportRequestPlanV1,
    period_policy: ReportPeriodPolicyResult,
    catalog: QueryCatalog,
    metric_sources: tuple[SalesMetricCompilationSource, ...],
    grant: AuthorizedScopeGrant,
    runtime_lineage: RuntimeLineageRefV1,
    row_policy_refs: tuple[VersionedArtifactRefV1, ...],
    field_policy_refs: tuple[VersionedArtifactRefV1, ...],
) -> StandardSalesReportCompilation:
    """Compile only approved metric calls; Delivery remains outside Execution."""

    return compile_standard_report_plan(
        report_request_plan=report_request_plan,
        period_policy=period_policy,
        catalog=catalog,
        metric_sources=metric_sources,
        grant=grant,
        runtime_lineage=runtime_lineage,
        row_policy_refs=row_policy_refs,
        field_policy_refs=field_policy_refs,
        report_family_id="sales_standard_v1",
        expected_query_ids=FIXED_SALES_MONTHLY_REPORT_QUERY_IDS,
    )


def compile_standard_report_plan(
    *,
    report_request_plan: ReportRequestPlanV1,
    period_policy: ReportPeriodPolicyResult,
    catalog: QueryCatalog,
    metric_sources: tuple[SalesMetricCompilationSource, ...],
    grant: AuthorizedScopeGrant,
    runtime_lineage: RuntimeLineageRefV1,
    row_policy_refs: tuple[VersionedArtifactRefV1, ...],
    field_policy_refs: tuple[VersionedArtifactRefV1, ...],
    report_family_id: str,
    expected_query_ids: tuple[str, ...],
) -> StandardSalesReportCompilation:
    """Compile one approved independent family into the shared analytics DAG."""

    request = report_request_plan.request
    if not isinstance(request, StandardReportRequestV1):
        raise ValueError("ad hoc reports cannot compile Execution nodes")
    _require_standard_authority(
        report_request_plan,
        request,
        period_policy,
        grant,
        report_family_id=report_family_id,
    )
    if tuple(item.query_id for item in metric_sources) != expected_query_ids:
        raise ValueError("standard report metric sources are missing, duplicated, or reordered")

    is_v2 = isinstance(request, StandardReportRequestV2)
    if is_v2:
        split = (
            _split_at_midnights if request.main_period.granularity == "day" else _split_at_months
        )
        primary = period_policy.primary_window
        comparison = period_policy.comparison_window
        comparison_role = (
            "year_over_year"
            if request.main_period.comparison == "year_over_year"
            else "previous_period"
        )
        profile_windows = (
            ("primary", (primary,)),
            *(
                ((comparison_role, (comparison,)),)
                if request.main_period.comparison != "none" and comparison is not None
                else ()
            ),
            ("trend", split(primary.start_at, primary.end_at_exclusive)),
        )
    else:
        profile_windows = _profile_windows(period_policy)
    available_windows = tuple(
        (role, points)
        for role, points in profile_windows
        if role == "primary"
        or (not is_v2 and role == "previous_period")
        or _windows_are_available(
            points,
            metric_sources[0].closure,
            time_role_id=metric_sources[0].directive.time_role_ref.time_role_id,
        )
    )
    for role, points in available_windows:
        if (
            role == "primary" or (not is_v2 and role == "previous_period")
        ) and not _windows_are_available(
            points,
            metric_sources[0].closure,
            time_role_id=metric_sources[0].directive.time_role_ref.time_role_id,
        ):
            raise StandardReportWindowUnavailableError(role)

    compiled: list[tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan]] = []
    report_ref = report_request_plan.to_ref()
    for role, points in available_windows:
        point_count = len(points)
        for point_index, point in enumerate(points):
            for source in metric_sources:
                # Profile 2 queries totals once and only the principal sales-amount trend.
                if is_v2 and role == "trend" and source.query_id != "sales_amount_total_by_month":
                    continue
                window_type = GovernedReportWindowV2 if is_v2 else GovernedReportWindowV1
                window = window_type(
                    report_request_plan_ref=report_ref,
                    window_role=role,
                    period_type=request.main_period.granularity
                    if is_v2
                    else request.main_period.period_type,
                    point_index=point_index,
                    point_count=point_count,
                    start_at=point.start_at,
                    end_at_exclusive=point.end_at_exclusive,
                    timezone=request.timezone,
                    **({"comparison": request.main_period.comparison} if is_v2 else {}),
                )
                compiled.append(
                    compile_governed_lf_analytics_execution_v2(
                        execution_input_id=(
                            f"input:standard-report:{report_family_id}:"
                            f"{request.main_period.period_type}:"
                            f"{role}:{point_index}:{source.query_id}:"
                            f"{report_request_plan.plan_hash[:16]}"
                        ),
                        catalog=catalog,
                        query_id=source.query_id,
                        closure=source.closure,
                        grant=grant,
                        query_envelope_ref=report_request_plan.query_envelope_ref,
                        route_plan_ref=report_request_plan.route_plan_ref,
                        directive=source.directive,
                        runtime_lineage=runtime_lineage,
                        row_policy_refs=row_policy_refs,
                        field_policy_refs=field_policy_refs,
                        resolved_policies=source.resolved_policies,
                        period_start=point.start_at,
                        period_end_exclusive=point.end_at_exclusive,
                        timezone=request.timezone,
                        report_window=window,
                    )
                )
    return _combine_standard_sales_nodes(report_request_plan, tuple(compiled))


def compile_ad_hoc_report_no_execution(
    *,
    report_request_plan: ReportRequestPlanV1,
    grant: AuthorizedScopeGrantV2,
) -> AdHocReportNoExecutionHandoff:
    request = report_request_plan.request
    if not isinstance(request, AdHocReportRequestV1):
        raise ValueError("standard reports require the data-node compiler")
    if (
        report_request_plan.request_id != grant.request_id
        or report_request_plan.trace_id != grant.trace_id
        or _artifact_identity(request.authorized_analysis_output_ref)
        != _artifact_identity(grant.authorized_analysis_output_ref)
        or grant.authorized_analysis_output_ref != grant.resolved_analysis_output_ref
        or REPORT_REQUEST_GOAL_TYPE not in grant.authorized_goal_types
    ):
        raise ValueError("ad hoc report AnalysisOutput authorization mismatch")
    return AdHocReportNoExecutionHandoff(
        report_request_plan_ref=report_request_plan.to_ref(),
        authorized_analysis_output_ref=request.authorized_analysis_output_ref,
        scope_grant_ref=grant.to_ref(),
    )


def _artifact_identity(value: VersionedArtifactRefV1) -> tuple[str, str, int, str]:
    return (
        value.artifact_id,
        value.artifact_schema_version,
        value.revision,
        value.artifact_hash,
    )


def _require_standard_authority(
    plan: ReportRequestPlanV1,
    request: StandardReportRequestV1,
    policy: ReportPeriodPolicyResult,
    grant: AuthorizedScopeGrant,
    *,
    report_family_id: str,
) -> None:
    is_v2 = isinstance(request, StandardReportRequestV2)
    revision = 2 if is_v2 else 1
    expected_profile_hash = canonical_sha256(
        {
            "family": request.report_family_id,
            "granularity": request.main_period.period_type,
            "revision": revision,
        }
    )
    primary_end = (policy.primary_window.end_at_exclusive - timedelta(microseconds=1)).date()
    if (
        request.report_family_id != report_family_id
        or request.report_profile_ref.artifact_id
        != f"report-profile:{report_family_id}:{request.main_period.period_type}"
        or request.report_profile_ref.revision != revision
        or request.report_profile_ref.artifact_hash != expected_profile_hash
        or (request.main_period.granularity if is_v2 else request.main_period.period_type)
        != policy.granularity
        or ("exact" if is_v2 else request.period_mode) != policy.period_mode
        or request.timezone != policy.timezone
        or request.main_period.period_start != policy.primary_window.start_at.date()
        or request.main_period.period_end != primary_end
    ):
        raise ValueError("standard sales request does not match its governed profile or period")
    if (
        plan.request_id != grant.request_id
        or plan.trace_id != grant.trace_id
        or REPORT_REQUEST_GOAL_TYPE not in grant.authorized_goal_types
        or REPORT_GENERATION_CAPABILITY_ID not in grant.authorized_capability_ids
        or "descriptive_analytics" not in grant.authorized_capability_ids
        or grant.scope_outcome not in {"full", "partial"}
    ):
        raise ValueError("standard sales report exceeds its authorized request or capability scope")


def _profile_windows(
    policy: ReportPeriodPolicyResult,
) -> tuple[tuple[str, tuple[ReportPeriodWindow, ...]], ...]:
    primary = policy.primary_window
    comparison = policy.comparison_window
    if policy.granularity == "day":
        trend_start = primary.start_at - timedelta(days=6)
        return (
            ("primary", (primary,)),
            ("previous_period", (comparison,)),
            ("trend", _split_at_midnights(trend_start, primary.end_at_exclusive)),
        )
    if policy.granularity == "week":
        return (
            ("primary", _split_at_midnights(primary.start_at, primary.end_at_exclusive)),
            (
                "previous_period",
                _split_at_midnights(comparison.start_at, comparison.end_at_exclusive),
            ),
            ("trend", _split_at_midnights(primary.start_at, primary.end_at_exclusive)),
        )
    trend_start = _shift_months(primary.start_at, -11)
    yoy = ReportPeriodWindow(
        start_at=_shift_months(primary.start_at, -12),
        end_at_exclusive=_shift_months(primary.end_at_exclusive, -12),
    )
    return (
        ("primary", _split_at_months(primary.start_at, primary.end_at_exclusive)),
        (
            "previous_period",
            _split_at_months(comparison.start_at, comparison.end_at_exclusive),
        ),
        ("trend", _split_at_months(trend_start, primary.end_at_exclusive)),
        ("year_over_year", _split_at_months(yoy.start_at, yoy.end_at_exclusive)),
    )


def _split_at_midnights(start: datetime, end: datetime) -> tuple[ReportPeriodWindow, ...]:
    values: list[ReportPeriodWindow] = []
    cursor = start
    while cursor < end:
        next_midnight = (cursor + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        point_end = min(next_midnight, end)
        values.append(ReportPeriodWindow(start_at=cursor, end_at_exclusive=point_end))
        cursor = point_end
    return tuple(values)


def _split_at_months(start: datetime, end: datetime) -> tuple[ReportPeriodWindow, ...]:
    values: list[ReportPeriodWindow] = []
    cursor = start
    while cursor < end:
        next_month = _shift_months(cursor.replace(day=1), 1)
        point_end = min(next_month, end)
        values.append(ReportPeriodWindow(start_at=cursor, end_at_exclusive=point_end))
        cursor = point_end
    return tuple(values)


def _shift_months(value: datetime, offset: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 + offset
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    day = min(value.day, _month_days(year, month))
    return value.replace(year=year, month=month, day=day)


def _month_days(year: int, month: int) -> int:
    following = datetime(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return (following - timedelta(days=1)).day


def _windows_are_available(
    windows: tuple[ReportPeriodWindow, ...],
    closure: ResolvedLfRuntimeClosure,
    *,
    time_role_id: str,
) -> bool:
    time_role = next(
        (item for item in closure.data_profile.date_ranges if item.time_role_id == time_role_id),
        None,
    )
    if time_role is None:
        return False
    starts = tuple(window.start_at.astimezone(UTC) for window in windows)
    ends = tuple(window.end_at_exclusive.astimezone(UTC) for window in windows)
    return (
        bool(windows)
        and min(starts) >= time_role.range_start.astimezone(UTC)
        and max(ends) <= time_role.range_end.astimezone(UTC)
    )


def _combine_standard_sales_nodes(
    report_request_plan: ReportRequestPlanV1,
    compiled: tuple[tuple[GovernedAnalyticsExecutionInputV2, ExecutionPlan], ...],
) -> StandardSalesReportCompilation:
    if not compiled:
        raise ValueError("standard sales report has no planned data nodes")
    inputs = tuple(item[0] for item in compiled)
    source_plans = tuple(item[1] for item in compiled)
    first = inputs[0]
    if len(inputs) > 64:
        raise ValueError("standard sales report exceeds the existing ExecutionPlan node budget")
    for execution_input, source_plan in compiled:
        if source_plan.shape != "single" or len(source_plan.nodes) != 1:
            raise ValueError("standard report accepts only existing single analytics nodes")
        if (
            execution_input.query_envelope_ref != report_request_plan.query_envelope_ref
            or execution_input.route_plan_ref != report_request_plan.route_plan_ref
            or execution_input.scope_grant != first.scope_grant
            or execution_input.runtime_lineage != first.runtime_lineage
            or execution_input.data_profile != first.data_profile
            or execution_input.source_binding != first.source_binding
            or execution_input.report_window is None
        ):
            raise ValueError("standard sales nodes do not share one request and runtime closure")

    nodes = []
    requirement_types: dict[str, str] = {}
    for execution_input, source_plan in compiled:
        window = execution_input.report_window
        assert window is not None
        metric_id = execution_input.query_spec.metric_ids[0]
        requirement = f"report:{window.window_role}:{window.point_index}:metric:{metric_id}"
        metadata = {
            "execution_input_id": execution_input.execution_input_id,
            "execution_input_hash": execution_input.content_hash,
            "report_request_plan_id": window.report_request_plan_ref.artifact_id,
            "report_request_plan_hash": window.report_request_plan_ref.artifact_hash,
            "report_window_role": window.window_role,
            "report_period_type": window.period_type,
            "report_point_index": str(window.point_index),
            "report_point_count": str(window.point_count),
            "period_start_at": window.start_at.isoformat(),
            "period_end_at_exclusive": window.end_at_exclusive.isoformat(),
        }
        nodes.append(
            source_plan.nodes[0].model_copy(
                update={"inputs": metadata, "requirement_ids": [requirement]}
            )
        )
        requirement_types[requirement] = ANALYTICS_OBSERVATION_EVIDENCE_KIND
    if len({node.node_id for node in nodes}) != len(nodes):
        raise ValueError("standard sales report produced duplicate execution nodes")

    max_elapsed_ms = min(
        sum(plan.max_elapsed_ms for plan in source_plans),
        MAX_EXECUTION_ELAPSED_MS,
    )

    identity = canonical_sha256(
        {
            "report_request_plan_ref": report_request_plan.to_ref().model_dump(mode="json"),
            "input_refs": tuple(item.to_ref().model_dump(mode="json") for item in inputs),
            "node_ids": tuple(node.node_id for node in nodes),
            "budget": {
                "policy": _STANDARD_REPORT_COMPOSITE_BUDGET_POLICY,
                "max_calls": len(nodes),
                "max_elapsed_ms": max_elapsed_ms,
            },
        }
    )
    plan = validate_execution_plan_structure(
        ExecutionPlan(
            execution_id=(
                f"execution:standard-report:"
                f"{report_request_plan.request.report_family_id}:{identity[:24]}"
            ),
            revision=1,
            shape="composite",
            nodes=nodes,
            dependencies={node.node_id: [] for node in nodes},
            approved_capabilities=sorted(
                {capability for plan in source_plans for capability in plan.approved_capabilities}
            ),
            source_binding_id=first.source_binding.binding_id,
            required_evidence_ids=list(requirement_types),
            requirement_types=requirement_types,
            max_calls=len(nodes),
            max_elapsed_ms=max_elapsed_ms,
        )
    )
    return StandardSalesReportCompilation(inputs=inputs, plan=plan)


__all__ = [
    "AdHocReportNoExecutionHandoff",
    "SalesMetricCompilationSource",
    "ReportMetricCompilationSource",
    "StandardSalesReportCompilation",
    "StandardReportCompilation",
    "compile_ad_hoc_report_no_execution",
    "compile_standard_report_plan",
    "compile_standard_sales_report_plan",
]
