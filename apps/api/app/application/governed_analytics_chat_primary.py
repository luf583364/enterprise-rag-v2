"""Ordinary-chat ingress for the single current LF five-layer runtime."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Callable

from app.application.analysis_directive_service import AnalysisDirectiveService
from app.application.artifact_resolver import (
    ArtifactAccessContextV3,
    RequestScopedArtifactResolver,
)
from app.application.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.five_layer_runtime import FiveLayerRunControlV3, FiveLayerRunOptions
from app.application.governed_analytics_execution_v2 import (
    compile_governed_lf_analytics_execution_v2,
)
from app.application.governed_sales_artifact_codecs import (
    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    CONTEXT_PACKET_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_BATCH_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    QUERY_ENVELOPE_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
    context_packet_artifact_revision,
)
from app.application.lf_analytics_request import (
    LfAnalyticsRequestRejected,
    select_lf_analytics_request,
)
from app.application.lf_runtime_closure import ExactLfRuntimeClosureProvider
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2
from app.domain.agent_run.state_v4 import AgentRunStateV4
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.db.catalog import QueryCatalog, build_lf_request_analytics_catalog
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION, QueryEnvelope
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION, RoutePlan


class GovernedAnalyticsChatPrimaryError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GovernedAnalyticsChatPrimary:
    """Seed StateV4, run the current chain, and stop before persistence."""

    def __init__(
        self,
        *,
        runtime: CurrentFiveLayerRuntime,
        artifacts: RequestScopedArtifactResolver,
        closure_provider: ExactLfRuntimeClosureProvider,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._runtime = runtime
        self._artifacts = artifacts
        self._closures = closure_provider
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant,
    ) -> AnswerViewModelV2:
        now = self._aware_now()
        try:
            selection = select_lf_analytics_request(route_plan.query_resolution.effective_query)
        except LfAnalyticsRequestRejected as exc:
            raise GovernedAnalyticsChatPrimaryError(exc.code) from exc
        if selection is None:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_METRIC_NOT_APPROVED")
        directive_result = AnalysisDirectiveService().build_v2(route_plan)
        if directive_result.directive is None or directive_result.decision.outcome != "ready":
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_DIRECTIVE_NOT_READY")
        directive = directive_result.directive
        closure = self._closures.resolve(
            query_id=selection.query_id,
            scope_grant=grant,
            request_id=query_envelope.request_context.request_id,
            now=now,
        )
        catalog = build_lf_request_analytics_catalog(
            query_id=selection.query_id,
            profile=closure.data_profile,
            data_quality_gate=closure.data_quality_gate,
            grant=grant,
        )
        start, end_exclusive = _whole_month_bounds(route_plan)
        if selection.comparison_requested and _shift_month(start, 2) != end_exclusive:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_COMPARISON_TWO_MONTHS_REQUIRED")
        runtime_lineage = RuntimeLineageRefV1.build(
            release_id=query_envelope.runtime_snapshot.release_id,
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
        route_request_ref = route_plan.request_ref
        request_ref = RequestRef(
            request_id=route_request_ref.request_id,
            trace_id=route_request_ref.trace_id,
            agent_run_id=context_packet.envelope.agent_run_id,
            actor_id=query_envelope.actor_context.actor_id,
            workspace=grant.workspace,
            query_envelope_hash=route_request_ref.query_envelope_hash,
            context_packet_id=route_request_ref.context_packet_id,
            context_packet_revision=context_packet_artifact_revision(
                route_request_ref.context_packet_revision
            ),
        )
        query_ref = _query_envelope_ref(query_envelope)
        route_ref = _route_plan_ref(route_plan)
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
        input_id = f"execution-input:lf-chat:{canonical_sha256(route_plan)[:24]}"
        execution_input, plan = compile_governed_lf_analytics_execution_v2(
            execution_input_id=input_id,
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
            timezone=query_envelope.query_input.timezone,
        )
        binding = bind_execution_plan_v2(
            plan,
            binding_id=f"execution-binding:lf-chat:{canonical_sha256(plan)[:24]}",
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_lineage,
            query_spec=execution_input.query_spec,
            data_profiles=(closure.data_profile,),
            source_bindings=(closure.source_binding,),
            row_policies=closure.row_policy_refs,
            field_policies=closure.field_policy_refs,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
        )
        control = build_execution_control_context_v2(
            plan,
            context_id=f"execution-control:lf-chat:{canonical_sha256(binding)[:24]}",
            binding=binding,
            grant=grant,
            query_spec=execution_input.query_spec,
            data_profiles=(closure.data_profile,),
            source_bindings=(closure.source_binding,),
            row_policies=closure.row_policy_refs,
            field_policies=closure.field_policy_refs,
            validated_at=now,
        )
        access = ArtifactAccessContextV3(
            request_ref=request_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=runtime_lineage,
            stage="execution",
        )
        bound = self._artifacts.bind_v3(access)
        try:
            refs = {
                "query": bound.put(QUERY_ENVELOPE_ARTIFACT_KIND, query_envelope),
                "context": bound.put(CONTEXT_PACKET_ARTIFACT_KIND, context_packet),
                "route": bound.put(ROUTE_PLAN_ARTIFACT_KIND, route_plan),
                "decision": bound.put(
                    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND, directive_result.decision
                ),
                "directive": bound.put(ANALYSIS_DIRECTIVE_ARTIFACT_KIND, directive),
                "plan": bound.put(EXECUTION_PLAN_ARTIFACT_KIND, plan),
                "input": bound.put(
                    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
                    execution_input,
                ),
                "control": bound.put(EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND, control),
            }
            if refs["query"] != query_ref or refs["route"] != route_ref:
                raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_ROUTING_CLOSURE_INVALID")
            state = AgentRunStateV4(
                state_id=f"state:lf-chat:{canonical_sha256(request_ref)[:24]}",
                agent_run_id=request_ref.agent_run_id,
                revision=1,
                lifecycle="route_ready",
                request_ref=request_ref,
                query_envelope_ref=refs["query"],
                context_packet_ref=refs["context"],
                route_plan_ref=refs["route"],
                analysis_directive_decision_ref=refs["decision"],
                analysis_directive_ref=refs["directive"],
                execution_plan_ref=refs["plan"],
                execution_input_ref=refs["input"],
                execution_control_context_ref=refs["control"],
                scope_grant_ref=grant.to_execution_ref(),
                runtime_lineage_ref=runtime_lineage,
                budget_state=ExecutionBudgetState(
                    max_calls=1,
                    used_calls=0,
                    max_elapsed_ms=plan.max_elapsed_ms,
                    elapsed_ms=0,
                ),
                next_action=AgentRunNextActionV2(
                    action="execute_plan",
                    reason_code="GOVERNED_ANALYTICS_ROUTE_READY",
                ),
                reason_codes=("GOVERNED_ANALYTICS_ROUTE_READY",),
                created_at=now,
                updated_at=now,
            )
        except Exception:
            self._artifacts.release_v3(
                request_ref.agent_run_id,
                runtime_lineage_ref=runtime_lineage,
            )
            raise
        cancellation = ExecutionCancellation()
        try:
            result = await self._runtime.run_v4(
                state,
                FiveLayerRunOptions(
                    thread_id=state.agent_run_id,
                    max_transitions=16,
                    stop_before_action="persist_delivery",
                ),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=cancellation,
                ),
            )
            if (
                result.lifecycle not in {"delivery_ready", "delivery_ready_degraded"}
                or result.next_action.action != "persist_delivery"
                or result.answer_view_ref is None
            ):
                error = GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_DELIVERY_NOT_READY")
                error.add_note(
                    "internal_state="
                    f"{result.lifecycle}/{result.next_action.action}/"
                    f"{','.join(result.reason_codes)}"
                )
                if result.execution_batch_refs:
                    diagnostic_access = ArtifactAccessContextV3(
                        request_ref=request_ref,
                        scope_grant_ref=grant.to_execution_ref(),
                        runtime_lineage_ref=runtime_lineage,
                        stage="evidence",
                    )
                    batch = self._artifacts.bind_v3(diagnostic_access).resolve(
                        result.execution_batch_refs[-1],
                        expected_kind=EXECUTION_BATCH_ARTIFACT_KIND,
                        expected_type=ExecutionResultBatchV2,
                    )
                    error.add_note(
                        "internal_execution="
                        + ";".join(
                            f"{item.status}:"
                            f"{item.error.code if item.error is not None else 'none'}:"
                            f"{item.error.internal_error_ref if item.error is not None else 'none'}"
                            for item in batch.results
                        )
                    )
                raise error
            answer_access = ArtifactAccessContextV3(
                request_ref=request_ref,
                scope_grant_ref=grant.to_execution_ref(),
                runtime_lineage_ref=runtime_lineage,
                stage="delivery",
            )
            return self._artifacts.bind_v3(answer_access).resolve(
                result.answer_view_ref,
                expected_kind=ANSWER_VIEW_ARTIFACT_KIND,
                expected_type=AnswerViewModelV2,
            )
        finally:
            try:
                self._runtime.release_v4(
                    state.agent_run_id,
                    runtime_lineage_ref=runtime_lineage,
                )
            finally:
                self._artifacts.release_v3(
                    state.agent_run_id,
                    runtime_lineage_ref=runtime_lineage,
                )

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_CLOCK_INVALID")
        return value


def request_catalog_for_execution_input(execution_input) -> QueryCatalog:
    return build_lf_request_analytics_catalog(
        query_id=execution_input.query_spec.query_id,
        profile=execution_input.data_profile,
        data_quality_gate=execution_input.data_quality_gate,
        grant=execution_input.scope_grant,
    )


def _whole_month_bounds(plan: RoutePlan) -> tuple[date, date]:
    value = plan.scope.scope_intent.time_scope
    try:
        start_text, end_text = (value or "").split("/", maxsplit=1)
        start = date.fromisoformat(start_text)
        inclusive_end = date.fromisoformat(end_text)
        end_exclusive = inclusive_end + timedelta(days=1)
    except (TypeError, ValueError) as exc:
        raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_TIME_SCOPE_INVALID") from exc
    if start.day != 1 or end_exclusive.day != 1 or start >= end_exclusive:
        raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_WHOLE_MONTH_REQUIRED")
    return start, end_exclusive


def _shift_month(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    return date(month_index // 12, month_index % 12 + 1, 1)


def _query_envelope_ref(envelope: QueryEnvelope) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=envelope.request_context.request_id,
        artifact_schema_version=QUERY_ENVELOPE_SCHEMA_VERSION,
        revision=1,
        artifact_hash=canonical_sha256(envelope),
    )


def _route_plan_ref(plan: RoutePlan) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=plan.route_plan_id,
        artifact_schema_version=ROUTE_PLAN_SCHEMA_VERSION,
        revision=plan.revision,
        artifact_hash=canonical_sha256(plan),
    )


__all__ = [
    "GovernedAnalyticsChatPrimary",
    "GovernedAnalyticsChatPrimaryError",
    "request_catalog_for_execution_input",
]
