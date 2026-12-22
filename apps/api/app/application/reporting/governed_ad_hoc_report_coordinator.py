"""Delivery-only AnalysisOutput -> ReportSnapshotV4 conversion."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Callable, Literal
from zoneinfo import ZoneInfo

from app.application.orchestration.governed_sales_artifact_codecs import (
    context_packet_artifact_revision,
)
from app.application.access.current_historical_analysis_scope import historical_sales_query_rule_ids
from app.application.delivery.governed_sales_delivery import project_governed_answer_blocks_v2
from app.application.reporting.report_service import ReportService
from app.application.delivery.report_snapshot_v4_projection import (
    REPORT_RENDERER_VERSION,
    ReportSnapshotV4RenderModelBuilder,
    build_report_presentation_v4,
)
from app.application.execution.standard_sales_report_plan_compiler import (
    compile_ad_hoc_report_no_execution,
)
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelopeV2
from app.domain.query_routing.route_plan import RoutePlanV2
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV2
from app.domain.reporting.historical_analysis import HistoricalAnalysisArtifactV1
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    AdHocReportRequestV1,
    ReportRequestPlanV1,
)
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot_v4 import (
    EffectiveReportSettingsV4,
    ReportSnapshotV4,
    ReportingPeriodV4,
    ReportingWindowV4,
)
from app.infrastructure.persistence.sqlite_historical_analysis_store import (
    SqliteHistoricalAnalysisStore,
)
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer


class GovernedAdHocReportError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class GovernedAdHocReportResult:
    answer_view: AnswerViewModelV2
    report_snapshot: ReportSnapshotV4
    report_request_plan: ReportRequestPlanV1
    historical_artifact: HistoricalAnalysisArtifactV1


class GovernedAdHocReportCoordinator:
    def __init__(
        self,
        *,
        organization_id: str,
        historical_store: SqliteHistoricalAnalysisStore,
        report_service: ReportService,
        render_model_builder: ReportSnapshotV4RenderModelBuilder | None = None,
        html_renderer: HtmlReportRenderer | None = None,
        clock: Callable[[], datetime] | None = None,
        query_access_guard: Callable[[QueryEnvelopeV2, tuple[str, ...]], None] | None = None,
    ) -> None:
        self._organization_id = organization_id
        self._historical = historical_store
        self._reports = report_service
        self._projector = render_model_builder or ReportSnapshotV4RenderModelBuilder()
        self._html = html_renderer or HtmlReportRenderer()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._query_access_guard = query_access_guard

    def attach_query_access_guard(self, guard) -> None:
        self._query_access_guard = guard

    def generate(
        self,
        *,
        query_envelope: QueryEnvelopeV2,
        context_packet: ContextPacket,
        route_plan: RoutePlanV2,
        grant: AuthorizedScopeGrantV2,
    ) -> GovernedAdHocReportResult:
        now = self._aware_now()
        if not grant.issued_at <= now < grant.expires_at:
            raise GovernedAdHocReportError("AD_HOC_SCOPE_GRANT_EXPIRED")
        artifact = self._historical.get_exact(
            organization_id=self._organization_id,
            owner_actor_id=query_envelope.actor_context.actor_id,
            analysis_output_ref=query_envelope.requested_analysis_output_ref,
        )
        if artifact is None:
            raise GovernedAdHocReportError("AD_HOC_ANALYSIS_OUTPUT_UNAVAILABLE")
        try:
            rule_ids = (
                historical_sales_query_rule_ids(artifact, include_logistics=True)
                if self._query_access_guard is not None
                else ()
            )
        except ValueError:
            raise GovernedAdHocReportError("AD_HOC_SALES_RULE_SCOPE_UNAVAILABLE") from None
        if rule_ids:
            self._query_access_guard(query_envelope, rule_ids)
        output = artifact.analysis_output
        catalog = artifact.citation_catalog
        plan = artifact.delivery_plan
        resolution = _request_plan(query_envelope, route_plan, grant)
        handoff = compile_ad_hoc_report_no_execution(
            report_request_plan=resolution,
            grant=grant,
        )
        if handoff.disposition != "no_execution":
            raise GovernedAdHocReportError("AD_HOC_EXECUTION_HANDOFF_INVALID")
        if plan.locale != query_envelope.query_input.locale:
            raise GovernedAdHocReportError("AD_HOC_LOCALE_MISMATCH")
        if plan.timezone != query_envelope.query_input.timezone:
            raise GovernedAdHocReportError("AD_HOC_TIMEZONE_MISMATCH")
        reporting_period = _reporting_period(artifact, timezone=plan.timezone)
        snapshot = output.verified_snapshot
        assert snapshot is not None
        directive = snapshot.analysis_input.directive
        metric_refs = directive.metric_refs
        dimension_refs = directive.dimension_refs
        presentation = build_report_presentation_v4(
            reporting_period=reporting_period,
            metric_definition_versions=metric_refs,
            dimension_definition_versions=dimension_refs,
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        )
        current_request_ref = _request_ref(
            query_envelope=query_envelope,
            context_packet=context_packet,
            route_plan=route_plan,
            grant=grant,
        )
        profile_payload = {
            "family": "ad_hoc",
            "analysis_output_ref": output.to_ref().model_dump(mode="json"),
            "revision": 1,
        }
        frozen = ReportSnapshotV4.freeze(
            report_snapshot_id=(
                f"report-snapshot:ad-hoc:{query_envelope.request_context.request_id}:"
                f"{output.content_hash[:20]}"
            ),
            report_family="ad_hoc",
            report_profile_ref=VersionedArtifactRefV1(
                artifact_id="report-profile:ad-hoc:v1",
                artifact_schema_version=REPORT_PROFILE_V1_SCHEMA_VERSION,
                revision=1,
                artifact_hash=canonical_sha256(profile_payload),
            ),
            reporting_period=reporting_period,
            effective_settings=EffectiveReportSettingsV4(
                locale=plan.locale,
                timezone=plan.timezone,
                currency="CNY",
            ),
            quality=("limited" if output.outcome == "deliverable_with_limitations" else "complete"),
            presentation_snapshot=presentation,
            creator_provenance=CreatorProvenanceV3(
                actor_ref=grant.actor_id,
                role_id=grant.role,
                role_version="identity-role.v1",
                authorization_ref=grant.to_execution_ref(),
                created_at=now,
            ),
            request_ref=current_request_ref,
            runtime_ref=output.runtime_ref,
            analysis_output_refs=(output.to_ref(),),
            verified_analysis_snapshot_refs=(output.verified_snapshot_ref,),
            citation_catalog_refs=(catalog.to_ref(),),
            delivery_plan_refs=(plan.to_ref(),),
            metric_definition_versions=metric_refs,
            dimension_definition_versions=dimension_refs,
            data_profile_refs=output.runtime_ref.runtime_data_profile_refs,
            source_binding_versions=output.runtime_ref.source_binding_versions,
            limitations=output.limitations,
            data_as_of=output.data_as_of,
            frozen_at=now,
        )
        render_model = self._projector.build(
            frozen,
            analysis_outputs=(output,),
            citation_catalogs=(catalog,),
            delivery_plans=(plan,),
        )
        html = self._html.render_export(render_model, max_detail_rows=100_000)
        if rule_ids:
            self._query_access_guard(query_envelope, rule_ids)
        stored = self._reports.save_snapshot_v4(
            frozen,
            canonical_html=html,
            template_id=render_model.template_id,
            template_version=render_model.template_version,
            renderer_version=REPORT_RENDERER_VERSION,
        ).snapshot
        answer = _answer_view(artifact, report=stored, created_at=now)
        if rule_ids:
            self._query_access_guard(query_envelope, rule_ids)
        return GovernedAdHocReportResult(
            answer_view=answer,
            report_snapshot=stored,
            report_request_plan=resolution,
            historical_artifact=artifact,
        )

    def _aware_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedAdHocReportError("AD_HOC_CLOCK_INVALID")
        return value


def _request_plan(
    envelope: QueryEnvelopeV2,
    route_plan: RoutePlanV2,
    grant: AuthorizedScopeGrantV2,
) -> ReportRequestPlanV1:
    if grant.authorized_analysis_output_ref is None:
        raise GovernedAdHocReportError("AD_HOC_ANALYSIS_OUTPUT_UNAUTHORIZED")
    report_goals = tuple(
        goal for goal in route_plan.goals if goal.goal_type == "delivery.report_request"
    )
    if len(report_goals) != 1:
        raise GovernedAdHocReportError("AD_HOC_REPORT_GOAL_INVALID")
    query_ref = VersionedArtifactRefV1(
        artifact_id=envelope.request_context.request_id,
        artifact_schema_version=envelope.schema_version,
        revision=1,
        artifact_hash=canonical_sha256(envelope),
    )
    route_ref = VersionedArtifactRefV1(
        artifact_id=route_plan.route_plan_id,
        artifact_schema_version=route_plan.schema_version,
        revision=route_plan.revision,
        artifact_hash=canonical_sha256(route_plan),
    )
    request = AdHocReportRequestV1(
        authorized_analysis_output_ref=VersionedArtifactRefV1.model_validate(
            grant.authorized_analysis_output_ref.model_dump(mode="json")
        )
    )
    payload = {
        "query_envelope_ref": query_ref.model_dump(mode="json"),
        "route_plan_ref": route_ref.model_dump(mode="json"),
        "report_goal_id": report_goals[0].goal_id,
        "request": request.model_dump(mode="json"),
    }
    return ReportRequestPlanV1(
        report_request_plan_id=f"report-request-plan:{canonical_sha256(payload)[:32]}",
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        query_envelope_ref=query_ref,
        route_plan_ref=route_ref,
        report_goal_id=report_goals[0].goal_id,
        request=request,
    )


def _reporting_period(
    artifact: HistoricalAnalysisArtifactV1,
    *,
    timezone: str,
) -> ReportingPeriodV4:
    output = artifact.analysis_output
    assert output.verified_snapshot is not None
    evidence = output.verified_snapshot.analysis_input.evidence
    v2_specs = tuple(
        item for item in evidence.query_specs if isinstance(item, GovernedAnalyticsQuerySpecV2)
    )
    if v2_specs:
        windows = {
            (
                _as_local(item.period_start, timezone),
                _as_local(item.period_end_exclusive, timezone),
            )
            for item in v2_specs
        }
    else:
        windows = {
            (
                _as_local(item.candidate.content.observation.period_start, timezone),
                _as_local(
                    item.candidate.content.observation.period_end + timedelta(days=1),
                    timezone,
                ),
            )
            for item in evidence.items
        }
    if len(windows) != 1:
        anchors = tuple(
            item
            for item in output.verified_snapshot.calculations
            if item.calculation_kind == "period_sum"
        )
        if len(anchors) != 1 or not any(
            view.title_key == "analysis.summary." + anchors[0].formula_id
            and view.source_calculation_ids == (anchors[0].calculation_id,)
            for view in output.verified_data_views
        ):
            raise GovernedAdHocReportError("AD_HOC_REPORT_PERIOD_UNAVAILABLE")
        # The aggregate's sealed monthly coverage supplies the reporting window, never a new query.
        items = {item.evidence_id: item for item in evidence.items}
        observations = tuple(
            items[key].candidate.content.observation for key in anchors[0].input_evidence_ids
        )
        windows = {
            (
                _as_local(min(item.period_start for item in observations), timezone),
                _as_local(
                    max(item.period_end for item in observations) + timedelta(days=1), timezone
                ),
            )
        }
    start, end = windows.pop()
    granularity = _granularity(start, end)
    if output.data_as_of is None or output.data_as_of < end:
        raise GovernedAdHocReportError("AD_HOC_DATA_AS_OF_UNAVAILABLE")
    return ReportingPeriodV4(
        granularity=granularity,
        period_mode="exact",
        period_label=f"{start.date().isoformat()} 至 {(end - timedelta(microseconds=1)).date().isoformat()}",
        timezone=timezone,
        primary_window=ReportingWindowV4(start_at=start, end_at_exclusive=end),
    )


def _as_local(value: date | datetime, timezone: str) -> datetime:
    zone = ZoneInfo(timezone)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise GovernedAdHocReportError("AD_HOC_REPORT_PERIOD_UNAVAILABLE")
        return value.astimezone(zone)
    return datetime.combine(value, time.min, tzinfo=zone)


def _granularity(start: datetime, end: datetime) -> Literal["day", "week", "month"]:
    if end == start + timedelta(days=1):
        return "day"
    if start.weekday() == 0 and end == start + timedelta(days=7):
        return "week"
    if start.day == 1 and end.day == 1 and end > start and end.timetz() == start.timetz():
        return "month"
    raise GovernedAdHocReportError("AD_HOC_REPORT_PERIOD_UNAVAILABLE")


def _request_ref(
    *,
    query_envelope: QueryEnvelopeV2,
    context_packet: ContextPacket,
    route_plan: RoutePlanV2,
    grant: AuthorizedScopeGrantV2,
) -> RequestRef:
    return RequestRef(
        request_id=route_plan.request_ref.request_id,
        trace_id=route_plan.request_ref.trace_id,
        agent_run_id=context_packet.envelope.agent_run_id,
        actor_id=query_envelope.actor_context.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=route_plan.request_ref.query_envelope_hash,
        context_packet_id=route_plan.request_ref.context_packet_id,
        context_packet_revision=context_packet_artifact_revision(
            route_plan.request_ref.context_packet_revision
        ),
    )


def _answer_view(
    artifact: HistoricalAnalysisArtifactV1,
    *,
    report: ReportSnapshotV4,
    created_at: datetime,
) -> AnswerViewModelV2:
    output = artifact.analysis_output
    plan = artifact.delivery_plan
    snapshot = output.verified_snapshot
    assert snapshot is not None
    max_inline_rows = max(
        (
            int(value)
            for section in plan.sections
            if (value := getattr(section.options, "max_inline_rows", None)) is not None
        ),
        default=50,
    )
    request = DeliveryRequestV1(
        delivery_request_id=f"delivery-request:ad-hoc:{report.report_snapshot_id}",
        request_ref=output.request_ref,
        surface=plan.surface,
        format=plan.format,
        detail_level=plan.detail_level,
        locale=plan.locale,
        timezone=plan.timezone,
        max_inline_rows=max_inline_rows,
        # Frozen plans store the selected sections, not the original block budget.
        max_inline_blocks=len(plan.sections),
        requested_at=plan.created_at,
    )
    sections, blocks, degraded = project_governed_answer_blocks_v2(
        output,
        delivery_request=request,
        citation_catalog=artifact.citation_catalog,
        compose_chat=plan.surface == "chat"
        and (
            not snapshot.calculations
            or any(
                section.label_key in {"一句话结论", "delivery.metrics.primary"}
                for section in plan.sections
            )
        ),
        frozen_sections=plan.sections,
    )
    if sections != plan.sections:
        raise GovernedAdHocReportError("AD_HOC_DELIVERY_PROJECTION_CHANGED")
    return AnswerViewModelV2.create_from_plan(
        view_model_id=f"answer-view:ad-hoc:{canonical_sha256(report.to_ref())[:24]}",
        delivery_plan=plan,
        content_inventory=plan.content_inventory,
        analysis_output=output,
        verified_snapshot=snapshot,
        citation_catalog=artifact.citation_catalog,
        status="partial" if output.outcome == "deliverable_with_limitations" else "ready",
        blocks=blocks,
        reason_codes=tuple(dict.fromkeys(("AD_HOC_REPORT_READY", *degraded, *output.reason_codes))),
        created_at=max(created_at, plan.created_at, output.produced_at),
    )


__all__ = [
    "GovernedAdHocReportCoordinator",
    "GovernedAdHocReportError",
    "GovernedAdHocReportResult",
]
