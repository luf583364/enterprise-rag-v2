"""Ordinary-chat ingress for the single current LF five-layer runtime."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import ExitStack, nullcontext
from datetime import UTC, date, datetime, timedelta
from functools import partial
from threading import BoundedSemaphore
from typing import TYPE_CHECKING, Callable, Literal

import anyio

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.orchestration.five_layer_runtime import (
    FiveLayerRunControlV3,
    FiveLayerRunOptions,
)
from app.application.execution.governed_analytics_execution_v2 import (
    combine_fixed_sales_monthly_report_execution_v2,
    compile_governed_lf_analytics_execution_v2,
    dynamic_analytics_execution_budget,
    dynamic_analytics_query_eligible,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    CITATION_CATALOG_ARTIFACT_KIND,
    CONTEXT_PACKET_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_BATCH_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    DELIVERY_PLAN_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
    context_packet_artifact_revision,
)
from app.application.data_services.lf_analytics_request import (
    LfAnalyticsRequestRejected,
    select_lf_analytics_request,
    select_lf_fixed_sales_monthly_report,
    select_lf_metric_request,
)
from app.application.data_services.lf_runtime_closure import (
    ExactLfRuntimeClosureProvider,
    ResolvedLfRuntimeClosure,
)
from app.application.evidence.governed_sales_evidence_pipeline import (
    build_governed_sales_evidence_pipeline,
)
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntimeV2,
)
from app.application.analysis.governed_sales_analysis import GovernedSalesAnalysisCoordinator
from app.application.delivery.governed_sales_delivery import (
    GovernedSalesDeliveryCoordinator,
    build_report_answer_view,
)
from app.application.execution.execution_progress import ProgressiveReportObserverV1
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import (
    DeliveryRequestV1,
)
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.planning import AgentExecutionBudget
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2
from app.domain.agent_run.state_v4 import AgentRunStateV4
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.db.catalog import (
    P0_SALES_DEFAULT_METRIC_IDS,
    QueryCatalog,
    build_lf_request_analytics_catalog,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.lf_metric_intent import classify_lf_report_intent
from app.domain.query_routing.query_envelope import (
    QueryEnvelope,
    StructuredDataQueryEnvelopeV1,
    PeriodDataQueryV1,
    has_historical_analysis_ref,
)
from app.domain.query_routing.route_plan import RoutePlan, RoutePlanV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV2
from app.domain.reporting.snapshot_v3 import (
    CreatorProvenanceV3,
    ReportSnapshotV3,
    ReportingPeriodV3,
)

if TYPE_CHECKING:
    from app.schemas.data_platform import PeriodDataResultV1
    from app.application.reporting.governed_ad_hoc_report_coordinator import (
        GovernedAdHocReportCoordinator,
    )
    from app.application.access.historical_analysis_access import HistoricalAnalysisRecorder
    from app.application.reporting.report_service import ReportService
    from app.application.reporting.governed_standard_report_coordinator import (
        GovernedStandardReportCoordinator,
    )


class GovernedAnalyticsChatPrimaryError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class GovernedReportIngressDecision:
    """Typed write-path decision made before any report execution or persistence."""

    target: Literal["not_report", "compatibility_v3", "governed_v4", "reject"]
    reason_code: str


def governed_report_ingress_decision(
    *,
    enabled: bool,
    route_plan: RoutePlan,
) -> GovernedReportIngressDecision:
    """Select the report write boundary from validated RoutePlan semantics."""

    report_goals = tuple(
        goal for goal in route_plan.goals if goal.goal_type == "delivery.report_request"
    )
    report_delivery = route_plan.delivery_intent.mode == "report"
    if not report_goals and not report_delivery:
        return GovernedReportIngressDecision(
            target="not_report",
            reason_code="GOVERNED_STANDARD_REPORT_NOT_REQUESTED",
        )
    if not enabled:
        return GovernedReportIngressDecision(
            target="compatibility_v3",
            reason_code="GOVERNED_STANDARD_REPORTS_V1_DISABLED",
        )
    report_scope_refs = tuple(
        reference
        for goal in report_goals
        for reference in goal.resolved_slot_refs
        if reference.startswith("slot:report_scope:")
    )
    eligible = (
        route_plan.disposition == "proceed"
        and report_delivery
        and len(report_goals) == 1
        and len(report_scope_refs) == 1
    )
    if eligible:
        return GovernedReportIngressDecision(
            target="governed_v4",
            reason_code="GOVERNED_STANDARD_REPORT_V4_ELIGIBLE",
        )
    return GovernedReportIngressDecision(
        target="reject",
        reason_code="GOVERNED_STANDARD_REPORT_V4_REQUEST_INELIGIBLE",
    )


class GovernedAnalyticsChatPrimary:
    """Seed StateV4, run the current chain, and stop before persistence."""

    def __init__(
        self,
        *,
        runtime: CurrentFiveLayerRuntime,
        artifacts: RequestScopedArtifactResolver,
        closure_provider: ExactLfRuntimeClosureProvider,
        orchestration: OrchestrationRuntimeV2 | None = None,
        analysis_coordinator: GovernedSalesAnalysisCoordinator | None = None,
        delivery_coordinator: GovernedSalesDeliveryCoordinator | None = None,
        report_service: "ReportService | None" = None,
        standard_report_coordinator: "GovernedStandardReportCoordinator | None" = None,
        ad_hoc_report_coordinator: "GovernedAdHocReportCoordinator | None" = None,
        historical_analysis_recorder: "HistoricalAnalysisRecorder | None" = None,
        governed_standard_reports_v1_enabled: bool = False,
        compose_chat: bool = False,
        analysis_budget: AnalysisBudget | None = None,
        clock: Callable[[], datetime] | None = None,
        query_access_guard: Callable[[QueryEnvelope, tuple[str, ...]], None] | None = None,
        dynamic_execution_enabled: bool = False,
        dynamic_request_admission: Callable[..., None] | None = None,
        dynamic_request_scope_factory: Callable | None = None,
    ) -> None:
        self._runtime = runtime
        self._artifacts = artifacts
        self._closures = closure_provider
        self._orchestration = orchestration
        self._analysis = analysis_coordinator
        self._delivery = delivery_coordinator
        self._reports = report_service
        self._standard_reports = standard_report_coordinator
        self._ad_hoc_reports = ad_hoc_report_coordinator
        self._historical_analysis_recorder = historical_analysis_recorder
        self._governed_standard_reports_v1_enabled = governed_standard_reports_v1_enabled
        self._compose_chat = compose_chat
        self._analysis_budget = analysis_budget or AnalysisBudget(
            max_claims=24,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._closure_workers = BoundedSemaphore(4)
        self._period_query = None
        self._query_access_guard = query_access_guard
        self._dynamic_execution_enabled = dynamic_execution_enabled
        self._dynamic_request_admission = dynamic_request_admission
        self._dynamic_request_scope_factory = dynamic_request_scope_factory
        if query_access_guard is not None:
            self.attach_query_access_guard(query_access_guard)

    def attach_period_query(self, query):
        self._period_query = query

    def attach_query_access_guard(
        self,
        guard: Callable[[QueryEnvelope, tuple[str, ...]], None],
    ) -> None:
        self._query_access_guard = guard
        if self._ad_hoc_reports is not None:
            self._ad_hoc_reports.attach_query_access_guard(guard)

    def attach_report_service(self, report_service: "ReportService") -> None:
        """Complete the existing container's late-bound report persistence dependency."""

        self._reports = report_service

    def attach_standard_report_coordinator(
        self,
        coordinator: "GovernedStandardReportCoordinator",
    ) -> None:
        """Late-bind the report-level coordinator after persistence is available."""

        self._standard_reports = coordinator

    def attach_ad_hoc_report_coordinator(
        self,
        coordinator: "GovernedAdHocReportCoordinator",
    ) -> None:
        self._ad_hoc_reports = coordinator
        if self._query_access_guard is not None:
            coordinator.attach_query_access_guard(self._query_access_guard)

    async def run(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant,
    ) -> "AnswerViewModelV2 | PeriodDataResultV1":
        guard = self._query_access_guard
        if isinstance(query_envelope, StructuredDataQueryEnvelopeV1) and isinstance(
            query_envelope.data_query, PeriodDataQueryV1
        ):
            from app.application.analysis.period_analytics import analyze_period
            from app.application.delivery.period_data_view import period_data_view

            if self._period_query is None or guard is None:
                raise GovernedAnalyticsChatPrimaryError("PERIOD_PROVIDER_UNAVAILABLE")
            snapshot, receipt, state = await self._period_query.execute(
                query_envelope, route_plan, grant
            )
            analysis = analyze_period(query_envelope.data_query, snapshot.data)
            return period_data_view(query_envelope, snapshot, receipt, state, analysis)
        rule_ids: tuple[str, ...] = ()
        if guard is not None:
            if isinstance(query_envelope, StructuredDataQueryEnvelopeV1):
                rule_ids = (query_envelope.data_query.rule_id,)
            else:
                query = route_plan.query_resolution.effective_query
                # Standard and fixed monthly reports require the same three rules,
                # even when the fixed aggregate cannot express the requested cutoff.
                report = classify_lf_report_intent(query)
                if (
                    report.family == "sales_standard_v1"
                    and report.granularity == "month"
                    and report.reason_code is None
                ):
                    rule_ids = P0_SALES_DEFAULT_METRIC_IDS
                else:
                    selected = select_lf_analytics_request(query)
                    rule_ids = (selected.metric_id,) if selected is not None else ()
            if rule_ids:
                guard(query_envelope, rule_ids)
        request_scope = nullcontext()
        if self._dynamic_execution_enabled and self._dynamic_request_scope_factory is not None:
            from app.application.execution.execution_planning_model_sources import (
                current_execution_planning_request_binding,
            )

            report = governed_report_ingress_decision(
                enabled=self._governed_standard_reports_v1_enabled,
                route_plan=route_plan,
            )
            if report.target == "not_report" and not isinstance(
                query_envelope, StructuredDataQueryEnvelopeV1
            ):
                try:
                    selected = select_lf_analytics_request(
                        route_plan.query_resolution.effective_query
                    )
                except LfAnalyticsRequestRejected as exc:
                    raise GovernedAnalyticsChatPrimaryError(exc.code) from exc
                if (
                    selected is not None
                    and dynamic_analytics_query_eligible(
                        query_envelope.schema_version,
                        selected.query_id,
                        is_report=False,
                    )
                    and current_execution_planning_request_binding() is None
                ):
                    request_scope = self._dynamic_request_scope_factory(
                        query_envelope=query_envelope,
                        context_packet=context_packet,
                        route_plan=route_plan,
                        grant=grant,
                        metric_ids=(selected.metric_id,),
                        authorize=lambda: (
                            guard(query_envelope, (selected.metric_id,)) if guard else None
                        ),
                        now=self._clock,
                    )
        with ExitStack() as stack:
            try:
                stack.enter_context(request_scope)
            except PermissionError:
                raise GovernedAnalyticsChatPrimaryError(
                    "DYNAMIC_PLANNING_INPUT_UNAVAILABLE"
                ) from None
            answer = await self._run(
                query_envelope=query_envelope,
                context_packet=context_packet,
                route_plan=route_plan,
                grant=grant,
            )
        if guard is not None and rule_ids:
            guard(query_envelope, rule_ids)
        return answer

    async def _run(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant,
    ) -> AnswerViewModelV2:
        now = self._aware_now()
        report_ingress = governed_report_ingress_decision(
            enabled=self._governed_standard_reports_v1_enabled,
            route_plan=route_plan,
        )
        if report_ingress.target == "governed_v4":
            if has_historical_analysis_ref(query_envelope):
                if (
                    self._ad_hoc_reports is None
                    or not isinstance(route_plan, RoutePlanV2)
                    or not isinstance(grant, AuthorizedScopeGrantV2)
                ):
                    raise GovernedAnalyticsChatPrimaryError(
                        "GOVERNED_AD_HOC_REPORT_V4_COORDINATOR_NOT_CONFIGURED"
                    )
                generated = self._ad_hoc_reports.generate(
                    query_envelope=query_envelope,
                    context_packet=context_packet,
                    route_plan=route_plan,
                    grant=grant,
                )
                artifact = generated.historical_artifact
                return _answer_with_report_artifact(
                    answer=generated.answer_view,
                    delivery_plan=artifact.delivery_plan,
                    analysis_output=artifact.analysis_output,
                    citation_catalog=artifact.citation_catalog,
                    report=generated.report_snapshot,
                )
            if self._standard_reports is None:
                raise GovernedAnalyticsChatPrimaryError(
                    "GOVERNED_STANDARD_REPORT_V4_COORDINATOR_NOT_CONFIGURED"
                )
            from app.application.reporting.governed_standard_report_coordinator import (
                GovernedStandardReportRuntimeInput,
            )

            from app.application.reporting.governed_standard_report_coordinator import (
                GovernedStandardReportArtifactFailure,
            )

            try:
                generated = await self._standard_reports.generate(
                    runtime_input=GovernedStandardReportRuntimeInput(
                        query_envelope=query_envelope,
                        context_packet=context_packet,
                        route_plan=route_plan,
                    ),
                    grant=grant,
                    delivery_observer=ProgressiveReportObserverV1(
                        lambda: (
                            self._query_access_guard(
                                query_envelope,
                                (
                                    "sales_order_count",
                                    "sales_amount_total",
                                    "sales_actual_payable_total",
                                ),
                            )
                            if self._query_access_guard is not None
                            else None
                        )
                    ),
                )
            except GovernedStandardReportArtifactFailure as exc:
                if self._query_access_guard is not None:
                    self._query_access_guard(
                        query_envelope,
                        ("sales_order_count", "sales_amount_total", "sales_actual_payable_total"),
                    )
                return exc.view_model
            if (
                self._query_access_guard is not None
                and getattr(generated.report_snapshot, "report_family", None) == "sales_standard_v1"
            ):
                self._query_access_guard(
                    query_envelope,
                    tuple(
                        ref.metric_id
                        for ref in generated.report_snapshot.metric_definition_versions
                    ),
                )
            primary_pipeline = generated.evidence.metric_results[0]
            return _answer_with_report_artifact(
                answer=generated.answer_view,
                delivery_plan=generated.primary_delivery_plan,
                analysis_output=generated.primary_analysis_output,
                citation_catalog=primary_pipeline.citation_catalog,
                report=generated.report_snapshot,
                request_association=generated.request_association,
                report_only=getattr(
                    getattr(generated.report_request_plan.request, "deliverable_spec", None),
                    "response_mode",
                    None,
                )
                == "report_only",
            )
        if report_ingress.target == "reject":
            raise GovernedAnalyticsChatPrimaryError(report_ingress.reason_code)
        fixed_report = (
            None
            if isinstance(query_envelope, StructuredDataQueryEnvelopeV1)
            else select_lf_fixed_sales_monthly_report(route_plan.query_resolution.effective_query)
        )
        if fixed_report is not None:
            return await self._run_fixed_sales_monthly_report(
                query_envelope=query_envelope,
                context_packet=context_packet,
                route_plan=route_plan,
                grant=grant,
                selection=fixed_report,
                started_at=now,
            )
        if isinstance(query_envelope, StructuredDataQueryEnvelopeV1):
            selection = select_lf_metric_request(query_envelope.data_query.rule_id)
            start, end = _whole_month_bounds(route_plan)
            if (
                canonical_sha256(query_envelope) != route_plan.request_ref.query_envelope_hash
                or start != query_envelope.data_query.period_start
                or end != query_envelope.data_query.period_end_exclusive
            ):
                raise GovernedAnalyticsChatPrimaryError("STRUCTURED_QUERY_ROUTE_BINDING_MISMATCH")
        else:
            try:
                selection = select_lf_analytics_request(route_plan.query_resolution.effective_query)
            except LfAnalyticsRequestRejected as exc:
                raise GovernedAnalyticsChatPrimaryError(exc.code) from exc
        if selection is None:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_METRIC_NOT_APPROVED")
        dynamic_query = self._dynamic_execution_enabled and dynamic_analytics_query_eligible(
            query_envelope.schema_version,
            selection.query_id,
            is_report=report_ingress.target != "not_report",
        )
        if dynamic_query:
            # Deny unavailable planning input before even the Oracle schema preflight.
            if self._dynamic_request_admission is None:
                raise GovernedAnalyticsChatPrimaryError("DYNAMIC_PLANNING_INPUT_UNAVAILABLE")
            try:
                self._dynamic_request_admission(query_envelope=query_envelope, grant=grant)
            except PermissionError:
                raise GovernedAnalyticsChatPrimaryError(
                    "DYNAMIC_PLANNING_INPUT_UNAVAILABLE"
                ) from None
        directive_result = AnalysisDirectiveService().build_v2(
            route_plan,
            selection=selection,
            compose_chat=self._compose_chat
            and not isinstance(query_envelope, StructuredDataQueryEnvelopeV1),
        )
        if directive_result.directive is None or directive_result.decision.outcome != "ready":
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_DIRECTIVE_NOT_READY")
        directive = directive_result.directive
        start, end_exclusive = _whole_month_bounds(route_plan)
        closure = await self._resolve_closure(
            query_id=selection.query_id,
            scope_grant=grant,
            request_id=query_envelope.request_context.request_id,
            now=now,
            period_bounds=((start, end_exclusive),),
        )
        catalog = build_lf_request_analytics_catalog(
            query_id=selection.query_id,
            profile=closure.data_profile,
            data_quality_gate=closure.data_quality_gate,
            grant=grant,
        )
        calendar_halves = directive.period_comparison == "calendar_halves"
        if calendar_halves and (start.month != 1 or end_exclusive != date(start.year + 1, 1, 1)):
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_CALENDAR_HALVES_WINDOW_REQUIRED")
        if (
            selection.comparison_requested
            and not calendar_halves
            and _shift_month(start, 2) != end_exclusive
        ):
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
                "query": bound.put(
                    query_envelope.schema_version,
                    query_envelope,
                ),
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
            execution_budget = (
                dynamic_analytics_execution_budget(plan)
                if dynamic_query
                else AgentExecutionBudget(max_calls=1, max_elapsed_ms=plan.max_elapsed_ms)
            )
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
                    max_calls=execution_budget.max_calls,
                    used_calls=0,
                    max_elapsed_ms=execution_budget.max_elapsed_ms,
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
                    from app.domain.analytics.sales_provider import PROVIDER_ERROR_MESSAGES

                    causes = {item.error.code for item in batch.results if item.error}
                    if len(causes) == 1 and causes.issubset(PROVIDER_ERROR_MESSAGES):
                        raise GovernedAnalyticsChatPrimaryError(causes.pop())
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
            delivery_artifacts = self._artifacts.bind_v3(answer_access)
            answer = delivery_artifacts.resolve(
                result.answer_view_ref,
                expected_kind=ANSWER_VIEW_ARTIFACT_KIND,
                expected_type=AnswerViewModelV2,
            )
            if self._historical_analysis_recorder is not None:
                if (
                    result.analysis_output_ref is None
                    or result.citation_catalog_ref is None
                    or result.delivery_plan_ref is None
                ):
                    raise GovernedAnalyticsChatPrimaryError(
                        "LF_ANALYTICS_HISTORICAL_CLOSURE_NOT_READY"
                    )
                output = delivery_artifacts.resolve(
                    result.analysis_output_ref,
                    expected_kind=ANALYSIS_OUTPUT_ARTIFACT_KIND,
                    expected_type=AnalysisOutputEnvelopeV2,
                )
                catalog = _resolve_historical_citation_catalog(result, delivery_artifacts)
                plan = delivery_artifacts.resolve(
                    result.delivery_plan_ref,
                    expected_kind=DELIVERY_PLAN_ARTIFACT_KIND,
                    expected_type=DeliveryPlanV2,
                )
                self._historical_analysis_recorder.record(
                    query_envelope=query_envelope,
                    analysis_output=output,
                    citation_catalog=catalog,
                    delivery_plan=plan,
                    stored_at=max(self._aware_now(), plan.created_at),
                )
            return answer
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

    async def _run_fixed_sales_monthly_report(
        self,
        *,
        query_envelope: QueryEnvelope,
        context_packet: ContextPacket,
        route_plan: RoutePlan,
        grant,
        selection,
        started_at: datetime,
    ) -> AnswerViewModelV2:
        if (
            self._orchestration is None
            or self._analysis is None
            or self._delivery is None
            or self._reports is None
        ):
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_RUNTIME_NOT_READY")
        report_start, report_end_exclusive = _whole_month_bounds(route_plan)
        if _shift_month(report_start, 1) != report_end_exclusive:
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_ONE_MONTH_REQUIRED")
        descriptive_goals = tuple(
            goal for goal in route_plan.goals if goal.goal_type == "business.descriptive_analysis"
        )
        report_goals = tuple(
            goal for goal in route_plan.goals if goal.goal_type == "delivery.report_request"
        )
        if (
            len(descriptive_goals) != 3
            or len(report_goals) != 1
            or report_goals[0].depends_on_goal_ids
            != tuple(goal.goal_id for goal in descriptive_goals)
            or tuple(selection.query_ids)
            != (
                "sales_order_count_by_month",
                "sales_amount_total_by_month",
                "sales_actual_payable_by_month",
            )
        ):
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_GOAL_GRAPH_INVALID")

        analysis_start = _shift_month(report_start, -1)
        analysis_end_exclusive = report_end_exclusive
        child_plans = tuple(
            _fixed_report_metric_route(
                route_plan,
                goal=goal,
                metric_id=metric_id,
                analysis_start=analysis_start,
                analysis_end_exclusive=analysis_end_exclusive,
            )
            for goal, metric_id in zip(
                descriptive_goals,
                selection.metric_ids,
                strict=True,
            )
        )
        directive_results = tuple(AnalysisDirectiveService().build_v2(plan) for plan in child_plans)
        if any(
            item.directive is None or item.decision.outcome != "ready" for item in directive_results
        ):
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_DIRECTIVE_NOT_READY")
        directives = tuple(item.directive for item in directive_results)
        if any(item is None for item in directives):
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_DIRECTIVE_NOT_READY")

        closures = tuple(
            [
                await self._resolve_closure(
                    query_id=query_id,
                    scope_grant=grant,
                    request_id=query_envelope.request_context.request_id,
                    now=started_at,
                )
                for query_id in selection.query_ids
            ]
        )
        closure = closures[0]
        if any(not _same_source_closure(closure, item) for item in closures[1:]):
            raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_SOURCE_CLOSURE_MISMATCH")
        runtime_lineage = _runtime_lineage(query_envelope, grant, closure)
        request_ref = _execution_request_ref(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=grant,
        )
        query_ref = _query_envelope_ref(query_envelope)
        route_ref = _route_plan_ref(route_plan)
        compiled = []
        for query_id, metric_id, directive, item_closure in zip(
            selection.query_ids,
            selection.metric_ids,
            directives,
            closures,
            strict=True,
        ):
            assert directive is not None
            catalog = build_lf_request_analytics_catalog(
                query_id=query_id,
                profile=item_closure.data_profile,
                data_quality_gate=item_closure.data_quality_gate,
                grant=grant,
            )
            policies = ResolvedGovernedAnalyticsPoliciesV1(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                source_ids=(selection.source_id,),
                entity_ids=tuple(sorted(grant.authorized_entity_ids)),
                metric_ids=(metric_id,),
                dimension_ids=("sales_month",),
                row_policy_refs=item_closure.row_policy_refs,
                field_policy_refs=item_closure.field_policy_refs,
            )
            compiled.append(
                compile_governed_lf_analytics_execution_v2(
                    execution_input_id=(
                        "execution-input:lf-sales-report:"
                        f"{metric_id}:{canonical_sha256(route_plan)[:20]}"
                    ),
                    catalog=catalog,
                    query_id=query_id,
                    closure=item_closure,
                    grant=grant,
                    query_envelope_ref=query_ref,
                    route_plan_ref=route_ref,
                    directive=directive,
                    runtime_lineage=runtime_lineage,
                    row_policy_refs=item_closure.row_policy_refs,
                    field_policy_refs=item_closure.field_policy_refs,
                    resolved_policies=policies,
                    period_start=analysis_start,
                    period_end_exclusive=analysis_end_exclusive,
                    timezone=query_envelope.query_input.timezone,
                )
            )
        inputs, plan = combine_fixed_sales_monthly_report_execution_v2(tuple(compiled))
        binding = bind_execution_plan_v2(
            plan,
            binding_id=f"execution-binding:lf-sales-report:{canonical_sha256(plan)[:24]}",
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_lineage,
            query_spec=inputs[0].query_spec,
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
            context_id=f"execution-control:lf-sales-report:{canonical_sha256(binding)[:24]}",
            binding=binding,
            grant=grant,
            query_spec=inputs[0].query_spec,
            data_profiles=(closure.data_profile,),
            source_bindings=(closure.source_binding,),
            row_policies=closure.row_policy_refs,
            field_policies=closure.field_policy_refs,
            validated_at=started_at,
        )
        context = ToolExecutionContextV2(
            control=control,
            effective_query=route_plan.query_resolution.effective_query,
            source_ids=(selection.source_id,),
            entity_refs=tuple(sorted(grant.authorized_entity_ids)),
            period_start=analysis_start,
            period_end=analysis_end_exclusive - timedelta(days=1),
        )
        node_inputs = {
            node.node_id: execution_input
            for node, execution_input in zip(plan.nodes, inputs, strict=True)
        }
        cancellation = ExecutionCancellation()
        try:
            batch = await self._orchestration.execute_v2(
                plan,
                context,
                ExecutionRunOptions(
                    idempotency_key=(
                        "lf-sales-monthly-report:"
                        f"{request_ref.request_id}:{canonical_sha256(plan)[:20]}"
                    ),
                    expected_plan_revision=plan.revision,
                ),
                node_inputs,
                runtime_lineage,
                cancellation=cancellation,
            )
            coordinated_at = max(self._aware_now(), batch.completed_at)
            delivery_results = []
            answers = []
            base_snapshots = []
            outputs = []
            pipelines = []
            for metric_id, execution_input, directive in zip(
                selection.metric_ids,
                inputs,
                directives,
                strict=True,
            ):
                assert directive is not None
                pipeline = build_governed_sales_evidence_pipeline(
                    pipeline_id=f"lf-sales-report:{request_ref.request_id}:{metric_id}",
                    execution_batch=batch,
                    execution_input=execution_input,
                    execution_plan=plan,
                    analysis_directive=directive,
                    analysis_budget=self._analysis_budget,
                    coordinated_at=coordinated_at,
                )
                output = self._analysis.analyze(
                    pipeline.analysis_input,
                    produced_at=coordinated_at,
                )
                delivery_request = DeliveryRequestV1(
                    delivery_request_id=(
                        f"delivery-request:lf-sales-report:{request_ref.request_id}:{metric_id}"
                    ),
                    request_ref=request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale="zh-CN",
                    timezone=query_envelope.query_input.timezone,
                    requested_at=coordinated_at,
                )
                delivery_result, answer, base_snapshot = self._delivery.deliver(
                    output,
                    delivery_request=delivery_request,
                    citation_catalog=pipeline.citation_catalog,
                    analysis_directive=directive,
                    frozen_at=coordinated_at,
                )
                if answer is None or base_snapshot is None or delivery_result.plan is None:
                    raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_DELIVERY_NOT_READY")
                delivery_results.append(delivery_result)
                answers.append(answer)
                base_snapshots.append(base_snapshot)
                outputs.append(output)
                pipelines.append(pipeline)

            frozen_at = max(
                self._aware_now(),
                *(item.frozen_at for item in base_snapshots),
            )
            reporting_period = ReportingPeriodV3(
                period_start=report_start,
                period_end=report_end_exclusive - timedelta(days=1),
                timezone=query_envelope.query_input.timezone,
                period_label=f"{report_start.year}年{report_start.month}月",
                source_refs=tuple(item.to_ref() for item in directives if item is not None),
            )
            creator = CreatorProvenanceV3(
                actor_ref=grant.actor_id,
                role_id=grant.role,
                role_version="identity-role.v1",
                authorization_ref=grant.to_execution_ref(),
                created_at=frozen_at,
            )
            limitations = tuple(
                limitation for output in outputs for limitation in output.limitations
            )
            report = ReportSnapshotV3.freeze_published(
                report_snapshot_id=(
                    "report-snapshot:lf-sales-monthly:"
                    f"{request_ref.request_id}:{report_start:%Y-%m}"
                ),
                report_kind="fixed_sales_monthly",
                reporting_period=reporting_period,
                creator_provenance=creator,
                base_snapshots=tuple(base_snapshots),
                metric_definition_versions=tuple(
                    metric_ref
                    for directive in directives
                    if directive is not None
                    for metric_ref in directive.metric_refs
                ),
                dimension_definition_versions=tuple(
                    dimension_ref
                    for directive in directives
                    if directive is not None
                    for dimension_ref in directive.dimension_refs
                ),
                limitations=limitations,
            )
            stored = self._reports.save_snapshot_v3(report)
            return _answer_with_report_artifact(
                answer=answers[0],
                delivery_plan=delivery_results[0].plan,
                analysis_output=outputs[0],
                citation_catalog=pipelines[0].citation_catalog,
                report=stored,
            )
        finally:
            self._orchestration.release(request_ref.agent_run_id)

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_CLOCK_INVALID")
        return value

    async def _resolve_closure(self, **kwargs) -> ResolvedLfRuntimeClosure:
        try:
            with anyio.fail_after(AgentExecutionBudget().max_elapsed_ms / 1000):
                return await anyio.to_thread.run_sync(
                    partial(self._resolve_closure_in_worker, kwargs),
                    abandon_on_cancel=True,
                )
        except TimeoutError:
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_PREFLIGHT_TIMEOUT") from None

    def _resolve_closure_in_worker(self, kwargs) -> ResolvedLfRuntimeClosure:
        # Keep abandoned probes counted until their bounded driver call actually finishes.
        if not self._closure_workers.acquire(blocking=False):
            raise GovernedAnalyticsChatPrimaryError("LF_ANALYTICS_PREFLIGHT_BUSY")
        try:
            return self._closures.resolve(**kwargs)
        finally:
            self._closure_workers.release()


def _resolve_historical_citation_catalog(state, artifacts):
    if getattr(state, "execution_loop_evidence_input_ref", None) is not None:
        return artifacts.resolve(
            state.citation_catalog_ref,
            expected_kind="evidence-citation-catalog.v3",
            expected_type=EvidenceCitationCatalogV3,
        )
    return artifacts.resolve(
        state.citation_catalog_ref,
        expected_kind=CITATION_CATALOG_ARTIFACT_KIND,
        expected_type=EvidenceCitationCatalogV2,
    )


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


def _fixed_report_metric_route(
    plan: RoutePlan,
    *,
    goal,
    metric_id: str,
    analysis_start: date,
    analysis_end_exclusive: date,
) -> RoutePlan:
    labels = {
        "sales_order_count": "销售订单数",
        "sales_amount_total": "销售总额",
        "sales_actual_payable_total": "实际应付金额",
    }
    try:
        label = labels[metric_id]
    except KeyError as exc:
        raise GovernedAnalyticsChatPrimaryError("LF_SALES_REPORT_METRIC_NOT_APPROVED") from exc
    baseline = analysis_start
    current = _shift_month(analysis_end_exclusive, -1)
    effective_query = (
        f"比较{baseline.year}年{baseline.month}月和"
        f"{current.year}年{current.month}月{label}，按月趋势"
    )
    child_goal = goal.model_copy(
        update={
            "standalone_query": effective_query,
            "depends_on_goal_ids": (),
        }
    )
    query_resolution = plan.query_resolution.model_copy(update={"effective_query": effective_query})
    scope_intent = plan.scope.scope_intent.model_copy(
        update={
            "time_scope": (
                f"{analysis_start.isoformat()}/"
                f"{(analysis_end_exclusive - timedelta(days=1)).isoformat()}"
            )
        }
    )
    scope = plan.scope.model_copy(update={"scope_intent": scope_intent})
    return RoutePlan.model_validate(
        plan.model_copy(
            update={
                "query_resolution": query_resolution,
                "goals": (child_goal,),
                "scope": scope,
            }
        ).model_dump(mode="python", round_trip=True)
    )


def _same_source_closure(
    left: ResolvedLfRuntimeClosure,
    right: ResolvedLfRuntimeClosure,
) -> bool:
    """Compare shared controls while allowing each node its own query id."""

    return (
        left.source_id == right.source_id
        and left.data_profile == right.data_profile
        and left.source_binding == right.source_binding
        and left.data_quality_gate == right.data_quality_gate
        and left.schema_fingerprint == right.schema_fingerprint
        and left.provider_data_version == right.provider_data_version
        and left.row_policy_refs == right.row_policy_refs
        and left.field_policy_refs == right.field_policy_refs
    )


def _runtime_lineage(query_envelope, grant, closure) -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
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


def _execution_request_ref(
    *,
    query_envelope: QueryEnvelope,
    context_packet: ContextPacket,
    route_plan: RoutePlan,
    grant,
) -> RequestRef:
    route_request_ref = route_plan.request_ref
    return RequestRef(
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


def _answer_with_report_artifact(**kwargs) -> AnswerViewModelV2:
    return build_report_answer_view(**kwargs, error_type=GovernedAnalyticsChatPrimaryError)


def _query_envelope_ref(envelope: QueryEnvelope) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=envelope.request_context.request_id,
        artifact_schema_version=envelope.schema_version,
        revision=1,
        artifact_hash=canonical_sha256(envelope),
    )


def _route_plan_ref(plan: RoutePlan) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=plan.route_plan_id,
        artifact_schema_version=plan.schema_version,
        revision=plan.revision,
        artifact_hash=canonical_sha256(plan),
    )


__all__ = [
    "GovernedAnalyticsChatPrimary",
    "GovernedAnalyticsChatPrimaryError",
    "request_catalog_for_execution_input",
]
