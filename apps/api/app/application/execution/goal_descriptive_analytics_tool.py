"""Request-bound multi-goal adapter for governed LF descriptive & comparison analytics."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Context, Decimal
import logging

import anyio

from app.application.data_services.lf_analytics_request import (
    LfAnalyticsRequestSelection,
    select_lf_analytics_request,
)
from app.application.data_services.lf_runtime_closure import (
    LfAnalyticsPeriodOutsideCoverageError,
    ExactLfRuntimeClosureProvider,
    LfRuntimeClosureError,
    ResolvedLfRuntimeClosure,
    lf_runtime_versions_for_source,
)
from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.governed_analytics_execution_v2 import (
    compile_governed_lf_analytics_execution_v2,
)
from app.application.execution.governed_analytics_tool_v2 import (
    GovernedAnalyticsToolError,
    GovernedAnalyticsToolV2,
)
from app.application.execution.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalNodeInvocation,
    GoalToolBinding,
    GoalToolExecutionContext,
)
from app.application.query_routing.analysis_directive_service import (
    AnalysisDirectiveService,
    select_bound_metric_request,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    RequestRef,
)
from app.domain.agent_run.execution_result_v2 import AnalyticsDataViewPayloadV1
from app.domain.agent_run.goal_execution_result import GoalToolResponseV1
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.time_model import TimeRange, resolve_time_expression
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.db.catalog import build_lf_request_analytics_catalog
from app.domain.analytics.data_profile import LfPeriodCoverageV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.lf_metric_intent import LfAnalyticsRequestRejected
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import GoalSpecV2, RoutePlanV6
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

logger = logging.getLogger(__name__)


class _BoundAnalyticsCall:
    __slots__ = (
        "goal_id",
        "query",
        "selection",
        "closure",
        "primary_start",
        "primary_end_exclusive",
        "comparison_start",
        "comparison_end_exclusive",
        "primary_compiled",
        "comparison_compiled",
        "runtime_lineage",
        "source_versions",
        "denied_code",
        "failed_code",
        "period_coverage",
    )

    def __init__(
        self,
        *,
        goal_id: str,
        query: str,
        selection: LfAnalyticsRequestSelection | None = None,
        closure: ResolvedLfRuntimeClosure | None = None,
        primary_start: date | None = None,
        primary_end_exclusive: date | None = None,
        comparison_start: date | None = None,
        comparison_end_exclusive: date | None = None,
        primary_compiled: tuple | None = None,
        comparison_compiled: tuple | None = None,
        runtime_lineage: RuntimeLineageRefV1 | None = None,
        source_versions: dict[str, str] | None = None,
        denied_code: str | None = None,
        failed_code: str | None = None,
        period_coverage: LfPeriodCoverageV1 | None = None,
    ) -> None:
        self.goal_id = goal_id
        self.query = query
        self.selection = selection
        self.closure = closure
        self.primary_start = primary_start
        self.primary_end_exclusive = primary_end_exclusive
        self.comparison_start = comparison_start
        self.comparison_end_exclusive = comparison_end_exclusive
        self.primary_compiled = primary_compiled
        self.comparison_compiled = comparison_compiled
        self.runtime_lineage = runtime_lineage
        self.source_versions = source_versions or {}
        self.denied_code = denied_code
        self.failed_code = failed_code
        self.period_coverage = period_coverage


def _to_whole_month_bounds(time_range: TimeRange) -> tuple[date, date]:
    start = date(time_range.start.year, time_range.start.month, 1)
    if time_range.end.month == 12:
        end_exclusive = date(time_range.end.year + 1, 1, 1)
    else:
        end_exclusive = date(time_range.end.year, time_range.end.month + 1, 1)
    return start, end_exclusive


def _resolve_goal_periods(
    goal: GoalSpecV2,
    *,
    reference_date: date,
    compact_date_range_enabled: bool,
    relative_time_enabled: bool,
) -> tuple[tuple[date, date], tuple[date, date] | None]:
    resolution = resolve_time_expression(
        goal.standalone_query,
        reference_date=reference_date,
        compact_same_year_ranges=compact_date_range_enabled,
        relative_periods=relative_time_enabled,
    )
    primary = resolution.time_range
    if primary is None:
        raise LfAnalyticsRequestRejected("LF_ANALYTICS_TIME_SCOPE_MISSING")
    primary_bounds = _to_whole_month_bounds(primary)
    comparison_bounds = (
        _to_whole_month_bounds(resolution.comparison_time_range)
        if resolution.comparison_time_range is not None
        else None
    )
    return primary_bounds, comparison_bounds


def _sum_observations(
    payload: AnalyticsDataViewPayloadV1,
) -> tuple[Decimal | None, str | None, dict[str, Decimal]]:
    # A period can contain 120 monthly amounts with up to 38 integral and 4 fractional digits.
    arithmetic = Context(prec=50)
    total = Decimal("0")
    has_value = False
    unit: str | None = None
    by_month: dict[str, Decimal] = {}
    for obs in payload.observations:
        if unit is None:
            unit = obs.unit_code
        if obs.value_decimal is not None:
            val = obs.value_decimal
            total = arithmetic.add(total, val)
            has_value = True
            for coordinate in obs.dimension_coordinates:
                if coordinate.dimension_id in {"sales_month", "shipment_leave_out_month"}:
                    month = str(coordinate.coordinate_value)
                    by_month[month] = arithmetic.add(by_month.get(month, Decimal("0")), val)
    return (total if has_value else None), unit, by_month


def _to_scalar(value: Decimal | None) -> float | int | str | None:
    if value is None:
        return None
    if value == value.to_integral_value():
        integer = int(value)
        return integer if abs(integer) <= 2**53 - 1 else str(integer)
    number = float(value)
    return number if Decimal(str(number)) == value else format(value, "f")


def _lf_node_execution_grant(
    context: GoalToolExecutionContext, node: ExecutionNode, source_id: str, now: datetime
) -> AuthorizedScopeGrant:
    try:
        context.assert_node_authorized(node, at=now)
    except ExecutionScopeViolation as exc:
        code = (
            "LF_RUNTIME_SCOPE_EXPIRED"
            if exc.code == "SCOPE_GRANT_EXPIRED"
            else "LF_RUNTIME_SCOPE_CONTRACT_INVALID"
        )
        raise LfRuntimeClosureError(code) from exc
    scope = context.scope_for(node.node_id)
    instance = scope.goal_grant
    if instance.authorized_source_ids != (source_id,):
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_SOURCE_MISMATCH")
    if instance.authorized_entity_ids:
        # The fixed monthly aggregate has no entity filter parameter.
        raise LfRuntimeClosureError("LF_RUNTIME_SCOPE_ENTITY_UNSUPPORTED")
    parent = context.grant
    profile_version, binding_version = lf_runtime_versions_for_source(source_id)
    common_fields = set(AuthorizedScopeGrant.model_fields) - {"schema_version", "grant_version"}
    return AuthorizedScopeGrant.model_validate(
        parent.model_dump(include=common_fields)
        | instance.model_dump(exclude={"goal_id", "goal_type", "outcome"})
        | {
            "grant_id": f"grant:lf-node:{scope.content_hash[:24]}",
            "requested_goal_types": (instance.goal_type,),
            "authorized_goal_types": (instance.goal_type,),
            "knowledge_query_capability_granted": False,
            "parent_grant_hash": parent.grant_hash,
            "data_profile_version": profile_version,
            "source_binding_version": binding_version,
            "expires_at": scope.expires_at,
        }
    )


class GoalDescriptiveAnalyticsTool:
    """Multi-goal adapter delegating to GovernedAnalyticsToolV2 and ExactLfRuntimeClosureProvider."""

    supports_goal_dependencies = False
    tool_name = "descriptive_analytics"
    capability_id = "descriptive_analytics"
    output_type = "aggregate_metrics.v1"

    def __init__(
        self,
        tool: GovernedAnalyticsToolV2,
        *,
        closure_provider: ExactLfRuntimeClosureProvider,
        query_access_guard: Callable[[QueryEnvelope, tuple[str, ...]], None] | None = None,
        compact_date_range_enabled: bool = True,
        relative_time_enabled: bool = True,
        compose_chat: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._tool = tool
        self._closures = closure_provider
        self._query_access_guard = query_access_guard
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled
        self._compose_chat = compose_chat
        self._clock = clock or (lambda: datetime.now(UTC))
        self._bindings: dict[str, _BoundAnalyticsCall] = {}

    def attach_query_access_guard(
        self,
        guard: Callable[[QueryEnvelope, tuple[str, ...]], None],
    ) -> None:
        self._query_access_guard = guard

    async def bind_request(
        self, context: GoalToolExecutionContext, handoff: MultiGoalRouteHandoffV1
    ) -> GoalToolBinding:
        bound = GoalDescriptiveAnalyticsTool(
            self._tool,
            closure_provider=self._closures,
            query_access_guard=self._query_access_guard,
            compact_date_range_enabled=self._compact_date_range_enabled,
            relative_time_enabled=self._relative_time_enabled,
            compose_chat=self._compose_chat,
            clock=self._clock,
        )
        route = handoff.route
        typed = type(route) is RoutePlanV6
        if typed:
            RoutePlanV6.model_validate(route.model_dump(mode="json"))
            if (
                context.route != route
                or handoff.grant != context.grant
                or context.compilation.resolution.route_plan_hash != canonical_sha256(route)
            ):
                raise LfAnalyticsRequestRejected("LF_ANALYTICS_BINDING_MISMATCH")
        elif getattr(route, "schema_version", "route-plan.v3") not in {
            "route-plan.v3",
            "route-plan.v4",
            "route-plan.v5",
        }:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_VERSION_MISMATCH")
        goals = {goal.goal_id: goal for goal in route.goals}
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        ref_date = now.date()

        def _compile_period(
            *,
            goal: GoalSpecV2,
            selection: LfAnalyticsRequestSelection,
            grant: AuthorizedScopeGrant,
            closure: ResolvedLfRuntimeClosure,
            start: date,
            end_exclusive: date,
            suffix: str,
        ):
            from app.application.execution.governed_analytics_execution_input_v2 import (
                ResolvedGovernedAnalyticsPoliciesV1,
            )

            runtime_lineage = RuntimeLineageRefV1.build(
                release_id=handoff.envelope.runtime_snapshot.release_id,
                runtime_data_profile_refs=(closure.data_profile.to_ref(),),
                capability_registry_version=grant.capability_registry_version,
                source_binding_versions=(closure.source_binding.binding_version,),
                policy_snapshot_version=(
                    "policy-snapshot.sha256:"
                    + canonical_sha256(
                        {
                            "row_policy_refs": tuple(sorted(grant.row_policy_refs)),
                            "field_policy_refs": tuple(sorted(grant.field_policy_refs)),
                        }
                    )
                ),
            )
            catalog = build_lf_request_analytics_catalog(
                query_id=selection.query_id,
                profile=closure.data_profile,
                data_quality_gate=closure.data_quality_gate,
                grant=grant,
            )
            directive = AnalysisDirectiveService().build_for_goal_v2(
                handoff.route,
                goal=goal,
                selection=selection,
                time_scope=f"{start.isoformat()}/{(end_exclusive - timedelta(days=1)).isoformat()}",
                compose_chat=self._compose_chat,
            )
            policies = ResolvedGovernedAnalyticsPoliciesV1(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                source_ids=(selection.source_id,),
                entity_ids=tuple(sorted(grant.authorized_entity_ids)),
                metric_ids=(selection.metric_id,),
                dimension_ids=(selection.dimension_id,),
                row_policy_refs=closure.row_policy_refs,
                field_policy_refs=closure.field_policy_refs,
            )
            query_ref = VersionedArtifactRefV1(
                artifact_id=handoff.envelope.request_context.request_id,
                revision=1,
                artifact_hash=canonical_sha256(handoff.envelope),
                artifact_schema_version=handoff.envelope.schema_version,
            )
            route_ref = VersionedArtifactRefV1(
                artifact_id=handoff.route.route_plan_id,
                revision=handoff.route.revision,
                artifact_hash=canonical_sha256(handoff.route),
                artifact_schema_version=handoff.route.schema_version,
            )
            execution_input, plan = compile_governed_lf_analytics_execution_v2(
                execution_input_id=f"execution-input:goal:{goal.goal_id}:{suffix}",
                catalog=catalog,
                query_id=selection.query_id,
                closure=closure,
                grant=grant,
                query_envelope_ref=query_ref,
                route_plan_ref=route_ref,
                directive=directive,
                runtime_lineage=runtime_lineage,
                row_policy_refs=closure.row_policy_refs,
                field_policy_refs=closure.field_policy_refs,
                resolved_policies=policies,
                period_start=start,
                period_end_exclusive=end_exclusive,
                timezone=handoff.envelope.query_input.timezone,
            )
            request_ref = RequestRef(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                agent_run_id=handoff.packet.envelope.agent_run_id,
                actor_id=grant.actor_id,
                workspace=grant.workspace,
                query_envelope_hash=query_ref.artifact_hash,
                context_packet_id=handoff.packet.context_packet_id,
                context_packet_revision=handoff.route.request_ref.context_packet_revision,
            )
            binding = bind_execution_plan_v2(
                plan,
                binding_id=f"execution-binding:goal:{goal.goal_id}:{suffix}",
                grant=grant,
                request_ref=request_ref,
                runtime_ref=runtime_lineage,
                query_spec=execution_input.query_spec,
                data_profiles=(closure.data_profile,),
                source_bindings=(closure.source_binding,),
                row_policies=closure.row_policy_refs,
                field_policies=closure.field_policy_refs,
                route_plan_id=handoff.route.route_plan_id,
                route_plan_revision=handoff.route.revision,
                route_plan_hash=route_ref.artifact_hash,
            )
            control = build_execution_control_context_v2(
                plan,
                context_id=f"execution-control:goal:{goal.goal_id}:{suffix}",
                binding=binding,
                grant=grant,
                query_spec=execution_input.query_spec,
                data_profiles=(closure.data_profile,),
                source_bindings=(closure.source_binding,),
                row_policies=closure.row_policy_refs,
                field_policies=closure.field_policy_refs,
                validated_at=now,
            )
            tool_context = ToolExecutionContextV2(
                control=control,
                effective_query=goal.standalone_query,
                source_ids=(selection.source_id,),
                entity_refs=policies.entity_ids,
                period_start=start,
                period_end=end_exclusive - timedelta(days=1),
            )
            return plan.nodes[0], tool_context, execution_input, runtime_lineage

        def bind():
            versions: dict[str, dict[str, str]] = {}
            for node in context.compilation.plan.nodes:
                if node.tool_name != self.tool_name:
                    continue
                scope = context.scope_for(node.node_id)
                goal = goals[scope.goal_id]
                try:
                    binding = getattr(goal, "analysis_binding", None)
                    if typed != (binding is not None):
                        raise LfAnalyticsRequestRejected("LF_ANALYTICS_BINDING_MISMATCH")
                    selection = (
                        select_bound_metric_request(goal)
                        if binding
                        else select_lf_analytics_request(goal.standalone_query)
                    )
                except LfAnalyticsRequestRejected as exc:
                    bound._bindings[node.node_id] = _BoundAnalyticsCall(
                        goal_id=goal.goal_id, query=goal.standalone_query, failed_code=exc.code
                    )
                    continue
                if selection is None:
                    bound._bindings[node.node_id] = _BoundAnalyticsCall(
                        goal_id=goal.goal_id,
                        query=goal.standalone_query,
                        failed_code="LF_ANALYTICS_METRIC_NOT_APPROVED",
                    )
                    continue
                if self._query_access_guard is not None:
                    try:
                        self._query_access_guard(handoff.envelope, (selection.metric_id,))
                    except PermissionError:
                        bound._bindings[node.node_id] = _BoundAnalyticsCall(
                            goal_id=goal.goal_id,
                            query=goal.standalone_query,
                            selection=selection,
                            denied_code="DATA_QUERY_RULE_FORBIDDEN",
                        )
                        continue
                if selection.source_id not in scope.goal_grant.authorized_source_ids:
                    bound._bindings[node.node_id] = _BoundAnalyticsCall(
                        goal_id=goal.goal_id,
                        query=goal.standalone_query,
                        selection=selection,
                        denied_code="SCOPE_SOURCE_NOT_AUTHORIZED",
                    )
                    continue
                try:
                    grant = _lf_node_execution_grant(context, node, selection.source_id, now)
                    if binding:
                        primary_bounds = binding.primary_period.bounds
                        comparison_bounds = (
                            binding.comparison_period.bounds if binding.comparison_period else None
                        )
                    else:
                        primary_bounds, comparison_bounds = _resolve_goal_periods(
                            goal,
                            reference_date=ref_date,
                            compact_date_range_enabled=self._compact_date_range_enabled,
                            relative_time_enabled=self._relative_time_enabled,
                        )
                    closure = self._closures.resolve(
                        query_id=selection.query_id,
                        scope_grant=grant,
                        request_id=context.request_id,
                        now=now,
                        period_bounds=(primary_bounds, comparison_bounds)
                        if comparison_bounds
                        else (primary_bounds,),
                    )
                    primary_compiled = _compile_period(
                        goal=goal,
                        selection=selection,
                        grant=grant,
                        closure=closure,
                        start=primary_bounds[0],
                        end_exclusive=primary_bounds[1],
                        suffix="primary",
                    )
                    comparison_compiled = (
                        _compile_period(
                            goal=goal,
                            selection=selection,
                            grant=grant,
                            closure=closure,
                            start=comparison_bounds[0],
                            end_exclusive=comparison_bounds[1],
                            suffix="comparison",
                        )
                        if comparison_bounds is not None
                        else None
                    )
                except (LfRuntimeClosureError, LfAnalyticsRequestRejected) as exc:
                    bound._bindings[node.node_id] = _BoundAnalyticsCall(
                        goal_id=goal.goal_id,
                        query=goal.standalone_query,
                        selection=selection,
                        failed_code=exc.code,
                        period_coverage=(
                            exc.period_coverage
                            if isinstance(exc, LfAnalyticsPeriodOutsideCoverageError)
                            else None
                        ),
                    )
                    continue
                except Exception:
                    logger.exception("goal descriptive analytics binding failed")
                    bound._bindings[node.node_id] = _BoundAnalyticsCall(
                        goal_id=goal.goal_id,
                        query=goal.standalone_query,
                        selection=selection,
                        failed_code="LF_ANALYTICS_BIND_FAILED",
                    )
                    continue
                node_versions = {
                    "data_profile": closure.data_profile.profile_version,
                    "source_binding": closure.source_binding.binding_version,
                }
                if closure.provider_data_version:
                    node_versions["provider_data_version"] = closure.provider_data_version
                versions[goal.goal_id] = node_versions
                bound._bindings[node.node_id] = _BoundAnalyticsCall(
                    goal_id=goal.goal_id,
                    query=goal.standalone_query,
                    selection=selection,
                    closure=closure,
                    primary_start=primary_bounds[0],
                    primary_end_exclusive=primary_bounds[1],
                    comparison_start=comparison_bounds[0] if comparison_bounds else None,
                    comparison_end_exclusive=comparison_bounds[1] if comparison_bounds else None,
                    primary_compiled=primary_compiled,
                    comparison_compiled=comparison_compiled,
                    runtime_lineage=primary_compiled[3],
                    source_versions=node_versions,
                )
            return versions

        versions = await anyio.to_thread.run_sync(bind)
        return GoalToolBinding(tool=bound, source_versions=versions)

    async def execute_goal(
        self,
        invocation: GoalNodeInvocation,
        dependencies: Mapping[str, BoundGoalDependency],
        cancellation: ExecutionCancellation,
    ) -> GoalToolResponseV1:
        bound = self._bindings.get(invocation.node_id)
        if bound is None or bound.goal_id != invocation.scope.goal_id:
            raise ExecutionScopeViolation("GOAL_ANALYTICS_REQUEST_BINDING_MISSING")
        if dependencies:
            return GoalToolResponseV1(
                status="failed", error_code="GOAL_ANALYTICS_DEPENDENCY_UNSUPPORTED"
            )
        if cancellation.is_cancelled:
            return GoalToolResponseV1(status="failed", error_code="EXECUTION_CANCELLED")
        if bound.denied_code is not None:
            return GoalToolResponseV1(status="denied", error_code=bound.denied_code)
        if (
            bound.failed_code is not None
            or bound.primary_compiled is None
            or bound.selection is None
        ):
            return GoalToolResponseV1(
                status="failed",
                error_code=bound.failed_code or "LF_ANALYTICS_EXECUTION_NOT_BOUND",
                period_coverage=bound.period_coverage,
            )
        p_node, p_ctx, p_input, p_lineage = bound.primary_compiled
        try:
            primary_env = await self._tool.execute_v2(
                p_node,
                p_ctx,
                p_input,
                p_lineage,
                cancellation,
                idempotency_key=f"goal:{invocation.node_id}:primary",
                execution_round=1,
                superstep=1,
            )
            comparison_env = None
            if bound.comparison_compiled is not None:
                c_node, c_ctx, c_input, c_lineage = bound.comparison_compiled
                comparison_env = await self._tool.execute_v2(
                    c_node,
                    c_ctx,
                    c_input,
                    c_lineage,
                    cancellation,
                    idempotency_key=f"goal:{invocation.node_id}:comparison",
                    execution_round=1,
                    superstep=2,
                )
        except GovernedAnalyticsToolError as exc:
            if exc.code in {
                "DATA_QUERY_ACCESS_DENIED",
                "SALES_PROVIDER_ACCESS_DENIED",
                "SALES_PROVIDER_SCOPE_UNSUPPORTED",
            }:
                return GoalToolResponseV1(status="denied", error_code=exc.code)
            return GoalToolResponseV1(status="failed", error_code=exc.code)
        except Exception:
            logger.exception("goal descriptive analytics execution failed")
            return GoalToolResponseV1(
                status="failed", error_code="GOVERNED_ANALYTICS_EXECUTION_FAILED"
            )

        p_payload = primary_env.payload
        if not isinstance(p_payload, AnalyticsDataViewPayloadV1):
            return GoalToolResponseV1(
                status="failed", error_code="GOVERNED_ANALYTICS_RESULT_REJECTED"
            )
        p_total, unit, p_months = _sum_observations(p_payload)
        c_total: Decimal | None = None
        c_months: dict[str, Decimal] = {}
        c_row_count = 0
        if comparison_env is not None and isinstance(
            comparison_env.payload, AnalyticsDataViewPayloadV1
        ):
            c_total, c_unit, c_months = _sum_observations(comparison_env.payload)
            unit = unit or c_unit
            c_row_count = comparison_env.payload.row_count

        if p_total is None and (comparison_env is None or c_total is None):
            return GoalToolResponseV1(
                status="empty",
                source_versions=bound.source_versions,
                limitation_codes=primary_env.limitation_codes,
            )

        delta: Decimal | None = None
        delta_pct: Decimal | None = None
        if p_total is not None and c_total is not None:
            delta = Context(prec=50).subtract(p_total, c_total)
            if c_total > 0:
                delta_pct = (delta / c_total) * Decimal("100")

        metrics: list[AggregateMetric] = [
            AggregateMetric(
                metric_id=bound.selection.metric_id,
                value=_to_scalar(p_total),
                unit=unit,
                previous_value=_to_scalar(c_total),
                delta=_to_scalar(delta),
                delta_pct=float(delta_pct) if delta_pct is not None else None,
                missing_reason="NO_DATA_IN_PERIOD" if p_total is None else None,
                previous_missing_reason=(
                    "NO_DATA_IN_PERIOD" if comparison_env is not None and c_total is None else None
                ),
            )
        ]
        for month in sorted(p_months):
            metrics.append(
                AggregateMetric(
                    metric_id=f"{bound.selection.metric_id}@{month}",
                    value=_to_scalar(p_months[month]),
                    unit=unit,
                )
            )
        for month in sorted(c_months):
            if f"{bound.selection.metric_id}@{month}" in {m.metric_id for m in metrics}:
                continue
            metrics.append(
                AggregateMetric(
                    metric_id=f"{bound.selection.metric_id}@baseline:{month}",
                    value=_to_scalar(c_months[month]),
                    unit=unit,
                )
            )
        payload = AggregateMetricsPayload(
            metrics=tuple(metrics),
            source_query_refs=(bound.selection.query_id,),
            provider_receipt_ids=tuple(
                p.provider_receipt_id
                for env in (primary_env, comparison_env)
                if env is not None
                for p in env.provenance
                if p.provider_receipt_id
            ),
            row_count=p_payload.row_count + c_row_count,
        )
        return GoalToolResponseV1(
            status="ok",
            typed_payload=payload,
            source_versions=bound.source_versions,
            limitation_codes=primary_env.limitation_codes,
        )
