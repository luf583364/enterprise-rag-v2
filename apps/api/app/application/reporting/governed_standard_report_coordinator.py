"""One application coordinator for on-demand and scheduled standard reports."""

from __future__ import annotations

from dataclasses import dataclass
import asyncio
from datetime import UTC, datetime, time, timedelta
import hashlib
from typing import Callable
from threading import RLock
from zoneinfo import ZoneInfo

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.analysis.governed_sales_analysis import GovernedAggregateAnalysisCoordinator
from app.application.delivery.governed_sales_delivery import (
    GovernedStandardDeliveryCoordinator,
    ReportDeliveryObserverV1,
    build_report_answer_view,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    context_packet_artifact_revision,
)
from app.application.evidence.governed_sales_evidence_pipeline import (
    GovernedStandardEvidenceResult,
    build_governed_standard_sales_evidence_pipelines,
)
from app.application.evidence.governed_logistics_evidence_pipeline import (
    build_governed_standard_logistics_evidence_pipelines,
)
from app.application.access.historical_analysis_access import HistoricalAnalysisRecorder
from app.application.data_services.lf_runtime_closure import (
    ExactLfRuntimeClosureProvider,
    ResolvedLfRuntimeClosure,
)
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntimeV2,
)
from app.application.reporting.report_request_resolver import ReportRequestResolver
from app.application.reporting.report_service import ReportService
from app.application.delivery.report_snapshot_v4_projection import (
    REPORT_RENDERER_VERSION,
    ReportSnapshotV4RenderModelBuilder,
    build_report_presentation_v4,
)
from app.application.execution.standard_sales_report_plan_compiler import (
    ReportMetricCompilationSource,
    compile_standard_sales_report_plan,
)
from app.application.execution.standard_logistics_report_plan_compiler import (
    LOGISTICS_STANDARD_REPORT_QUERY_IDS,
    compile_standard_logistics_report_plan,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_output import merge_analysis_limitations
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.delivery_v2 import DeliveryPlanV2
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.governed_analytics_policy import (
    ResolvedGovernedAnalyticsPoliciesV1,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.planning import MAX_EXECUTION_CALLS
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.dimension_registry import governed_dimension_by_id
from app.domain.analytics.metric_registry import (
    P0_TIME_ROLE_DEFINITIONS_V1,
    lf_governed_metric_by_id,
    governed_status_policy_by_id,
)
from app.domain.db.catalog import (
    LF_ACCEPTANCE_EXECUTION_RESULT_MAP,
    QueryCatalog,
    build_lf_request_analytics_catalog,
    lf_acceptance_execution_shape,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveV2,
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.report_period_policy import ReportPeriodPolicy, ReportPeriodPolicyResult
from app.domain.reporting.request_plan_v1 import ReportRequestPlanV1, StandardReportRequestV1
from app.domain.reporting.request_plan_v2 import StandardReportRequestV2, period_policy_v2
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    EffectiveReportSettingsV4,
    ReportSnapshotRequestAssociationV1,
    ReportSnapshotV4,
    ReportingComparisonWindowV4,
    ReportingPeriodV4,
    ReportingWindowV4,
)
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.persistence.sqlite_report_schedule_store import (
    SqliteReportScheduleStore,
)

_SALES_QUERY_IDS = (
    "sales_order_count_by_month",
    "sales_amount_total_by_month",
    "sales_actual_payable_by_month",
)
REPORT_ARTIFACT_RENDER_TIMEOUT_SECONDS = 45


class GovernedStandardReportError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class GovernedStandardReportArtifactFailure(GovernedStandardReportError):
    """A verified answer remains deliverable when local artifact rendering fails."""

    def __init__(self, view_model: AnswerViewModelV2) -> None:
        self.view_model = view_model
        super().__init__("STANDARD_REPORT_ARTIFACT_RENDER_FAILED")


@dataclass(frozen=True, slots=True)
class GovernedStandardReportRuntimeInput:
    query_envelope: QueryEnvelope
    context_packet: ContextPacket
    route_plan: RoutePlan


@dataclass(frozen=True, slots=True)
class GovernedStandardReportResult:
    answer_view: AnswerViewModelV2
    primary_analysis_output: AnalysisOutputEnvelopeV2
    report_snapshot: ReportSnapshotV4
    canonical_html_sha256: str
    report_request_plan: ReportRequestPlanV1
    primary_delivery_plan: DeliveryPlanV2
    evidence: GovernedStandardEvidenceResult
    request_association: ReportSnapshotRequestAssociationV1


class GovernedStandardReportCoordinator:
    """Run the existing Execution, Evidence, Analysis, Delivery and persistence chain."""

    def __init__(
        self,
        *,
        orchestration: OrchestrationRuntimeV2,
        closure_provider: ExactLfRuntimeClosureProvider,
        analysis_coordinator: GovernedAggregateAnalysisCoordinator,
        delivery_coordinator: GovernedStandardDeliveryCoordinator,
        report_service: ReportService,
        audit_store: SqliteReportScheduleStore,
        organization_id: str,
        render_model_builder: ReportSnapshotV4RenderModelBuilder | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        analysis_budget: AnalysisBudget | None = None,
        clock: Callable[[], datetime] | None = None,
        governed_logistics_reports_v1_enabled: bool = False,
        sales_report_interaction_v1_enabled: bool = False,
        historical_analysis_recorder: HistoricalAnalysisRecorder | None = None,
    ) -> None:
        self._orchestration = orchestration
        self._closures = closure_provider
        self._analysis = analysis_coordinator
        self._delivery = delivery_coordinator
        self._reports = report_service
        self._audit_store = audit_store
        self._organization_id = organization_id
        self._projector = render_model_builder or ReportSnapshotV4RenderModelBuilder()
        self._html = html_renderer or HtmlReportRenderer()
        self._budget = analysis_budget or AnalysisBudget(
            # Standard Evidence admits exactly one observation per bounded execution node.
            max_claims=MAX_EXECUTION_CALLS,
            max_comparison_cells=128,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._logistics_enabled = governed_logistics_reports_v1_enabled
        self._sales_interaction_enabled = sales_report_interaction_v1_enabled
        self._historical_analysis_recorder = historical_analysis_recorder
        # shortcut: prepared Delivery stays in this process until grant expiry; persist it for restart recovery only when required.
        self._pending_artifacts: dict[
            str, tuple[ReportSnapshotV4, datetime, AnswerViewModelV2]
        ] = {}
        self._pending_artifacts_lock = RLock()

    def pending_artifact_snapshot(self, request_id: str, *, actor_id: str) -> ReportSnapshotV4:
        with self._pending_artifacts_lock:
            item = self._pending_artifacts.get(request_id)
            if (
                not self._sales_interaction_enabled
                or item is None
                or item[0].creator_provenance.actor_ref != actor_id
                or self._aware_now() >= item[1]
            ):
                raise KeyError(request_id)
            return item[0]

    async def retry_artifact(self, request_id: str, *, actor_id: str) -> ReportSnapshotV4:
        snapshot = self.pending_artifact_snapshot(request_id, actor_id=actor_id)
        cancellation = ExecutionCancellation()
        self._reports.retry_interaction_task(
            request_id, actor_id=actor_id, cancellation=cancellation
        )
        try:
            model = self._projector.restore(snapshot)
            html = await asyncio.wait_for(
                asyncio.to_thread(self._html.render_export, model, max_detail_rows=100_000),
                timeout=REPORT_ARTIFACT_RENDER_TIMEOUT_SECONDS,
            )
            _require_not_cancelled(cancellation)
            self.pending_artifact_snapshot(request_id, actor_id=actor_id)
            version = self._reports.save_snapshot_v4(
                snapshot,
                canonical_html=html,
                template_id=model.template_id,
                template_version=model.template_version,
                renderer_version=REPORT_RENDERER_VERSION,
            )
            self._reports.update_interaction_task(
                request_id, actor_id=actor_id, state="ready", analysis_ready=True
            )
            with self._pending_artifacts_lock:
                self._pending_artifacts.pop(request_id, None)
            return version.snapshot
        finally:
            self._reports.update_interaction_task(request_id, actor_id=actor_id, state="failed")

    def pending_artifact_view(self, request_id: str, *, actor_id: str) -> AnswerViewModelV2:
        with self._pending_artifacts_lock:
            self.pending_artifact_snapshot(request_id, actor_id=actor_id)
            return self._pending_artifacts[request_id][2]

    async def generate(
        self,
        *,
        runtime_input: GovernedStandardReportRuntimeInput,
        grant: AuthorizedScopeGrant,
        data_as_of: datetime | None = None,
        report_request_plan: ReportRequestPlanV1 | None = None,
        cancellation: ExecutionCancellation | None = None,
        delivery_observer: ReportDeliveryObserverV1 | None = None,
    ) -> GovernedStandardReportResult:
        plan = report_request_plan
        if self._sales_interaction_enabled and plan is None:
            plan = self._resolve_request_plan(
                runtime_input.query_envelope, runtime_input.route_plan
            )
        interaction = (
            self._sales_interaction_enabled
            and plan is not None
            and isinstance(plan.request, StandardReportRequestV2)
        )
        token = cancellation or ExecutionCancellation()
        envelope = runtime_input.query_envelope
        request_id = envelope.request_context.request_id
        if interaction:
            self._reports.start_interaction_task(
                request_id=request_id,
                actor_id=grant.actor_id,
                session_id=envelope.conversation_context.conversation_session_id,
                cancellation=token,
            )
        try:
            return await self._generate(
                runtime_input=runtime_input,
                grant=grant,
                data_as_of=data_as_of,
                report_request_plan=plan,
                cancellation=token,
                delivery_observer=delivery_observer,
            )
        except GovernedStandardReportArtifactFailure:
            raise
        except BaseException:
            if interaction:
                with self._pending_artifacts_lock:
                    self._pending_artifacts.pop(request_id, None)
            raise
        finally:
            if interaction:
                self._reports.update_interaction_task(
                    request_id, actor_id=grant.actor_id, state="failed"
                )

    async def _generate(
        self,
        *,
        runtime_input: GovernedStandardReportRuntimeInput,
        grant: AuthorizedScopeGrant,
        data_as_of: datetime | None = None,
        report_request_plan: ReportRequestPlanV1 | None = None,
        cancellation: ExecutionCancellation | None = None,
        delivery_observer: ReportDeliveryObserverV1 | None = None,
    ) -> GovernedStandardReportResult:
        envelope = runtime_input.query_envelope
        route_plan = runtime_input.route_plan
        started_at = self._aware_now()
        try:
            request_plan = report_request_plan or self._resolve_request_plan(
                envelope,
                route_plan,
            )
            request = request_plan.request
            if (
                isinstance(request, StandardReportRequestV2)
                and request.main_period.cutoff_at is not None
                and request.main_period.cutoff_at != envelope.request_context.received_at
            ):
                raise GovernedStandardReportError("STANDARD_REPORT_CUTOFF_REQUEST_MISMATCH")
            if isinstance(request, StandardReportRequestV2) and not self._sales_interaction_enabled:
                raise GovernedStandardReportError("SALES_REPORT_INTERACTION_V1_DISABLED")
            if not isinstance(request, StandardReportRequestV1):
                raise GovernedStandardReportError("STANDARD_REPORT_REQUEST_REQUIRED")
            if request.report_family_id == "logistics_standard_v1" and not self._logistics_enabled:
                raise GovernedStandardReportError("GOVERNED_LOGISTICS_REPORTS_V1_DISABLED")
        except Exception as exc:
            reason_code = (
                exc.code
                if isinstance(exc, GovernedStandardReportError)
                else "STANDARD_REPORT_REQUEST_REJECTED"
            )
            self._append_audit(
                envelope=envelope,
                actor_id=grant.actor_id,
                action="request_refused",
                resource_type="report_request",
                resource_id=envelope.request_context.request_id,
                resource_revision=1,
                outcome="refused",
                reason_code=reason_code,
                occurred_at=started_at,
            )
            raise
        self._append_audit(
            envelope=envelope,
            actor_id=grant.actor_id,
            action="request_resolved",
            resource_type="report_request_plan",
            resource_id=request_plan.report_request_plan_id,
            resource_revision=1,
            outcome="succeeded",
            reason_code="STANDARD_REPORT_REQUEST_RESOLVED",
            occurred_at=started_at,
            details={"report_family_id": request.report_family_id},
        )
        query_ids = (
            LOGISTICS_STANDARD_REPORT_QUERY_IDS
            if request.report_family_id == "logistics_standard_v1"
            else _SALES_QUERY_IDS
        )
        family_slug = request.report_family_id.removesuffix("_standard_v1")
        period = _period_policy(request, as_of=envelope.request_context.received_at)
        closures = tuple(
            self._closures.resolve(
                query_id=query_id,
                scope_grant=grant,
                request_id=envelope.request_context.request_id,
                now=started_at,
            )
            for query_id in query_ids
        )
        if any(not _same_source_closure(closures[0], item) for item in closures[1:]):
            raise GovernedStandardReportError("STANDARD_REPORT_SOURCE_CLOSURE_MISMATCH")
        runtime_lineage = _runtime_lineage(envelope, grant, closures[0])
        metric_sources, catalog = _metric_sources(
            request_plan=request_plan,
            closures=closures,
            grant=grant,
            query_ids=query_ids,
        )
        compile_report = (
            compile_standard_logistics_report_plan
            if request.report_family_id == "logistics_standard_v1"
            else compile_standard_sales_report_plan
        )
        compilation = compile_report(
            report_request_plan=request_plan,
            period_policy=period,
            catalog=catalog,
            metric_sources=metric_sources,
            grant=grant,
            runtime_lineage=runtime_lineage,
            row_policy_refs=closures[0].row_policy_refs,
            field_policy_refs=closures[0].field_policy_refs,
        )
        request_ref = _execution_request_ref(runtime_input, grant)
        first_input = compilation.inputs[0]
        binding = bind_execution_plan_v2(
            compilation.plan,
            binding_id=f"execution-binding:standard-report:{canonical_sha256(compilation.plan)[:24]}",
            grant=grant,
            request_ref=request_ref,
            runtime_ref=runtime_lineage,
            query_spec=first_input.query_spec,
            data_profiles=(closures[0].data_profile,),
            source_bindings=(closures[0].source_binding,),
            row_policies=closures[0].row_policy_refs,
            field_policies=closures[0].field_policy_refs,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
        )
        control = build_execution_control_context_v2(
            compilation.plan,
            context_id=f"execution-control:standard-report:{canonical_sha256(binding)[:24]}",
            binding=binding,
            grant=grant,
            query_spec=first_input.query_spec,
            data_profiles=(closures[0].data_profile,),
            source_bindings=(closures[0].source_binding,),
            row_policies=closures[0].row_policy_refs,
            field_policies=closures[0].field_policy_refs,
            validated_at=started_at,
        )
        context = ToolExecutionContextV2(
            control=control,
            effective_query=route_plan.query_resolution.effective_query,
            source_ids=(closures[0].source_id,),
            entity_refs=tuple(sorted(grant.authorized_entity_ids)),
            period_start=period.primary_window.start_at.date(),
            period_end=(period.primary_window.end_at_exclusive - timedelta(microseconds=1)).date(),
        )
        cancellation = cancellation or ExecutionCancellation()
        _require_not_cancelled(cancellation)
        interaction = isinstance(request, StandardReportRequestV2)
        self._append_audit(
            envelope=envelope,
            actor_id=grant.actor_id,
            action="execution_submitted",
            resource_type="execution_plan_v2",
            resource_id=compilation.plan.execution_id,
            resource_revision=compilation.plan.revision,
            outcome="submitted",
            reason_code="STANDARD_REPORT_EXECUTION_SUBMITTED",
            occurred_at=started_at,
        )
        try:
            try:
                batch = await self._orchestration.execute_v2(
                    compilation.plan,
                    context,
                    ExecutionRunOptions(
                        idempotency_key=(
                            f"standard-{family_slug}-report:{request_ref.request_id}:"
                            f"{request_plan.plan_hash[:20]}"
                        ),
                        expected_plan_revision=compilation.plan.revision,
                    ),
                    compilation.node_inputs,
                    runtime_lineage,
                    cancellation=cancellation,
                )
            except Exception as exc:
                self._append_audit(
                    envelope=envelope,
                    actor_id=grant.actor_id,
                    action="execution_failed",
                    resource_type="execution_plan_v2",
                    resource_id=compilation.plan.execution_id,
                    resource_revision=compilation.plan.revision,
                    outcome="failed",
                    reason_code=getattr(exc, "code", type(exc).__name__).upper()[:128],
                    occurred_at=self._aware_now(),
                )
                raise
            _require_not_cancelled(cancellation)
            self._append_audit(
                envelope=envelope,
                actor_id=grant.actor_id,
                action="execution_completed",
                resource_type="execution_plan_v2",
                resource_id=compilation.plan.execution_id,
                resource_revision=compilation.plan.revision,
                outcome="succeeded",
                reason_code="STANDARD_REPORT_EXECUTION_COMPLETED",
                occurred_at=max(self._aware_now(), batch.completed_at),
            )
            coordinated_at = max(self._aware_now(), batch.completed_at)
            _require_not_cancelled(cancellation)
            build_evidence = (
                build_governed_standard_logistics_evidence_pipelines
                if request.report_family_id == "logistics_standard_v1"
                else build_governed_standard_sales_evidence_pipelines
            )
            evidence = build_evidence(
                pipeline_id=f"standard-{family_slug}-report:{request_ref.request_id}",
                execution_batch=batch,
                execution_inputs=compilation.inputs,
                execution_plan=compilation.plan,
                analysis_budget=self._budget,
                coordinated_at=coordinated_at,
            )
            outputs = tuple(
                self._analysis.analyze(item.analysis_input, produced_at=coordinated_at)
                for item in evidence.metric_results
            )
            emitted_metrics = {
                item.analysis_input.directive.metric_refs[0].metric_id
                for item in evidence.metric_results
            }
            metric_sources = tuple(
                source
                for source in metric_sources
                if source.directive.metric_refs[0].metric_id in emitted_metrics
            )
            _require_not_cancelled(cancellation)
            delivered = []
            for output, source, pipeline in zip(
                outputs, metric_sources, evidence.metric_results, strict=True
            ):
                delivery_request = DeliveryRequestV1(
                    delivery_request_id=(
                        f"delivery-request:standard-report:{request_ref.request_id}:"
                        f"{source.query_id}"
                    ),
                    request_ref=request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale=request.locale,
                    timezone=request.timezone,
                    requested_at=coordinated_at,
                )
                result, answer, base_snapshot = self._delivery.deliver(
                    output,
                    delivery_request=delivery_request,
                    citation_catalog=pipeline.citation_catalog,
                    analysis_directive=source.directive,
                    frozen_at=coordinated_at,
                )
                if result.plan is None or answer is None or base_snapshot is None:
                    raise GovernedStandardReportError("STANDARD_REPORT_DELIVERY_NOT_READY")
                delivered.append((result.plan, answer, base_snapshot))
                _require_not_cancelled(cancellation)
            plans = tuple(item[0] for item in delivered)
            answers = tuple(item[1] for item in delivered)
            frozen_at = max(self._aware_now(), coordinated_at)
            reporting_period = _reporting_period(request, period)
            metric_refs = tuple(source.directive.metric_refs[0] for source in metric_sources)
            dimension_refs = tuple(
                dict.fromkeys(
                    ref for source in metric_sources for ref in source.directive.dimension_refs
                )
            )
            catalogs = tuple(item.citation_catalog for item in evidence.metric_results)
            if self._historical_analysis_recorder is not None:
                for output, catalog, plan in zip(outputs, catalogs, plans, strict=True):
                    self._historical_analysis_recorder.record(
                        query_envelope=envelope,
                        analysis_output=output,
                        citation_catalog=catalog,
                        delivery_plan=plan,
                        stored_at=frozen_at,
                    )
            presentation = build_report_presentation_v4(
                reporting_period=reporting_period,
                metric_definition_versions=metric_refs,
                dimension_definition_versions=dimension_refs,
                analysis_outputs=outputs,
                citation_catalogs=catalogs,
                delivery_plans=plans,
            )
            limitations = _unique_limitations(outputs)
            snapshot = ReportSnapshotV4.freeze(
                report_snapshot_id=(
                    f"report-snapshot:standard-{family_slug}:{request_ref.request_id}:"
                    f"{request.main_period.period_type}:{request.main_period.period_start}"
                ),
                report_family=request.report_family_id,
                report_profile_ref=request.report_profile_ref,
                reporting_period=reporting_period,
                effective_settings=EffectiveReportSettingsV4(
                    locale=request.locale,
                    timezone=request.timezone,
                    currency="XXX" if isinstance(request, StandardReportRequestV2) else "CNY",
                ),
                quality="limited"
                if any(item.outcome == "deliverable_with_limitations" for item in outputs)
                else "complete",
                presentation_snapshot=presentation,
                creator_provenance=CreatorProvenanceV3(
                    actor_ref=grant.actor_id,
                    role_id=grant.role,
                    role_version="identity-role.v1",
                    authorization_ref=grant.to_execution_ref(),
                    created_at=frozen_at,
                ),
                request_ref=request_ref,
                runtime_ref=runtime_lineage,
                analysis_output_refs=tuple(item.to_ref() for item in outputs),
                verified_analysis_snapshot_refs=tuple(
                    item.verified_snapshot_ref for item in outputs
                ),
                citation_catalog_refs=tuple(item.to_ref() for item in catalogs),
                delivery_plan_refs=tuple(item.to_ref() for item in plans),
                metric_definition_versions=metric_refs,
                dimension_definition_versions=dimension_refs,
                data_profile_refs=runtime_lineage.runtime_data_profile_refs,
                source_binding_versions=runtime_lineage.source_binding_versions,
                limitations=limitations,
                data_as_of=data_as_of or closures[0].data_profile.data_as_of,
                frozen_at=frozen_at,
            )
            _require_not_cancelled(cancellation)
            render_model = self._projector.build(
                snapshot,
                analysis_outputs=outputs,
                citation_catalogs=catalogs,
                delivery_plans=plans,
            )
            if interaction:
                self._reports.update_interaction_task(
                    request_ref.request_id,
                    actor_id=grant.actor_id,
                    state="rendering",
                    analysis_ready=True,
                )
                pending_view = build_report_answer_view(
                    answer=answers[0],
                    delivery_plan=plans[0],
                    analysis_output=outputs[0],
                    citation_catalog=catalogs[0],
                    report=snapshot,
                    artifact_status="pending",
                    report_only=isinstance(request, StandardReportRequestV2)
                    and request.deliverable_spec.response_mode == "report_only",
                )
                with self._pending_artifacts_lock:
                    self._pending_artifacts = {
                        key: value
                        for key, value in self._pending_artifacts.items()
                        if self._aware_now() < value[1]
                    }
                    if len(self._pending_artifacts) >= 8:
                        self._pending_artifacts.pop(next(iter(self._pending_artifacts)))
                    self._pending_artifacts[request_ref.request_id] = (
                        snapshot,
                        grant.expires_at,
                        pending_view,
                    )
                if delivery_observer is not None:
                    delivery_observer.publish(pending_view)
            try:
                html = await asyncio.wait_for(
                    asyncio.to_thread(
                        self._html.render_export, render_model, max_detail_rows=100_000
                    ),
                    timeout=REPORT_ARTIFACT_RENDER_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                if not isinstance(request, StandardReportRequestV2):
                    raise
                _require_not_cancelled(cancellation)
                self._append_audit(
                    envelope=envelope,
                    actor_id=grant.actor_id,
                    action="artifact_render_failed",
                    resource_type="report_snapshot_v4",
                    resource_id=snapshot.report_snapshot_id,
                    resource_revision=1,
                    outcome="failed",
                    reason_code="STANDARD_REPORT_ARTIFACT_RENDER_FAILED",
                    occurred_at=self._aware_now(),
                )
                failed_view = build_report_answer_view(
                    answer=answers[0],
                    delivery_plan=plans[0],
                    analysis_output=outputs[0],
                    citation_catalog=catalogs[0],
                    report=snapshot,
                    artifact_status="failed",
                    report_only=request.deliverable_spec.response_mode == "report_only",
                )
                with self._pending_artifacts_lock:
                    self._pending_artifacts[request_ref.request_id] = (
                        snapshot,
                        grant.expires_at,
                        failed_view,
                    )
                raise GovernedStandardReportArtifactFailure(failed_view) from exc
            _require_not_cancelled(cancellation)
            version = self._reports.save_snapshot_v4(
                snapshot,
                canonical_html=html,
                template_id=render_model.template_id,
                template_version=render_model.template_version,
                renderer_version=REPORT_RENDERER_VERSION,
            )
            stored = version.snapshot
            request_association = version.request_association
            if (
                request_association.request_id != request_ref.request_id
                or request_association.actor_id != request_ref.actor_id
                or request_association.report_snapshot_ref != stored.to_ref()
            ):
                raise GovernedStandardReportError("STANDARD_REPORT_REQUEST_ASSOCIATION_MISMATCH")
            snapshot_action = (
                "snapshot_reused"
                if version.reused
                else "snapshot_superseded"
                if stored.supersedes is not None
                else "snapshot_created"
            )
            self._append_audit(
                envelope=envelope,
                actor_id=grant.actor_id,
                action=snapshot_action,
                resource_type="report_snapshot_v4",
                resource_id=stored.report_snapshot_id,
                resource_revision=stored.revision,
                outcome="succeeded",
                reason_code=snapshot_action.upper(),
                occurred_at=frozen_at,
                details={"content_hash": stored.content_hash},
            )
            durable_html = self._reports.get_snapshot_v4_canonical_html(
                stored.report_snapshot_id,
                revision=stored.revision,
                actor_id=stored.creator_provenance.actor_ref,
            )
            if interaction:
                self._reports.update_interaction_task(
                    request_ref.request_id,
                    actor_id=grant.actor_id,
                    state="ready",
                    analysis_ready=True,
                )
                with self._pending_artifacts_lock:
                    self._pending_artifacts.pop(request_ref.request_id, None)
            return GovernedStandardReportResult(
                answer_view=answers[0],
                primary_analysis_output=outputs[0],
                report_snapshot=stored,
                canonical_html_sha256=hashlib.sha256(durable_html).hexdigest(),
                report_request_plan=request_plan,
                primary_delivery_plan=plans[0],
                evidence=evidence,
                request_association=request_association,
            )
        finally:
            self._orchestration.release(request_ref.agent_run_id)

    def _append_audit(
        self,
        *,
        envelope: QueryEnvelope,
        actor_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        resource_revision: int | None,
        outcome: str,
        reason_code: str,
        occurred_at: datetime,
        details: dict[str, object] | None = None,
    ) -> None:
        self._audit_store.append_audit(
            organization_id=self._organization_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            resource_revision=resource_revision,
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            outcome=outcome,
            reason_code=reason_code,
            occurred_at=occurred_at,
            details=details,
        )

    def _resolve_request_plan(
        self, envelope: QueryEnvelope, route_plan: RoutePlan
    ) -> ReportRequestPlanV1:
        resolution = ReportRequestResolver(
            logistics_reports_enabled=self._logistics_enabled,
            sales_interaction_enabled=self._sales_interaction_enabled,
        ).resolve(
            envelope=envelope,
            context_query=route_plan.query_resolution.effective_query
            if self._sales_interaction_enabled
            else None,
        )
        report_goals = tuple(
            goal for goal in route_plan.goals if goal.goal_type == "delivery.report_request"
        )
        if resolution.status != "resolved" or len(report_goals) != 1:
            raise GovernedStandardReportError("STANDARD_REPORT_REQUEST_NOT_RESOLVED")
        return resolution.build_plan(
            query_envelope_ref=_query_envelope_ref(envelope),
            route_plan_ref=_route_plan_ref(route_plan),
            report_goal_id=report_goals[0].goal_id,
        )

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedStandardReportError("STANDARD_REPORT_CLOCK_INVALID")
        return value


def _period_policy(
    request: StandardReportRequestV1, *, as_of: datetime
) -> ReportPeriodPolicyResult:
    if isinstance(request, StandardReportRequestV2):
        return period_policy_v2(request)
    effective_as_of = as_of
    if request.period_mode == "completed":
        effective_as_of = datetime.combine(
            request.main_period.natural_period_end + timedelta(days=1),
            time.min,
            tzinfo=ZoneInfo(request.timezone),
        )
    return ReportPeriodPolicy().resolve(
        granularity=request.main_period.period_type,
        period_mode=request.period_mode,
        as_of=effective_as_of,
        timezone=request.timezone,
        exact_date=request.main_period.period_start if request.period_mode == "exact" else None,
    )


def _metric_sources(*, request_plan, closures, grant, query_ids):
    catalogs = tuple(
        build_lf_request_analytics_catalog(
            query_id=query_id,
            profile=closure.data_profile,
            data_quality_gate=closure.data_quality_gate,
            grant=grant,
        )
        for query_id, closure in zip(query_ids, closures, strict=True)
    )
    catalog = QueryCatalog(
        [],
        analytics_items=tuple(
            item.resolve_analytics(query_id)
            for item, query_id in zip(catalogs, query_ids, strict=True)
        ),
        analytics_sql_templates={
            query_id: lf_acceptance_execution_shape(query_id)[0] for query_id in query_ids
        },
        analytics_execution_db_slots={
            query_id: lf_acceptance_execution_shape(query_id)[1] for query_id in query_ids
        },
        analytics_execution_result_maps={
            query_id: LF_ACCEPTANCE_EXECUTION_RESULT_MAP for query_id in query_ids
        },
    )
    sources = []
    for query_id, closure in zip(query_ids, closures, strict=True):
        item = catalog.resolve_analytics(query_id)
        metric = lf_governed_metric_by_id(item.metric_ids[0])
        dimension = governed_dimension_by_id(item.dimension_ids[0])
        time_role = next(
            value
            for value in P0_TIME_ROLE_DEFINITIONS_V1
            if value.time_role_id == item.time_role_id
        )
        statuses = tuple(
            governed_status_policy_by_id(value.rsplit(".", 1)[0])
            for value in item.status_policy_refs
        )
        directive = AnalysisDirectiveV2(
            directive_id=f"directive:standard-report:{request_plan.plan_hash[:20]}:{query_id}",
            analysis_kind="descriptive_analysis",
            resolved_query=(
                f"governed {request_plan.request.report_family_id} report metric {query_id}"
            ),
            goal_refs=(request_plan.report_goal_id,),
            subject_refs=(
                "logistics_shipment"
                if request_plan.request.report_family_id == "logistics_standard_v1"
                else "sales_order",
            ),
            metric_refs=(
                MetricRefV2(
                    metric_id=metric.metric_id, definition_version=metric.definition_version
                ),
            ),
            dimension_refs=(
                DimensionRefV2(
                    dimension_id=dimension.dimension_id,
                    definition_version=dimension.definition_version,
                ),
            ),
            time_role_ref=TimeRoleRefV2(
                time_role_id=time_role.time_role_id, definition_version=time_role.definition_version
            ),
            filter_policy_refs=tuple(
                StatusPolicyRefV1(
                    status_policy_id=value.status_policy_id,
                    definition_version=value.definition_version,
                )
                for value in statuses
            ),
            semantic_registry_version="analytics-registry.v1",
            requested_output_shapes=("answer", "report"),
        )
        policies = ResolvedGovernedAnalyticsPoliciesV1(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            source_ids=(closure.source_id,),
            entity_ids=tuple(sorted(grant.authorized_entity_ids)),
            metric_ids=item.metric_ids,
            dimension_ids=item.dimension_ids,
            row_policy_refs=closure.row_policy_refs,
            field_policy_refs=closure.field_policy_refs,
        )
        sources.append(
            ReportMetricCompilationSource(
                query_id=query_id,
                closure=closure,
                directive=directive,
                resolved_policies=policies,
            )
        )
    return tuple(sources), catalog


def _reporting_period(
    request: StandardReportRequestV1, policy: ReportPeriodPolicyResult
) -> ReportingPeriodV4:
    if isinstance(request, StandardReportRequestV2):
        return ReportingPeriodV4(
            granularity=request.main_period.granularity,
            period_mode="exact",
            period_label=f"{request.main_period.period_start} 至 {request.main_period.period_end}",
            timezone=request.timezone,
            primary_window=ReportingWindowV4(**policy.primary_window.model_dump()),
            comparison_windows=()
            if request.main_period.comparison == "none" or policy.comparison_window is None
            else (
                ReportingComparisonWindowV4(
                    comparison_id="selected-comparison",
                    comparison_kind="year_over_year"
                    if request.main_period.comparison == "year_over_year"
                    else "previous_period",
                    window=ReportingWindowV4(**policy.comparison_window.model_dump()),
                ),
            ),
        )
    labels = {"day": "%Y-%m-%d", "week": "%Y-%m-%d", "month": "%Y-%m"}
    return ReportingPeriodV4(
        granularity=request.main_period.period_type,
        period_mode=request.period_mode,
        period_label=policy.primary_window.start_at.strftime(
            labels[request.main_period.period_type]
        ),
        timezone=request.timezone,
        primary_window=ReportingWindowV4(**policy.primary_window.model_dump()),
        comparison_windows=(
            ReportingComparisonWindowV4(
                comparison_id="previous-period",
                comparison_kind="previous_period",
                window=ReportingWindowV4(**policy.comparison_window.model_dump()),
            ),
        ),
    )


def _unique_limitations(outputs):
    try:
        return merge_analysis_limitations(item for output in outputs for item in output.limitations)
    except ValueError as exc:
        raise GovernedStandardReportError("STANDARD_REPORT_LIMITATION_CLOSURE_CONFLICT") from exc


def _execution_request_ref(runtime_input: GovernedStandardReportRuntimeInput, grant) -> RequestRef:
    envelope = runtime_input.query_envelope
    route_ref = runtime_input.route_plan.request_ref
    return RequestRef(
        request_id=route_ref.request_id,
        trace_id=route_ref.trace_id,
        agent_run_id=runtime_input.context_packet.envelope.agent_run_id,
        actor_id=envelope.actor_context.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=route_ref.query_envelope_hash,
        context_packet_id=route_ref.context_packet_id,
        context_packet_revision=context_packet_artifact_revision(route_ref.context_packet_revision),
    )


def _runtime_lineage(envelope, grant, closure) -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id=envelope.runtime_snapshot.release_id,
        runtime_data_profile_refs=(closure.data_profile.to_ref(),),
        capability_registry_version=grant.capability_registry_version,
        source_binding_versions=(closure.source_binding.binding_version,),
        policy_snapshot_version="policy-snapshot.sha256:"
        + canonical_sha256(
            {
                "row_policy_refs": tuple(sorted(grant.row_policy_refs)),
                "field_policy_refs": tuple(sorted(grant.field_policy_refs)),
            }
        ),
    )


def _require_not_cancelled(cancellation: ExecutionCancellation) -> None:
    if cancellation.is_cancelled:
        raise GovernedStandardReportError(cancellation.reason_code or "EXECUTION_CANCELLED")


def _same_source_closure(left: ResolvedLfRuntimeClosure, right: ResolvedLfRuntimeClosure) -> bool:
    return (
        left.source_id == right.source_id
        and left.data_profile == right.data_profile
        and left.source_binding == right.source_binding
        and left.data_quality_gate == right.data_quality_gate
        and left.schema_fingerprint == right.schema_fingerprint
        and left.row_policy_refs == right.row_policy_refs
        and left.field_policy_refs == right.field_policy_refs
    )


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
    "GovernedStandardReportCoordinator",
    "GovernedStandardReportError",
    "GovernedStandardReportResult",
    "GovernedStandardReportRuntimeInput",
]
