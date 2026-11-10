"""Production adapters for governed sales schedules and artifact revalidation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Callable

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    EffectiveCapabilityService,
)
from app.application.reporting.governed_standard_report_coordinator import (
    GovernedStandardReportRuntimeInput,
)
from app.application.data_services.lf_runtime_closure import ExactLfRuntimeClosureProvider
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeRevalidator
from app.application.reporting.report_data_readiness import (
    ReportDataBindingV1,
    ReportDataReadinessDecisionV1,
    ReportDataReadinessRequestV1,
)
from app.application.reporting.report_schedule_coordinator import (
    ScheduledReportAuthorizationDenied,
    ScheduledReportAuthorizationV1,
)
from app.application.observability.runtime_snapshot_provider import (
    RuntimeSnapshotProvider,
    STANDARD_BUSINESS_MODEL_VERSION,
)
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import ResolvedUnderstanding, SourceBindingReference
from app.domain.agent_run.understanding import DeliverableSpec, UnderstandingCandidate
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.authorization.capabilities import BUSINESS_ANALYTICS_CAPABILITY
from app.domain.context.query_plan import QueryPlan
from app.domain.db.catalog import LF_SALES_SOURCE_ID
from app.domain.identity.models import UserStatus
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.route_plan import (
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
)
from app.domain.reporting.definition_v1 import StandardReportDefinitionV1
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1
from app.domain.reporting.schedule_v1 import (
    ReportRecipientRevisionV1,
    ReportRunV1,
    ReportScheduleV1,
    ScheduledReportFrozenAuthorizationV1,
)
from app.domain.reporting.snapshot_v4 import EffectiveReportSettingsV4, ReportSnapshotV4
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_report_schedule_store import SqliteReportScheduleStore

_SALES_SCOPE_QUERY_ID = "sales_order_count_by_month"
_REQUIRED_CAPABILITIES = (BUSINESS_ANALYTICS_CAPABILITY, "report.generate")


class CurrentScheduledReportAuthorization:
    """Re-resolve persisted identity and LF scope, then cap it at activation scope."""

    def __init__(
        self,
        *,
        organization_id: str,
        identities: IdentityStore,
        capabilities: EffectiveCapabilityService,
        scope_registry: ScopeRegistryProvider,
        runtime_snapshots: RuntimeSnapshotProvider,
        closure_provider: ExactLfRuntimeClosureProvider,
    ) -> None:
        self._organization_id = organization_id
        self._identities = identities
        self._capabilities = capabilities
        self._scope_registry = scope_registry
        self._runtime_snapshots = runtime_snapshots
        self._closures = closure_provider

    def freeze_activation_scope(
        self,
        *,
        actor: AuthorizationContext,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        snapshot: ReportSnapshotV4,
        now: datetime,
    ) -> ScheduledReportFrozenAuthorizationV1:
        current = self._resolve_current(
            actor_id=schedule.owner_actor_id,
            request_id=f"schedule-activation:{schedule.schedule_id}:{schedule.revision}",
            now=now,
            settings=EffectiveReportSettingsV4(
                locale=definition.locale,
                timezone=schedule.timezone,
                currency=definition.currency,
            ),
        )
        if actor.actor_id != schedule.owner_actor_id:
            raise ScheduledReportAuthorizationDenied("SCHEDULE_OWNER_MISMATCH")
        binding = current.data_binding
        if (
            schedule.organization_id != self._organization_id
            or snapshot.creator_provenance.actor_ref != schedule.owner_actor_id
            or snapshot.report_profile_ref != definition.report_profile_ref
            or snapshot.data_profile_refs != (binding.data_profile_ref,)
            or snapshot.runtime_ref.release_id != binding.release_id
            or snapshot.runtime_ref.source_binding_versions
            != binding.release_ref.source_binding_versions
            or definition.template_ref != schedule.template_ref
        ):
            raise ScheduledReportAuthorizationDenied("SCHEDULE_ACTIVATION_SCOPE_MISMATCH")
        return ScheduledReportFrozenAuthorizationV1(
            organization_id=self._organization_id,
            department_ids=binding.department_ids,
            capability_keys=tuple(sorted(_REQUIRED_CAPABILITIES)),
            scope_grant=current.scope_grant,
            data_profile_ref=binding.data_profile_ref,
            source_binding_ref=binding.source_binding_ref,
            release_ref=binding.release_ref,
            report_profile_ref=definition.report_profile_ref,
            template_ref=definition.template_ref,
            template_version=definition.template_version,
        )

    def resolve(
        self,
        *,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        recipients: ReportRecipientRevisionV1,
        nominal_period: ReportingPeriodRequestV1,
        now: datetime,
    ) -> ScheduledReportAuthorizationV1:
        confirmation = schedule.activation_confirmation
        frozen = confirmation.frozen_authorization if confirmation is not None else None
        if frozen is None:
            raise ScheduledReportAuthorizationDenied("SCHEDULE_FROZEN_AUTHORIZATION_MISSING")
        if (
            schedule.organization_id != self._organization_id
            or recipients.organization_id != self._organization_id
            or frozen.organization_id != self._organization_id
            or frozen.report_profile_ref != definition.report_profile_ref
            or frozen.template_ref != definition.template_ref
            or frozen.template_version != definition.template_version
        ):
            raise ScheduledReportAuthorizationDenied("SCHEDULE_GOVERNED_BINDING_INVALID")
        request_id = _scheduled_request_id(schedule, definition, nominal_period)
        current = self._resolve_current(
            actor_id=schedule.owner_actor_id,
            request_id=request_id,
            now=now,
            settings=EffectiveReportSettingsV4(
                locale=definition.locale,
                timezone=schedule.timezone,
                currency=definition.currency,
            ),
        )
        self.require_current_contains_frozen(current, frozen)
        grant = current.scope_grant.model_copy(
            update={
                "authorized_goal_types": frozen.scope_grant.authorized_goal_types,
                "authorized_capability_ids": frozen.scope_grant.authorized_capability_ids,
                "authorized_source_ids": frozen.scope_grant.authorized_source_ids,
                "authorized_entity_ids": frozen.scope_grant.authorized_entity_ids,
                "row_policy_refs": frozen.scope_grant.row_policy_refs,
                "field_policy_refs": frozen.scope_grant.field_policy_refs,
                "parent_grant_hash": frozen.scope_grant.grant_hash,
            }
        )
        binding = current.data_binding.model_copy(
            update={
                "department_ids": frozen.department_ids,
                "authorization_revision": grant.authorization_revision,
            }
        )
        return ScheduledReportAuthorizationV1(
            capability_keys=frozenset(frozen.capability_keys),
            scope_grant=grant,
            data_binding=binding,
            effective_settings=current.effective_settings,
        )

    def resolve_current_for_actor(
        self,
        *,
        actor_id: str,
        request_id: str,
        now: datetime,
    ) -> ScheduledReportAuthorizationV1:
        return self._resolve_current(
            actor_id=actor_id,
            request_id=request_id,
            now=now,
            settings=EffectiveReportSettingsV4(
                locale="zh-CN",
                timezone="Asia/Shanghai",
                currency="CNY",
            ),
        )

    def resolve_current_artifact_scope(
        self,
        *,
        actor_id: str,
        request_id: str,
        now: datetime,
    ) -> ScheduledReportAuthorizationV1:
        return self._resolve_current(
            actor_id=actor_id,
            request_id=request_id,
            now=now,
            settings=EffectiveReportSettingsV4(
                locale="zh-CN",
                timezone="Asia/Shanghai",
                currency="CNY",
            ),
            required_capabilities=(BUSINESS_ANALYTICS_CAPABILITY, "report.read"),
            include_report_goal=False,
        )

    def current_data_as_of(
        self,
        *,
        authorization: ScheduledReportAuthorizationV1,
        request_id: str,
        now: datetime,
    ) -> datetime:
        closure = self._closures.resolve(
            query_id=_SALES_SCOPE_QUERY_ID,
            scope_grant=authorization.scope_grant,
            request_id=request_id,
            now=now,
        )
        return closure.data_profile.data_as_of

    def _resolve_current(
        self,
        *,
        actor_id: str,
        request_id: str,
        now: datetime,
        settings: EffectiveReportSettingsV4,
        required_capabilities: tuple[str, ...] = _REQUIRED_CAPABILITIES,
        include_report_goal: bool = True,
    ) -> ScheduledReportAuthorizationV1:
        user = self._identities.get_user(actor_id)
        authorization = self._capabilities.resolve_actor(actor_id)
        department = self._identities.get_primary_department(actor_id)
        if (
            user is None
            or authorization.user_status is not UserStatus.ACTIVE
            or department is None
            or any(key not in authorization.capability_keys for key in required_capabilities)
        ):
            raise ScheduledReportAuthorizationDenied("SCHEDULE_OWNER_NOT_AUTHORIZED")
        registry_context = ScopeRegistryContext(
            actor_id=actor_id,
            role=user.role.value,
            workspace_preference="business",
            authorization_revision=authorization.authorization_revision,
            auth_session_id=f"scheduled:{actor_id}",
            identity_version="identity.v1",
            primary_department_id=department.department_id,
        )
        registry = self._scope_registry.snapshot(registry_context)
        runtime = self._runtime_snapshots.freeze(registry_context)
        envelope = _query_envelope(
            request_id=request_id,
            actor_id=actor_id,
            role=user.role.value,
            authorization=authorization,
            department_id=department.department_id,
            settings=settings,
            runtime=runtime,
            now=now,
        )
        resolved = ResolvedUnderstanding(
            candidate=UnderstandingCandidate(
                workspace_candidate="business",
                task_candidate="scheduled_standard_sales_report",
                capability_candidates=["descriptive_analytics", "report_generation"],
                desired_output="report",
                deliverable_spec=DeliverableSpec(
                    response_mode="report_only",
                    report_mode="auto",
                    report_type="sales_standard_v1",
                ),
                report_kind="standard",
                report_family="sales_standard_v1",
                period_mode="completed",
                confidence=1.0,
            ),
            source_binding=SourceBindingReference(
                binding_id=LF_SALES_SOURCE_ID,
                status="enabled",
            ),
            deterministic_rule_hits=["SERVER_SCHEDULED_SALES_REPORT"],
        )
        goal_types = (
            ("business.descriptive_analysis", "delivery.report_request")
            if include_report_goal
            else ("business.descriptive_analysis",)
        )
        grant = (
            AuthorizedScopeService(registry)
            .authorize(
                envelope=envelope,
                goal_types=goal_types,
                resolved=resolved,
                grant_id=f"grant:scheduled:{canonical_sha256((request_id, actor_id))[:32]}",
                issued_at=now,
                lf_subject_ref="sales_order",
            )
            .model_copy(
                update={
                    "authorization_mode": "enforce",
                    "authorization_revision": authorization.authorization_revision,
                }
            )
        )
        if grant.scope_outcome not in {"full", "partial"}:
            raise ScheduledReportAuthorizationDenied("SCHEDULE_SCOPE_DENIED")
        closure = self._closures.resolve(
            query_id=_SALES_SCOPE_QUERY_ID,
            scope_grant=grant,
            request_id=request_id,
            now=now,
        )
        release_ref = RuntimeLineageRefV1.build(
            release_id=runtime.release_id,
            runtime_data_profile_refs=(closure.data_profile.to_ref(),),
            capability_registry_version=runtime.capability_registry_version,
            source_binding_versions=(closure.source_binding.binding_version,),
            policy_snapshot_version=runtime.configuration_version,
        )
        binding = ReportDataBindingV1(
            organization_id=self._organization_id,
            actor_id=actor_id,
            department_ids=(department.department_id,),
            source_id=closure.source_id,
            source_binding_version=closure.source_binding.binding_version,
            data_profile_version=closure.data_profile.profile_version,
            release_id=runtime.release_id,
            authorization_revision=authorization.authorization_revision,
            data_profile_ref=closure.data_profile.to_ref(),
            source_binding_ref=closure.source_binding.to_ref(),
            release_ref=release_ref,
        )
        return ScheduledReportAuthorizationV1(
            capability_keys=authorization.capability_keys,
            scope_grant=grant,
            data_binding=binding,
            effective_settings=settings,
        )

    @staticmethod
    def require_current_contains_frozen(
        current: ScheduledReportAuthorizationV1,
        frozen: ScheduledReportFrozenAuthorizationV1,
    ) -> None:
        current_grant = current.scope_grant
        frozen_grant = frozen.scope_grant
        set_fields = (
            "authorized_goal_types",
            "authorized_capability_ids",
            "authorized_source_ids",
            "authorized_entity_ids",
            "row_policy_refs",
            "field_policy_refs",
        )
        if (
            not set(frozen.capability_keys).issubset(current.capability_keys)
            or not set(frozen.department_ids).issubset(current.data_binding.department_ids)
            or any(
                not set(getattr(frozen_grant, field)).issubset(getattr(current_grant, field))
                for field in set_fields
            )
            or current.data_binding.data_profile_ref != frozen.data_profile_ref
            or current.data_binding.source_binding_ref != frozen.source_binding_ref
            or current.data_binding.release_ref != frozen.release_ref
        ):
            raise ScheduledReportAuthorizationDenied("SCHEDULE_SCOPE_REVALIDATION_FAILED")


class SalesLfDataReadinessPort:
    """Re-open the exact current LF closure and return its governed watermark."""

    def __init__(self, authorization: CurrentScheduledReportAuthorization) -> None:
        self._authorization = authorization

    def check(self, request: ReportDataReadinessRequestV1) -> ReportDataReadinessDecisionV1:
        actor_id = request.binding.actor_id
        if actor_id is None:
            return ReportDataReadinessDecisionV1(
                status="failed",
                binding=request.binding,
                checked_at=request.checked_at,
                reason_code="DATA_READINESS_ACTOR_MISSING",
            )
        current = self._authorization.resolve_current_for_actor(
            actor_id=actor_id,
            request_id=f"readiness:{request.run_id}:{request.attempt}",
            now=request.checked_at,
        )
        if (
            current.data_binding.model_copy(
                update={"authorization_revision": request.binding.authorization_revision}
            )
            != request.binding
        ):
            return ReportDataReadinessDecisionV1(
                status="failed",
                binding=request.binding,
                checked_at=request.checked_at,
                reason_code="DATA_READINESS_BINDING_CHANGED",
            )
        return ReportDataReadinessDecisionV1(
            status="ready",
            binding=request.binding,
            checked_at=request.checked_at,
            data_as_of=self._authorization.current_data_as_of(
                authorization=current,
                request_id=current.scope_grant.request_id,
                now=request.checked_at,
            ),
        )


class DeterministicScheduledReportRuntimeInputFactory:
    def __call__(
        self,
        *,
        schedule: ReportScheduleV1,
        definition: StandardReportDefinitionV1,
        nominal_period: ReportingPeriodRequestV1,
        authorization: ScheduledReportAuthorizationV1,
        now: datetime,
    ) -> GovernedStandardReportRuntimeInput:
        request_id = _scheduled_request_id(schedule, definition, nominal_period)
        runtime = RuntimeSnapshot(
            release_id=authorization.data_binding.release_id,
            configuration_version=authorization.data_binding.release_ref.policy_snapshot_version,
            capability_registry_version=(
                authorization.data_binding.release_ref.capability_registry_version
            ),
            standard_business_model_version=STANDARD_BUSINESS_MODEL_VERSION,
            data_profile_version=authorization.scope_grant.data_profile_version,
            source_binding_version=authorization.scope_grant.source_binding_version,
        )
        settings = authorization.effective_settings
        envelope = QueryEnvelope(
            request_context=RequestContext(
                request_id=request_id,
                trace_id=request_id,
                root_span_id=f"span:{canonical_sha256(request_id)[:32]}",
                received_at=now,
            ),
            actor_context=ActorContext(
                actor_id=schedule.owner_actor_id,
                role=authorization.scope_grant.role,
                authorization_revision=authorization.scope_grant.authorization_revision,
                primary_department_id=authorization.data_binding.department_ids[0],
                auth_session_id=f"scheduled:{schedule.owner_actor_id}",
                identity_version="identity.v1",
            ),
            conversation_context=ConversationContext(
                conversation_session_id=f"schedule-session:{schedule.schedule_id}",
                message_store_revision=0,
            ),
            query_input=QueryInput(
                raw_query=(
                    f"scheduled {definition.report_family_id} "
                    f"{nominal_period.period_start}:{nominal_period.period_end}"
                ),
                locale=settings.locale,
                timezone=settings.timezone,
            ),
            workspace_preference="business",
            requested_resources=RequestedResources(selection_mode="auto"),
            delivery_preference=DeliveryPreference(mode="report", stream=False),
            runtime_snapshot=runtime,
            replay_policy=ReplayPolicy(
                trace_detail_level="standard",
                restricted_snapshot_enabled=False,
            ),
        )
        query_plan = QueryPlan(
            raw_query=envelope.query_input.raw_query,
            action="pass_through",
            relation_type="standalone",
            effective_query=envelope.query_input.raw_query,
            history_scope="none",
            conversation_action="new_question",
            rule_hit="SERVER_SCHEDULED_REPORT",
        )
        packet = ContextPacket(
            context_packet_id=f"context:{canonical_sha256(request_id)[:32]}",
            envelope=AgentRunEnvelope(
                agent_run_id=f"agent-run:{canonical_sha256(request_id)[:32]}",
                request_id=request_id,
                session_id=envelope.conversation_context.conversation_session_id,
                workspace_mode="business",
                raw_query=envelope.query_input.raw_query,
                release_id=runtime.release_id,
            ),
            effective_query=envelope.query_input.raw_query,
            query_plan=query_plan,
            selected_turns=[],
            recent_window=[],
            memory_summary="",
        )
        grant = authorization.scope_grant
        goals = (
            GoalSpec(
                goal_id=f"goal:analytics:{canonical_sha256(request_id)[:24]}",
                ordinal=1,
                domain="business",
                goal_type="business.descriptive_analysis",
                objective="Generate governed sales evidence for the completed period",
                standalone_query=envelope.query_input.raw_query,
                confidence=1.0,
                reason_codes=("SERVER_SCHEDULED_REPORT",),
            ),
            GoalSpec(
                goal_id=f"goal:report:{canonical_sha256(request_id)[:24]}",
                ordinal=2,
                domain="business",
                goal_type="delivery.report_request",
                objective="Deliver the pinned standard sales report",
                standalone_query=envelope.query_input.raw_query,
                depends_on_goal_ids=(f"goal:analytics:{canonical_sha256(request_id)[:24]}",),
                confidence=1.0,
                reason_codes=("SERVER_SCHEDULED_REPORT",),
            ),
        )
        route = RoutePlan(
            route_plan_id=f"route:{canonical_sha256(request_id)[:32]}",
            revision=1,
            disposition="proceed",
            request_ref=RequestRef(
                request_id=request_id,
                trace_id=request_id,
                query_envelope_hash=canonical_sha256(envelope),
                context_packet_id=packet.context_packet_id,
                context_packet_revision=0,
            ),
            query_resolution=QueryResolution(
                effective_query=packet.effective_query,
                dialogue_act="standalone",
                conversation_action="new_question",
                relation_type="standalone",
                memory_selection_ref=packet.context_packet_id,
            ),
            goals=goals,
            scope=RouteScope(
                scope_intent=ScopeIntent(
                    inferred_entity_refs=grant.authorized_entity_ids,
                    derivation="deterministic_slot",
                ),
                authorized_scope_grant_ref=grant.to_ref(),
                scope_outcome=grant.scope_outcome,
                limitation_codes=grant.limitation_codes,
            ),
            delivery_intent=envelope.delivery_preference,
            policy_summary=PolicySummary(
                semantic_confidence=1.0,
                deterministic_rule_hits=("SERVER_SCHEDULED_REPORT",),
                goal_registry_version="goal-registry.v1",
                slot_schema_version="deterministic-slots.v1",
                policy_snapshot_version=runtime.configuration_version,
            ),
        )
        return GovernedStandardReportRuntimeInput(
            query_envelope=envelope,
            context_packet=packet,
            route_plan=route,
        )


class CurrentReportArtifactScopeRevalidator(ReportArtifactScopeRevalidator):
    """Authorize scheduled V4 artifacts against current identity and frozen scope."""

    def __init__(
        self,
        *,
        authorization: CurrentScheduledReportAuthorization,
        control_store: SqliteReportScheduleStore,
        ad_hoc_revalidator: ReportArtifactScopeRevalidator | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._authorization = authorization
        self._control = control_store
        self._ad_hoc = ad_hoc_revalidator
        self._clock = clock or (lambda: datetime.now(UTC))

    def is_currently_authorized(
        self,
        *,
        actor: AuthorizationContext,
        snapshot: ReportSnapshotV4,
        action: str,
    ) -> bool:
        if snapshot.report_family == "ad_hoc":
            return bool(
                self._ad_hoc
                and self._ad_hoc.is_currently_authorized(
                    actor=actor,
                    snapshot=snapshot,
                    action=action,
                )
            )
        if "report.read" not in actor.capability_keys:
            return False
        run = self._control.find_run_for_snapshot(snapshot.to_ref())
        if run is None:
            return bool(
                self._ad_hoc
                and self._ad_hoc.is_currently_authorized(
                    actor=actor,
                    snapshot=snapshot,
                    action=action,
                )
            )
        schedule = self._control.get_schedule(
            run.schedule_ref.artifact_id,
            run.schedule_ref.revision,
        )
        if schedule is None or schedule.activation_confirmation is None:
            return False
        recipients = self._control.get_recipient_revision(
            run.recipient_revision_ref.artifact_id,
            run.recipient_revision_ref.revision,
        )
        if recipients is None or actor.actor_id not in {
            schedule.owner_actor_id,
            *recipients.recipient_actor_ids,
        }:
            return False
        current = self._authorization.resolve_current_artifact_scope(
            actor_id=actor.actor_id,
            request_id=f"artifact-auth:{snapshot.report_snapshot_id}:{snapshot.revision}",
            now=self._clock(),
        )
        frozen = schedule.activation_confirmation.frozen_authorization
        if frozen is None:
            return False
        frozen_grant = frozen.scope_grant
        current_grant = current.scope_grant
        if (
            ("export" in action and "report.export" not in current.capability_keys)
            or not set(frozen_grant.authorized_source_ids).issubset(
                current_grant.authorized_source_ids
            )
            or not set(frozen_grant.authorized_entity_ids).issubset(
                current_grant.authorized_entity_ids
            )
            or not set(frozen_grant.row_policy_refs).issubset(current_grant.row_policy_refs)
            or not set(frozen_grant.field_policy_refs).issubset(current_grant.field_policy_refs)
        ):
            return False
        return (
            snapshot.data_profile_refs == (frozen.data_profile_ref,)
            and snapshot.runtime_ref == frozen.release_ref
            and snapshot.report_profile_ref == frozen.report_profile_ref
        )


class PersistedRecipientAuthorizationResolver:
    def __init__(self, capabilities: EffectiveCapabilityService) -> None:
        self._capabilities = capabilities

    def resolve_current(self, actor_id: str) -> AuthorizationContext | None:
        context = self._capabilities.resolve_actor(actor_id)
        return context if context.user_status is UserStatus.ACTIVE else None


class DurableReportScheduleStatusNotice:
    def __init__(self, store: SqliteReportScheduleStore) -> None:
        self._store = store

    def notify_status(
        self,
        *,
        schedule: ReportScheduleV1,
        run: ReportRunV1 | None,
        status: str,
        reason_code: str,
        occurred_at: datetime,
    ) -> object:
        return self._store.append_audit(
            organization_id=schedule.organization_id,
            actor_id=schedule.owner_actor_id,
            action="run_status_notice",
            resource_type="report_run" if run is not None else "report_schedule",
            resource_id=run.run_id if run is not None else schedule.schedule_id,
            resource_revision=run.revision if run is not None else schedule.revision,
            outcome=status,
            reason_code=reason_code,
            occurred_at=occurred_at,
        )


def _query_envelope(
    *,
    request_id: str,
    actor_id: str,
    role: str,
    authorization: AuthorizationContext,
    department_id: str,
    settings: EffectiveReportSettingsV4,
    runtime: RuntimeSnapshot,
    now: datetime,
) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id=request_id,
            trace_id=request_id,
            root_span_id=f"span:{canonical_sha256(request_id)[:32]}",
            received_at=now,
        ),
        actor_context=ActorContext(
            actor_id=actor_id,
            role=role,
            authorization_revision=authorization.authorization_revision,
            formal_role_keys=authorization.role_keys,
            primary_department_id=department_id,
            auth_session_id=f"scheduled:{actor_id}",
            identity_version="identity.v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id=f"scheduled-auth-session:{actor_id}",
            message_store_revision=0,
        ),
        query_input=QueryInput(
            raw_query="server scheduled standard sales report",
            locale=settings.locale,
            timezone=settings.timezone,
        ),
        workspace_preference="business",
        requested_resources=RequestedResources(selection_mode="auto"),
        delivery_preference=DeliveryPreference(mode="report", stream=False),
        runtime_snapshot=runtime,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )


def _scheduled_request_id(
    schedule: ReportScheduleV1,
    definition: StandardReportDefinitionV1,
    nominal_period: ReportingPeriodRequestV1,
) -> str:
    from app.application.reporting.report_schedule_coordinator import scheduled_report_request_id

    return scheduled_report_request_id(
        schedule=schedule,
        definition=definition,
        nominal_period=nominal_period,
    )


__all__ = [
    "CurrentReportArtifactScopeRevalidator",
    "CurrentScheduledReportAuthorization",
    "DurableReportScheduleStatusNotice",
    "DeterministicScheduledReportRuntimeInputFactory",
    "PersistedRecipientAuthorizationResolver",
    "SalesLfDataReadinessPort",
]
