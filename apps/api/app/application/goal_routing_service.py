"""Governed semantic-goal routing inside the Query Routing layer.

This service stops at GoalSpec, ScopeIntent and AuthorizedScopeGrant. It does
not create an ExecutionPlan, select tools, retrieve data or compose an answer.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.authorized_scope_service import AuthorizedScopeService, lf_authorization_source
from app.application.historical_analysis_access import (
    HistoricalAnalysisRoutingAuthorizationUnavailable,
    HistoricalAnalysisRoutingAuthorizer,
)
from app.application.report_request_resolver import (
    REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
    ReportRequestResolution,
    ReportRequestResolver,
)
from app.application.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.application.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
    RuntimeResourceAuthorizationUnavailable,
)
from app.domain.query_routing.lf_metric_intent import (
    LfAnalyticsRequestRejected,
    select_lf_metric_intent,
    requests_lf_fixed_sales_monthly_report,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import (
    DeterministicResolver,
    ResolvedUnderstanding,
    SourceBindingReference,
)
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    GoalUnderstandingCandidate,
    SemanticUnderstanding,
    SlotCandidate,
    UnderstandingCandidate,
)
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.context.attachment_query_strategy import select_attachment_query_strategy
from app.domain.db.slots import extract_slots
from app.domain.observability.lineage import LineageProjection, TraceLineageRecorder
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.goal_adjudication import (
    adjudicate_business_identifier_candidate,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    QueryEnvelope,
    QueryEnvelopeV2,
    RequestedResources,
)
from app.domain.query_routing.intent_taxonomy import mapped_goal_types
from app.domain.query_routing.query_handling_policy import (
    ExecutionCompatibility,
    GoalMappingFacts,
    PolicyAccessFacts,
    QueryHandlingAction,
    SEMANTIC_UNDERSTANDING_UNAVAILABLE,
    SlotResolutionFacts,
    decide_query_handling,
)
from app.domain.query_routing.routing_preference import (
    RoutingPreferenceDecision,
    RoutingPreferencePolicy,
    SelectionAwareRoutingPolicy,
)
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    ScopeIntent,
    ScopeIntentV2,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.reporting.request_plan_v1 import (
    AdHocReportRequestV1,
    StandardReportRequestV1,
)
from app.domain.query_routing.scope_registry_provider import ScopeRegistryProvider
from app.domain.query_routing.scope_registry_provider import (
    EntityResolvingScopeRegistryProvider,
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
    SourceBindingVersionedScopeRegistryProvider,
)
from app.domain.agent_run.goal_execution_resolution import (
    execution_compatibility_for_goals as _execution_compatibility,
)

_FIXED_OFFSET_TIMEZONES: dict[str, tzinfo] = {
    "UTC": timezone.utc,
    "Etc/UTC": timezone.utc,
    "Asia/Shanghai": timezone(timedelta(hours=8), name="Asia/Shanghai"),
    "Asia/Singapore": timezone(timedelta(hours=8), name="Asia/Singapore"),
    "Asia/Tokyo": timezone(timedelta(hours=9), name="Asia/Tokyo"),
}
_COMPOSITE_INTENT_RE = re.compile(
    r"(?:并且|同时|以及|并(?=(?:解释|说明|分析|总结|生成|查询|检索|对比)))"
)


def _source_binding_version(registry: AgentRunRegistry) -> str:
    return "source-binding.sha256:" + canonical_sha256(
        {
            "sources": [item.model_dump(mode="json") for item in registry.sources],
            "entities": [item.model_dump(mode="json") for item in registry.entities],
        }
    )


class _RequestTimezoneUnavailable(ValueError):
    """The requested zone cannot be resolved without guessing DST rules."""


class GoalRoutingResult(BaseModel):
    """Internal QR-08 result; RoutePlan composition remains a later boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["disabled", "proceed", "clarify", "reject"]
    handling_action: QueryHandlingAction | None = None
    candidate: UnderstandingCandidate | None = None
    resolved: ResolvedUnderstanding | None = None
    goals: tuple[GoalSpec, ...] = Field(default_factory=tuple, max_length=32)
    scope_intent: ScopeIntent | None = None
    grant: AuthorizedScopeGrant | None = None
    report_request: StandardReportRequestV1 | AdHocReportRequestV1 | None = None
    reason_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    missing_requirements: tuple[str, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def _validate_result_shape(self) -> "GoalRoutingResult":
        if self.status == "disabled" and any(
            (
                self.candidate,
                self.resolved,
                self.goals,
                self.scope_intent,
                self.grant,
                self.report_request,
            )
        ):
            raise ValueError("disabled routing cannot expose partial routing state")
        if self.status == "proceed":
            if not self.goals or self.scope_intent is None or self.grant is None:
                raise ValueError("proceed requires goals, scope intent and scope grant")
            if self.grant.scope_outcome not in {"full", "partial"}:
                raise ValueError("proceed requires full or partial authorization")
            if self.missing_requirements:
                raise ValueError("proceed cannot contain blocking requirements")
        if self.status == "clarify" and not self.missing_requirements:
            raise ValueError("clarify requires a missing requirement")
        if self.status == "reject" and self.handling_action not in {
            "unsupported",
            "unavailable",
        }:
            if self.grant is None or self.grant.scope_outcome not in {"partial", "denied"}:
                raise ValueError("policy reject requires a limited or denied scope grant")
        if self.handling_action == "unsupported":
            if self.status != "reject" or self.grant is not None or self.missing_requirements:
                raise ValueError("unsupported routing must be a grant-free terminal reject")
        if self.handling_action == "unavailable":
            if (
                self.status != "reject"
                or self.grant is not None
                or self.missing_requirements
                or self.reason_codes
                not in {
                    (SEMANTIC_UNDERSTANDING_UNAVAILABLE,),
                    (REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                }
            ):
                raise ValueError(
                    "unavailable routing must be a retryable grant-free terminal reject"
                )
        return self


class GoalRoutingService:
    """Turn one top-level context packet into governed semantic goals and scope."""

    def __init__(
        self,
        *,
        goal_registry: GoalRegistry,
        agent_registry: AgentRunRegistry,
        semantic_understanding: SemanticUnderstanding,
        reference_date: date,
        goal_routing_enabled: bool,
        authorized_scope_enabled: bool,
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
        attachment_full_text_analysis_enabled: bool = False,
        attachment_targeted_retrieval_enabled: bool = False,
        governed_standard_reports_v1_enabled: bool = False,
        governed_logistics_reports_v1_enabled: bool = False,
        clock: Callable[[], datetime],
        grant_id_factory: Callable[[], str],
        routing_preference_policy: RoutingPreferencePolicy | None = None,
        scope_registry_provider: ScopeRegistryProvider | None = None,
        resource_authorization_runtime: ResourceAuthorizationRuntimeService | None = None,
        temporary_attachment_scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        historical_analysis_authorizer: HistoricalAnalysisRoutingAuthorizer | None = None,
    ) -> None:
        self._goal_registry = goal_registry
        self._agent_registry = agent_registry
        self._understanding = semantic_understanding
        self._source_reference_date = reference_date
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled
        self._attachment_full_text_analysis_enabled = attachment_full_text_analysis_enabled
        self._attachment_targeted_retrieval_enabled = attachment_targeted_retrieval_enabled
        self._governed_standard_reports_v1_enabled = governed_standard_reports_v1_enabled
        self._report_request_resolver = ReportRequestResolver(
            logistics_reports_enabled=governed_logistics_reports_v1_enabled
        )
        self._scope_registry_provider = scope_registry_provider
        self._goal_routing_enabled = goal_routing_enabled
        self._authorized_scope_enabled = authorized_scope_enabled
        self._clock = clock
        self._grant_id_factory = grant_id_factory
        self._routing_preference_policy = routing_preference_policy or SelectionAwareRoutingPolicy()
        self._resource_authorization_runtime = resource_authorization_runtime
        self._temporary_attachment_scope_resolver = temporary_attachment_scope_resolver
        self._historical_analysis_authorizer = historical_analysis_authorizer

    def _registry_for_envelope(self, envelope: QueryEnvelope) -> AgentRunRegistry:
        context = ScopeRegistryContext(
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=envelope.actor_context.authorization_revision,
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            primary_department_id=envelope.actor_context.primary_department_id,
        )
        provider = self._scope_registry_provider
        if provider is None:
            return self._agent_registry
        if isinstance(provider, SourceBindingVersionedScopeRegistryProvider):
            return provider.snapshot_for_source_binding_version(
                envelope.runtime_snapshot.source_binding_version,
                context,
            )
        registry = provider.snapshot(context)
        expected = envelope.runtime_snapshot.source_binding_version
        actual = _source_binding_version(registry)
        if actual != expected:
            raise ScopeRegistryVersionUnavailable("source binding version is unavailable")
        return registry

    def route(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        lineage: TraceLineageRecorder | None = None,
    ) -> GoalRoutingResult:
        if not self._goal_routing_enabled:
            return GoalRoutingResult(
                status="disabled",
                reason_codes=("GOAL_ROUTING_DISABLED",),
            )

        preference = self._routing_preference_policy.decide(
            packet=packet,
            envelope=envelope,
        )
        prepared = self._prepare_candidate(packet, envelope, preference)
        if isinstance(prepared, GoalRoutingResult):
            return prepared
        (
            candidate,
            fallback_reason,
            lf_subject_ref,
            fixed_report_scope,
            report_resolution,
        ) = prepared
        attachment_context_requested = bool(envelope.requested_resources.attachment_refs)
        mapping_origin: Literal["explicit_candidate", "taxonomy"] = "explicit_candidate"
        preference_reason = (
            () if attachment_context_requested else tuple(filter(None, (preference.reason_code,)))
        )
        if not attachment_context_requested and preference.constraint == "business_identifier":
            if candidate.goal_candidates or not _has_unresolved_composite_intent(
                packet.effective_query
            ):
                candidate, constraint_reason = _apply_business_identifier_constraint(
                    candidate=candidate,
                    query=packet.effective_query,
                    business_identifier=preference.business_identifier or "",
                    registry=self._goal_registry,
                )
                adjudication = adjudicate_business_identifier_candidate(
                    candidate,
                    packet.effective_query,
                    business_identifier_present=True,
                )
                candidate = adjudication.candidate
                fallback_reason = (
                    constraint_reason,
                    *adjudication.reason_codes,
                )
        elif (
            not attachment_context_requested
            and preference.constraint == "knowledge"
            and _candidate_requests_business(
                candidate,
                self._goal_registry,
            )
        ):
            candidate = _knowledge_candidate(packet.effective_query)
            preference_reason = (
                *preference_reason,
                "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE",
            )
        if not candidate.goal_candidates:
            taxonomy_candidate = _taxonomy_candidate(candidate, packet.effective_query)
            if taxonomy_candidate is not None:
                candidate = taxonomy_candidate
                mapping_origin = "taxonomy"
            elif _is_classified_candidate(candidate):
                _record_candidate(lineage, candidate)
                decision = decide_query_handling(
                    candidate=candidate,
                    goal_mapping=GoalMappingFacts(
                        mapping_origin="none",
                        all_registered=True,
                        dag_valid=True,
                    ),
                    slot_resolution=SlotResolutionFacts(),
                    execution_compatibility=ExecutionCompatibility(outcome="not_applicable"),
                    policy_access=PolicyAccessFacts(outcome="not_evaluated"),
                )
                return GoalRoutingResult(
                    status="reject" if decision.action == "unsupported" else "clarify",
                    handling_action=decision.action,
                    candidate=candidate,
                    reason_codes=decision.reason_codes,
                    missing_requirements=decision.missing_requirements,
                )
            else:
                fallback_candidate = _deterministic_fallback(packet, envelope, preference)
                if fallback_candidate is None:
                    _record_candidate(lineage, candidate)
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unavailable",
                        reason_codes=(SEMANTIC_UNDERSTANDING_UNAVAILABLE,),
                    )
                candidate = fallback_candidate
                fallback_reason = ("DETERMINISTIC_GOAL_FALLBACK",)

        _record_candidate(lineage, candidate)
        try:
            time_reference_date, timezone_reason = _time_reference_date(
                envelope,
                candidate,
                source_reference_date=self._source_reference_date,
            )
        except _RequestTimezoneUnavailable:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                reason_codes=("TIMEZONE_DATA_UNAVAILABLE",),
                missing_requirements=("timezone",),
            )
        try:
            registry = self._registry_for_envelope(envelope)
        except ScopeRegistryVersionUnavailable:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                reason_codes=("SOURCE_BINDING_VERSION_UNAVAILABLE",),
                missing_requirements=("source_binding_version",),
            )
        source_binding_registry = _SourceBindingAdapter(
            registry,
            source_id=lf_authorization_source(lf_subject_ref),
        )
        entity_registry = (
            self._scope_registry_provider.entity_resolver(registry)
            if isinstance(
                self._scope_registry_provider,
                EntityResolvingScopeRegistryProvider,
            )
            else registry
        )
        resolver = DeterministicResolver(
            entity_registry=entity_registry,
            source_binding_registry=source_binding_registry,
            reference_date=time_reference_date,
            compact_date_range_enabled=self._compact_date_range_enabled,
            relative_time_enabled=self._relative_time_enabled,
        )
        resolved = resolver.resolve(candidate, packet)
        if fixed_report_scope:
            resolved = _bind_fixed_sales_monthly_report_scope(resolved)
        elif report_resolution is not None:
            resolved = _bind_governed_report_scope(resolved, report_resolution)
        if (
            candidate.workspace_candidate == "knowledge"
            and resolved.time_range is not None
            and time_reference_date != self._source_reference_date
        ):
            resolved = resolved.model_copy(
                update={
                    "deterministic_rule_hits": [
                        *resolved.deterministic_rule_hits,
                        "KNOWLEDGE_REQUEST_TIME_REFERENCE",
                        *([timezone_reason] if timezone_reason is not None else []),
                    ]
                }
            )
        _record_resolved(lineage, resolved)
        preserve_unresolved_knowledge_term = (
            "entity" in resolved.missing_slots
            and _can_preserve_unresolved_knowledge_term(
                candidate=candidate,
                envelope=envelope,
                registry=self._goal_registry,
            )
        )
        if "entity" in resolved.missing_slots and not preserve_unresolved_knowledge_term:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                missing_requirements=("entity",),
            )
        if preserve_unresolved_knowledge_term:
            preference_reason = (
                *preference_reason,
                "UNRESOLVED_KNOWLEDGE_TERM_PRESERVED",
            )
        goal_build = self._build_goals(
            request_id=envelope.request_context.request_id,
            candidate=candidate,
            resolved=resolved,
            attachment_refs=envelope.requested_resources.attachment_refs,
        )
        if isinstance(goal_build, tuple) and goal_build and isinstance(goal_build[0], str):
            if goal_build == ("registered_goal",):
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    candidate=candidate,
                    resolved=resolved,
                    reason_codes=("CAPABILITY_NOT_AVAILABLE",),
                )
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                missing_requirements=goal_build,
            )
        goals = goal_build
        if not goals:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("CAPABILITY_NOT_AVAILABLE",),
            )

        goal_types = tuple(goal.goal_type for goal in goals)
        goal_type_facts = tuple(dict.fromkeys(goal_types))
        direct_answer = goal_types == ("conversation.social_reply",)
        scope_intent = (
            _direct_answer_scope_intent(resolved)
            if direct_answer
            else _scope_intent(envelope, resolved)
        )
        if not self._authorized_scope_enabled:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                report_request=(
                    report_resolution.request if report_resolution is not None else None
                ),
                reason_codes=("AUTHORIZED_SCOPE_DISABLED",),
                missing_requirements=("authorized_scope",),
            )

        # Use the same request-pinned registry as entity resolution. Creating a
        # static adapter prevents a concurrent publish from widening/narrowing
        # this request's ScopeGrant after the envelope was frozen.
        issued_at = self._clock()
        grant = AuthorizedScopeService(
            registry,
            temporary_attachment_scope_resolver=self._temporary_attachment_scope_resolver,
            attachment_full_text_analysis_enabled=(self._attachment_full_text_analysis_enabled),
            attachment_targeted_retrieval_enabled=(self._attachment_targeted_retrieval_enabled),
        ).authorize(
            envelope=envelope,
            goal_types=goal_types,
            resolved=resolved,
            grant_id=self._grant_id_factory(),
            issued_at=issued_at,
            lf_subject_ref=lf_subject_ref,
        )
        if self._resource_authorization_runtime is not None:
            try:
                runtime_authorization = self._resource_authorization_runtime.decorate(
                    envelope=envelope,
                    grant=grant,
                    issued_at=issued_at,
                )
            except RuntimeResourceAuthorizationUnavailable as exc:
                denied_grant = grant.model_copy(
                    update={
                        "authorized_goal_types": (),
                        "authorized_capability_ids": (),
                        "authorized_source_ids": (),
                        "authorized_entity_ids": (),
                        "knowledge_base_ids": (),
                        "document_ids": (),
                        "attachment_refs": (),
                        "row_policy_refs": (),
                        "field_policy_refs": (),
                        "scope_outcome": "denied",
                        "limitation_codes": (),
                        "denied_reason_codes": (str(exc),),
                    }
                )
                return GoalRoutingResult(
                    status="reject",
                    handling_action="reject",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    grant=denied_grant,
                    report_request=(
                        report_resolution.request if report_resolution is not None else None
                    ),
                    reason_codes=(str(exc),),
                )
            grant = runtime_authorization.grant
        if isinstance(envelope, QueryEnvelopeV2):
            if self._historical_analysis_authorizer is None:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unavailable",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                )
            try:
                grant, _artifact = self._historical_analysis_authorizer.authorize(
                    envelope=envelope,
                    base_grant=grant,
                )
            except HistoricalAnalysisRoutingAuthorizationUnavailable:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unavailable",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                )
            report_resolution = self._report_request_resolver.resolve(
                envelope=envelope,
                authorized_scope_grant=grant,
            )
            if report_resolution.status != "resolved":
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unavailable",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                )
        _record_grant(lineage, grant)
        if self._resource_authorization_runtime is not None:
            _record_shadow_authorization(
                lineage,
                grant=grant,
                comparison=runtime_authorization.shadow_comparison,
                error=runtime_authorization.shadow_error,
            )
        compatibility = _execution_compatibility(goal_types)
        decision = decide_query_handling(
            candidate=candidate,
            goal_mapping=GoalMappingFacts(
                goal_types=goal_type_facts,
                mapping_origin=mapping_origin,
                all_registered=True,
                dag_valid=True,
            ),
            slot_resolution=SlotResolutionFacts(),
            execution_compatibility=compatibility,
            policy_access=PolicyAccessFacts(
                outcome=grant.scope_outcome,
                reason_codes=(
                    grant.denied_reason_codes
                    if grant.scope_outcome == "denied"
                    else grant.limitation_codes
                ),
            ),
        )
        if decision.action in {"reject", "unsupported"}:
            return GoalRoutingResult(
                status="reject",
                handling_action=decision.action,
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                grant=grant if decision.action == "reject" else None,
                report_request=(
                    report_resolution.request if report_resolution is not None else None
                ),
                reason_codes=decision.reason_codes,
            )
        return GoalRoutingResult(
            status="proceed",
            handling_action=decision.action,
            candidate=candidate,
            resolved=resolved,
            goals=goals,
            scope_intent=scope_intent,
            grant=grant,
            report_request=(report_resolution.request if report_resolution is not None else None),
            reason_codes=tuple(
                dict.fromkeys(
                    [
                        *fallback_reason,
                        *preference_reason,
                        *resolved.deterministic_rule_hits,
                        *resolved.candidate_conflicts,
                        *grant.limitation_codes,
                        *decision.reason_codes,
                    ]
                )
            ),
        )

    def _prepare_candidate(
        self,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        preference: RoutingPreferenceDecision,
    ) -> (
        tuple[
            UnderstandingCandidate,
            tuple[str, ...],
            str | None,
            bool,
            ReportRequestResolution | None,
        ]
        | GoalRoutingResult
    ):
        """Prepare semantic candidates; execution IDs never enter this boundary."""
        if isinstance(envelope, QueryEnvelopeV2) and not (
            self._governed_standard_reports_v1_enabled
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unavailable",
                reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
            )
        attachment_context_requested = bool(envelope.requested_resources.attachment_refs)
        fallback_reason: tuple[str, ...] = ()
        fixed_report_scope = False
        report_resolution: ReportRequestResolution | None = None
        if attachment_context_requested:
            # Attachment ownership and session binding are validated by the
            # API before Query Routing. Keep temporary attachments out of the
            # governed KB/business scope. The disabled flag keeps the existing
            # no-tools answer path; the enabled flag emits the native temporary
            # attachment Goal without selecting a capability. The ContextPacket
            # may contain complete bounded attachment context, which is
            # intentionally larger than the routing candidate contract. Route
            # on the original user query so attachment bytes cannot overflow or
            # steer the Goal candidate; the full context remains available to
            # generation.
            lf_selection = None
            fixed_sales_report = None
            candidate = _attachment_analysis_candidate(
                envelope.query_input.raw_query,
                full_text_analysis_enabled=self._attachment_full_text_analysis_enabled,
                targeted_retrieval_enabled=self._attachment_targeted_retrieval_enabled,
            )
            fallback_reason = (
                ("ATTACHMENT_TARGETED_RETRIEVAL_ROUTED",)
                if candidate.task_candidate == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                else ("ATTACHMENT_FULL_TEXT_ANALYSIS_ROUTED",)
                if self._attachment_full_text_analysis_enabled
                else ("ATTACHMENT_CONTEXT_DIRECT_ANALYSIS",)
            )
        else:
            candidate = None
            lf_selection = None
            fixed_sales_report = None
            # An explicitly selected knowledge workspace owns the request's
            # resource scope.  Do not preselect an LF metric merely because a
            # document field happens to contain a label such as “销售总额”.
            # Otherwise the later knowledge-goal override leaves the LF
            # DataProfile/SourceBinding versions on the ScopeGrant, which
            # cannot match this request's knowledge-runtime snapshot.
            if isinstance(envelope, QueryEnvelopeV2):
                requested = VersionedArtifactRefV1.model_validate(
                    envelope.requested_analysis_output_ref.model_dump(mode="json")
                )
                request = AdHocReportRequestV1(authorized_analysis_output_ref=requested)
                report_resolution = ReportRequestResolution(
                    status="resolved",
                    request=request,
                    report_scope_ref=(f"slot:report_scope:{canonical_sha256(request)[:24]}"),
                    reason_code="GOVERNED_AD_HOC_REPORT_STRUCTURALLY_RESOLVED",
                )
                candidate = _ad_hoc_report_candidate(packet.effective_query)
                fallback_reason = ("GOVERNED_AD_HOC_REPORT_STRUCTURALLY_RESOLVED",)
            elif self._governed_standard_reports_v1_enabled and (
                preference.constraint != "knowledge" or isinstance(envelope, QueryEnvelopeV2)
            ):
                report_resolution = self._report_request_resolver.resolve(envelope=envelope)
                if report_resolution.status == "clarify":
                    return GoalRoutingResult(
                        status="clarify",
                        handling_action="clarify",
                        reason_codes=tuple(filter(None, (report_resolution.reason_code,))),
                        missing_requirements=(
                            report_resolution.missing_requirement or "report_scope",
                        ),
                    )
                if report_resolution.status == "unsupported":
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=(report_resolution.reason_code or "REPORT_NOT_SUPPORTED",),
                    )
                if report_resolution.status == "deferred":
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unavailable",
                        reason_codes=(
                            report_resolution.reason_code
                            or REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
                        ),
                    )
                if report_resolution.status == "not_report":
                    report_resolution = None
                elif report_resolution.status == "resolved":
                    request = report_resolution.request
                    if not isinstance(request, StandardReportRequestV1):
                        raise ValueError("ad hoc reports require an authorized V2 scope grant")
                    candidate = _governed_sales_report_candidate(
                        packet.effective_query,
                        request,
                    )
                    fallback_reason = (report_resolution.reason_code or "",)

            if candidate is None:
                candidate = self._understanding.understand(packet)
            if preference.constraint != "knowledge" and report_resolution is None:
                try:
                    lf_selection = select_lf_metric_intent(packet.effective_query)
                except LfAnalyticsRequestRejected as exc:
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=(exc.code,),
                    )
                fixed_sales_report = requests_lf_fixed_sales_monthly_report(packet.effective_query)
                if lf_selection is not None:
                    candidate = _fallback_candidate(
                        goal_type="business.descriptive_analysis",
                        objective="Run one approved governed LF metric query",
                        query=packet.effective_query,
                        workspace="business",
                    )
                elif fixed_sales_report:
                    candidate = _fixed_sales_monthly_candidate(packet.effective_query)
                    fixed_report_scope = True
        subject_ref = (
            lf_selection.subject_ref
            if lf_selection is not None
            else "sales_order"
            if fixed_sales_report or report_resolution is not None
            else None
        )
        return candidate, fallback_reason, subject_ref, fixed_report_scope, report_resolution

    def _build_goals(
        self,
        *,
        request_id: str,
        candidate: UnderstandingCandidate,
        resolved: ResolvedUnderstanding,
        attachment_refs: tuple[str, ...],
    ) -> tuple[GoalSpec, ...] | tuple[str, ...]:
        definitions: dict[str, GoalDefinition] = {}
        for item in candidate.goal_candidates:
            if item.confidence < 0.6:
                return ("semantic_understanding",)
            try:
                definitions[item.candidate_id] = self._goal_registry.require(item.goal_type)
            except KeyError:
                return ("registered_goal",)

        available_slot_types = {
            ref.split(":", maxsplit=2)[1]
            for ref in resolved.resolved_slot_refs
            if ref.startswith("slot:") and ref.count(":") == 2
        }
        missing = tuple(
            dict.fromkeys(
                slot_type
                for item in candidate.goal_candidates
                for slot_type in definitions[item.candidate_id].blocking_slot_types
                if slot_type not in available_slot_types
            )
        )
        if missing:
            return missing

        goal_ids = {
            item.candidate_id: _stable_id("goal", request_id, item.candidate_id)
            for item in candidate.goal_candidates
        }
        time_scope = _time_scope(resolved)
        goals: list[GoalSpec] = []
        for item in candidate.goal_candidates:
            definition = definitions[item.candidate_id]
            requirements = tuple(
                EvidenceRequirement(
                    requirement_id=_stable_id(
                        "evidence-requirement",
                        goal_ids[item.candidate_id],
                        evidence_kind,
                    ),
                    evidence_kind=evidence_kind,
                    subject_refs=(
                        attachment_refs
                        if evidence_kind == "temporary_attachment"
                        else tuple(entity.entity_id for entity in resolved.entity_refs)
                    ),
                    time_scope=time_scope,
                )
                for evidence_kind in definition.required_evidence_kinds
            )
            relevant_slots = tuple(
                ref
                for ref in resolved.resolved_slot_refs
                if ref.split(":", maxsplit=2)[1] in definition.blocking_slot_types
            )
            goals.append(
                GoalSpec(
                    goal_id=goal_ids[item.candidate_id],
                    ordinal=item.ordinal,
                    domain=definition.domain,
                    goal_type=item.goal_type,
                    objective=item.objective,
                    standalone_query=item.standalone_query,
                    entity_refs=tuple(entity.entity_id for entity in resolved.entity_refs),
                    resolved_slot_refs=relevant_slots,
                    evidence_requirements=requirements,
                    depends_on_goal_ids=tuple(
                        goal_ids[dependency_id] for dependency_id in item.depends_on_candidate_ids
                    ),
                    confidence=item.confidence,
                    reason_codes=tuple(
                        dict.fromkeys(
                            [
                                *resolved.deterministic_rule_hits,
                                *resolved.candidate_conflicts,
                            ]
                        )
                    ),
                )
            )
        return tuple(goals)


class _SourceBindingAdapter:
    def __init__(self, registry: AgentRunRegistry, *, source_id: str | None = None) -> None:
        self._registry = registry
        self._source_id = source_id

    def resolve(self, workspace: str):
        if self._source_id is not None:
            source = self._registry.enabled_source(self._source_id)
            if workspace not in {"business", "hybrid"} or source is None:
                return None
            return SourceBindingReference(binding_id=self._source_id, status="enabled")
        return self._registry.analytics_binding(workspace)


def _deterministic_fallback(
    packet: ContextPacket,
    envelope: QueryEnvelope,
    preference: RoutingPreferenceDecision,
) -> UnderstandingCandidate | None:
    if packet.query_plan.action == "memory_read":
        return _fallback_candidate(
            goal_type="conversation.history_recall",
            objective="Recall selected conversation history",
            query=packet.effective_query,
            workspace="knowledge",
        )
    if preference.constraint == "knowledge":
        return _knowledge_candidate(packet.effective_query)
    if preference.constraint == "business_identifier":
        if _has_unresolved_composite_intent(packet.effective_query):
            return None
        return _business_identifier_candidate(
            packet.effective_query,
            preference.business_identifier or "",
        )

    # The UI's default is ``workspace_preference=auto``.  A transient semantic
    # provider failure must not turn an otherwise ordinary, unscoped knowledge
    # question into a terminal clarification.  Route it through the existing
    # knowledge Goal instead: AuthorizedScopeService will still intersect the
    # actor's role with the request-pinned enabled sources before any retrieval
    # can occur.  This does not manufacture a resource selection or widen a
    # previous grant.
    if envelope.workspace_preference == "auto":
        if "no_retrieval" in packet.query_plan.reason_tags:
            return _conversation_candidate(packet.effective_query)
        return _knowledge_candidate(packet.effective_query)

    slots = extract_slots(packet.effective_query)
    business_identifier = (
        slots.order_number or slots.express_no or slots.brand_number or slots.driver_name
    )
    if not business_identifier:
        requested = envelope.requested_resources
        explicit_knowledge_scope = envelope.workspace_preference == "knowledge" or bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        if not explicit_knowledge_scope:
            return None
        return _knowledge_candidate(packet.effective_query)
    return _business_identifier_candidate(packet.effective_query, business_identifier)


def _is_classified_candidate(candidate: UnderstandingCandidate) -> bool:
    return candidate.confidence >= 0.6 and bool(candidate.intent_families)


def _can_preserve_unresolved_knowledge_term(
    *,
    candidate: UnderstandingCandidate,
    envelope: QueryEnvelope,
    registry: GoalRegistry,
) -> bool:
    """Keep unregistered words as retrieval text in a governed KB scope.

    Entity resolution remains fail-closed for business/conversation Goals. A
    pure knowledge Goal has no entity slot requirement. Its concrete selection
    or server-owned all-authorized knowledge scope is frozen in QueryEnvelope,
    so an unregistered policy/product term cannot broaden the authorized read
    boundary.
    """

    requested = envelope.requested_resources
    has_concrete_scope = bool(
        requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
    )
    has_server_authorized_scope = requested.selection_mode == "all_authorized"
    if not (has_concrete_scope or has_server_authorized_scope):
        return False
    if not candidate.goal_candidates:
        return False
    try:
        definitions = tuple(registry.require(goal.goal_type) for goal in candidate.goal_candidates)
    except KeyError:
        return False
    return all(
        definition.domain == "knowledge" and "entity" not in definition.blocking_slot_types
        for definition in definitions
    )


def _taxonomy_candidate(
    candidate: UnderstandingCandidate,
    query: str,
) -> UnderstandingCandidate | None:
    goal_types = mapped_goal_types(candidate.intent_families, candidate.intent_subtypes)
    if not goal_types:
        return None

    dependencies: tuple[str, ...] = ()
    goals: list[GoalUnderstandingCandidate] = []
    for ordinal, goal_type in enumerate(goal_types, start=1):
        candidate_id = f"taxonomy-{ordinal}"
        if goal_type == "delivery.report_request" and goals:
            dependencies = (goals[-1].candidate_id,)
        goals.append(
            GoalUnderstandingCandidate(
                candidate_id=candidate_id,
                ordinal=ordinal,
                goal_type=goal_type,
                objective=candidate.task_candidate,
                standalone_query=query,
                entity_mentions=tuple(candidate.entity_mentions),
                time_expression=candidate.time_expression,
                depends_on_candidate_ids=dependencies,
                confidence=candidate.confidence,
            )
        )
    return candidate.model_copy(update={"goal_candidates": tuple(goals)})


def _has_unresolved_composite_intent(query: str) -> bool:
    """Return whether a deterministic slot covers only part of the request.

    A governed identifier proves which business record is in scope, but it
    cannot prove what a second coordinated clause is asking the execution
    layer to do. When semantic understanding is unavailable, executing only
    the identifier lookup would be a silent partial success.
    """

    return bool(_COMPOSITE_INTENT_RE.search(query))


def _knowledge_candidate(query: str) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="knowledge.question_answer",
        objective="Answer from the explicitly selected governed knowledge scope",
        query=query,
        workspace="knowledge",
    )


def _conversation_candidate(query: str) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="conversation.social_reply",
        objective="Answer a no-retrieval general conversation turn",
        query=query,
        workspace="general_chat",
    )


def _attachment_analysis_candidate(
    query: str,
    *,
    full_text_analysis_enabled: bool,
    targeted_retrieval_enabled: bool,
) -> UnderstandingCandidate:
    strategy = select_attachment_query_strategy(query)
    targeted = (
        full_text_analysis_enabled
        and targeted_retrieval_enabled
        and strategy.strategy == "targeted"
    )
    return _fallback_candidate(
        goal_type=(
            TEMPORARY_ATTACHMENT_TARGETED_GOAL
            if targeted
            else TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
            if full_text_analysis_enabled
            else "conversation.social_reply"
        ),
        objective=(
            "Answer a bounded question from the validated temporary chat attachment"
            if targeted
            else "Analyze the validated temporary chat attachment through governed evidence"
            if full_text_analysis_enabled
            else "Analyze the validated temporary chat attachment"
        ),
        query=query,
        workspace="knowledge",
    )


def _business_identifier_candidate(
    query: str,
    business_identifier: str,
) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="business.order.lookup",
        objective="Look up the explicitly identified business record",
        query=query,
        workspace="business",
        slot=SlotCandidate(
            slot_type="business_identifier",
            value=business_identifier,
        ),
    )


def _apply_business_identifier_constraint(
    *,
    candidate: UnderstandingCandidate,
    query: str,
    business_identifier: str,
    registry: GoalRegistry,
) -> tuple[UnderstandingCandidate, str]:
    """Protect the deterministic slot without discarding semantic goals.

    The identifier is authoritative, but it is not a top-level route. Compound
    requests may still contain knowledge, analysis or delivery goals. Replacing
    the complete semantic candidate here silently downgraded those requests to
    a single order lookup.
    """

    if not candidate.goal_candidates:
        return (
            _business_identifier_candidate(query, business_identifier),
            "DETERMINISTIC_GOAL_FALLBACK",
        )

    protected_slot = SlotCandidate(
        slot_type="business_identifier",
        value=business_identifier,
    )
    goals = list(candidate.goal_candidates)
    order_goal_index = next(
        (index for index, goal in enumerate(goals) if goal.goal_type == "business.order.lookup"),
        None,
    )
    if order_goal_index is not None:
        order_goal = goals[order_goal_index]
        goals[order_goal_index] = order_goal.model_copy(
            update={
                "slot_candidates": (
                    protected_slot,
                    *(
                        slot
                        for slot in order_goal.slot_candidates
                        if slot.slot_type != "business_identifier"
                    ),
                )
            }
        )
        reason = "DETERMINISTIC_SLOT_CONSTRAINED"
    else:
        candidate_id = "deterministic-business-identifier"
        existing_ids = {goal.candidate_id for goal in goals}
        suffix = 2
        while candidate_id in existing_ids:
            candidate_id = f"deterministic-business-identifier-{suffix}"
            suffix += 1
        goals = [
            GoalUnderstandingCandidate(
                candidate_id=candidate_id,
                ordinal=1,
                goal_type="business.order.lookup",
                objective="Look up the explicitly identified business record",
                standalone_query=query,
                slot_candidates=(protected_slot,),
                confidence=1.0,
            ),
            *[goal.model_copy(update={"ordinal": goal.ordinal + 1}) for goal in goals],
        ]
        reason = "DETERMINISTIC_GOAL_AUGMENTED"

    domains: set[str] = set()
    for goal in goals:
        try:
            domains.add(registry.require(goal.goal_type).domain)
        except KeyError:
            continue
    workspace = candidate.workspace_candidate
    if "business" in domains and "knowledge" in domains:
        workspace = "hybrid"
    elif domains == {"business"}:
        workspace = "business"

    return (
        candidate.model_copy(
            update={
                "workspace_candidate": workspace,
                "goal_candidates": tuple(goals),
            }
        ),
        reason,
    )


def _candidate_requests_business(
    candidate: UnderstandingCandidate,
    registry: GoalRegistry,
) -> bool:
    if candidate.workspace_candidate in {"business", "hybrid"}:
        return True
    goal_types = tuple(goal.goal_type for goal in candidate.goal_candidates)
    if not goal_types:
        goal_types = mapped_goal_types(
            candidate.intent_families,
            candidate.intent_subtypes,
        )
    for goal_type in goal_types:
        try:
            if registry.require(goal_type).domain == "business":
                return True
        except KeyError:
            continue
    return False


def _fallback_candidate(
    *,
    goal_type: str,
    objective: str,
    query: str,
    workspace: Literal["knowledge", "business", "general_chat"],
    slot: SlotCandidate | None = None,
) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate=workspace,
        task_candidate=goal_type,
        capability_candidates=[],
        goal_candidates=(
            GoalUnderstandingCandidate(
                candidate_id="deterministic-fallback",
                ordinal=1,
                goal_type=goal_type,
                objective=objective,
                standalone_query=query,
                slot_candidates=(slot,) if slot else (),
                confidence=1.0,
            ),
        ),
        desired_output="answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=1.0,
    )


def _fixed_sales_monthly_candidate(query: str) -> UnderstandingCandidate:
    metric_goals = (
        ("sales-order-count", "销售订单数"),
        ("sales-amount-total", "销售总额"),
        ("sales-actual-payable", "实际应付金额"),
    )
    goals = tuple(
        GoalUnderstandingCandidate(
            candidate_id=candidate_id,
            ordinal=ordinal,
            goal_type="business.descriptive_analysis",
            objective=f"按固定销售月报口径计算{label}",
            standalone_query=f"{query}；指标：{label}；按月趋势",
            confidence=1.0,
        )
        for ordinal, (candidate_id, label) in enumerate(metric_goals, start=1)
    )
    dependency_ids = tuple(item.candidate_id for item in goals)
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="fixed_sales_monthly_report",
        capability_candidates=[],
        goal_candidates=(
            *goals,
            GoalUnderstandingCandidate(
                candidate_id="sales-monthly-report",
                ordinal=4,
                goal_type="delivery.report_request",
                objective="从三个已验证销售指标生成固定销售月报",
                standalone_query=query,
                depends_on_candidate_ids=dependency_ids,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode="analysis_and_report",
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type="sales_monthly_v1",
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        confidence=1.0,
    )


def _governed_sales_report_candidate(
    query: str,
    request: StandardReportRequestV1,
) -> UnderstandingCandidate:
    """Build the phase-one sales report DAG from a resolved request."""

    labels = {"day": "日报", "week": "周报", "month": "月报"}
    label = labels[request.main_period.period_type]
    period_expression = (
        f"{request.main_period.period_start.isoformat()}至"
        f"{request.main_period.period_end.isoformat()}"
    )
    metric_goals = (
        ("sales-order-count", "销售订单数"),
        ("sales-amount-total", "销售总额"),
        ("sales-actual-payable", "实际应付金额"),
    )
    goals = tuple(
        GoalUnderstandingCandidate(
            candidate_id=candidate_id,
            ordinal=ordinal,
            goal_type="business.descriptive_analysis",
            objective=f"按治理销售{label}口径计算{metric_label}",
            standalone_query=f"{query}；指标：{metric_label}；期间：{period_expression}",
            time_expression=period_expression,
            confidence=1.0,
        )
        for ordinal, (candidate_id, metric_label) in enumerate(metric_goals, start=1)
    )
    dependency_ids = tuple(item.candidate_id for item in goals)
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate=f"governed_sales_{request.main_period.period_type}_report",
        capability_candidates=[],
        time_expression=period_expression,
        goal_candidates=(
            *goals,
            GoalUnderstandingCandidate(
                candidate_id="sales-standard-report",
                ordinal=4,
                goal_type="delivery.report_request",
                objective=f"从三个已验证销售指标生成治理销售{label}",
                standalone_query=query,
                depends_on_candidate_ids=dependency_ids,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode="analysis_and_report",
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type=(f"{request.report_family_id}:{request.main_period.period_type}"),
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        report_kind="standard",
        report_family=request.report_family_id,
        report_period=period_expression,
        period_mode=request.period_mode,
        confidence=1.0,
    )


def _bind_fixed_sales_monthly_report_scope(
    resolved: ResolvedUnderstanding,
) -> ResolvedUnderstanding:
    """Bind the one report scope selected by the deterministic LF matcher."""

    scope_ref = _stable_id(
        "slot:report_scope",
        "fixed_sales_monthly",
        "sales_order",
    )
    return resolved.model_copy(
        update={
            "resolved_slot_refs": [*resolved.resolved_slot_refs, scope_ref],
            "deterministic_rule_hits": [
                *resolved.deterministic_rule_hits,
                "FIXED_SALES_MONTHLY_REPORT_SCOPE",
            ],
        }
    )


def _bind_governed_report_scope(
    resolved: ResolvedUnderstanding,
    resolution: ReportRequestResolution,
) -> ResolvedUnderstanding:
    """Bind the opaque scope emitted by the deterministic report resolver."""

    if resolution.status != "resolved" or resolution.report_scope_ref is None:
        raise ValueError("governed report scope requires a resolved report request")
    return resolved.model_copy(
        update={
            "resolved_slot_refs": [
                *resolved.resolved_slot_refs,
                resolution.report_scope_ref,
            ],
            "deterministic_rule_hits": [
                *resolved.deterministic_rule_hits,
                resolution.reason_code or "GOVERNED_REPORT_SCOPE_RESOLVED",
            ],
        }
    )


def _scope_intent(envelope: QueryEnvelope, resolved: ResolvedUnderstanding) -> ScopeIntent:
    requested = envelope.requested_resources
    explicitly_selected = bool(
        requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
    )
    derivation: Literal["explicit_user_selection", "deterministic_slot", "llm_candidate"] = (
        "explicit_user_selection"
        if explicitly_selected
        else "deterministic_slot"
        if resolved.resolved_slot_refs
        else "llm_candidate"
    )
    values = dict(
        requested_resource_refs=requested,
        inferred_entity_refs=tuple(entity.entity_id for entity in resolved.entity_refs),
        time_scope=_time_scope(resolved),
        metadata_filter_candidates=(),
        derivation=derivation,
    )
    if isinstance(envelope, QueryEnvelopeV2):
        return ScopeIntentV2(
            **values,
            resolved_analysis_output_ref=envelope.requested_analysis_output_ref,
        )
    return ScopeIntent(**values)


def _ad_hoc_report_candidate(query: str) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="governed_ad_hoc_report",
        capability_candidates=[],
        goal_candidates=(
            GoalUnderstandingCandidate(
                candidate_id="ad-hoc-report",
                ordinal=1,
                goal_type="delivery.report_request",
                objective="Create a governed report from one selected verified Analysis output",
                standalone_query=query,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode="analysis_and_report",
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type="ad_hoc",
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        report_kind="ad_hoc",
        analysis_reference_candidate="server_selected_exact_analysis_output",
        confidence=1.0,
    )


def _direct_answer_scope_intent(resolved: ResolvedUnderstanding) -> ScopeIntent:
    return ScopeIntent(
        requested_resource_refs=RequestedResources(),
        inferred_entity_refs=(),
        time_scope=None,
        metadata_filter_candidates=(),
        derivation="llm_candidate",
    )


def _time_scope(resolved: ResolvedUnderstanding) -> str | None:
    if resolved.time_range is None:
        return None
    return f"{resolved.time_range.start.isoformat()}/{resolved.time_range.end.isoformat()}"


def _time_reference_date(
    envelope: QueryEnvelope,
    candidate: UnderstandingCandidate,
    *,
    source_reference_date: date,
) -> tuple[date, str | None]:
    """Choose the governed clock for the selected semantic domain.

    Business analytics remains relative to the source cutoff. Knowledge
    documents such as daily notes are relative to the request timestamp in the
    user's declared timezone; using a business-data cutoff here made "昨天"
    drift several days behind the actual request.
    """

    if candidate.workspace_candidate != "knowledge":
        return source_reference_date, None
    request_timezone, reason_code = _request_timezone(envelope.query_input.timezone)
    local_date = envelope.request_context.received_at.astimezone(request_timezone).date()
    return local_date, reason_code


def _request_timezone(name: str) -> tuple[tzinfo, str | None]:
    """Resolve an IANA zone without letting missing host tzdata crash routing.

    The packaged IANA database is authoritative. A fixed offset is safe only
    for the small set of configured zones that do not use DST. Other missing
    zones fail closed so Query Routing can request correction instead of
    silently calculating the wrong date.
    """

    try:
        return ZoneInfo(name), None
    except ZoneInfoNotFoundError as exc:
        fallback = _FIXED_OFFSET_TIMEZONES.get(name)
        if fallback is None:
            raise _RequestTimezoneUnavailable(name) from exc
        return fallback, "TIMEZONE_FIXED_OFFSET_FALLBACK"


def _stable_id(prefix: str, *values: str) -> str:
    digest = hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"


def _record_candidate(
    lineage: TraceLineageRecorder | None,
    candidate: UnderstandingCandidate,
) -> None:
    if lineage is None:
        return
    lineage.record(
        "understanding.candidate.created",
        LineageProjection(
            schema="understanding_candidate",
            hash=f"sha256:{canonical_sha256(candidate)}",
            count=len(candidate.goal_candidates),
            reason="UNDERSTANDING_RESOLVED",
        ),
    )


def _record_resolved(
    lineage: TraceLineageRecorder | None,
    resolved: ResolvedUnderstanding,
) -> None:
    if lineage is None:
        return
    safe_projection = {
        "resolved_slot_refs": sorted(resolved.resolved_slot_refs),
        "deterministic_rule_hits": sorted(resolved.deterministic_rule_hits),
        "candidate_conflicts": sorted(resolved.candidate_conflicts),
        "entity_count": len(resolved.entity_refs),
    }
    lineage.record(
        "slots.resolved",
        LineageProjection(
            schema="resolved_slots",
            hash=f"sha256:{canonical_sha256(safe_projection)}",
            count=len(resolved.resolved_slot_refs),
            reason="SLOTS_RESOLVED",
        ),
    )


def _record_grant(
    lineage: TraceLineageRecorder | None,
    grant: AuthorizedScopeGrant,
) -> None:
    if lineage is None:
        return
    lineage.record(
        "scope.authorized",
        LineageProjection(
            schema="authorized_scope",
            hash=f"sha256:{grant.grant_hash}",
            ref=f"scope:{grant.grant_hash[:24]}",
            count=len(grant.authorized_goal_types),
            reason="SCOPE_AUTHORIZED",
            # A policy denial is a valid routing outcome, not a failed stage.
            # The final RoutePlan/Comparison records carry the disposition.
            status="ok",
        ),
    )


def _record_shadow_authorization(
    lineage: TraceLineageRecorder | None,
    *,
    grant: AuthorizedScopeGrant,
    comparison,
    error: str | None,
) -> None:
    if lineage is None or grant.authorization_mode != "shadow":
        return
    if error is not None:
        projection = LineageProjection(
            schema="route_shadow_comparison",
            hash=f"sha256:{grant.grant_hash}",
            ref="authorization:shadow-error",
            count=0,
            authorization_mode="shadow",
            authorization_revision=grant.authorization_revision,
            v1_resource_count=len(grant.knowledge_base_ids),
            difference_reason_codes="SHADOW_AUTHORIZATION_ERROR",
            reason="SHADOW_AUTHORIZATION_ERROR",
            status="ok",
        )
    else:
        assert comparison is not None
        differences = comparison.differences
        same = sum(1 for item in differences if item.kind.value == "SAME")
        v2_only = sum(1 for item in differences if item.kind.value == "V2_ONLY")
        legacy_only = sum(1 for item in differences if item.kind.value == "LEGACY_ONLY")
        reason_codes = ",".join(sorted({item.reason for item in differences}))
        projection = LineageProjection(
            schema="route_shadow_comparison",
            hash=f"sha256:{grant.grant_hash}",
            ref="authorization:shadow",
            count=len(differences),
            authorization_mode="shadow",
            authorization_revision=grant.authorization_revision,
            v1_resource_count=len(comparison.v1_knowledge_base_ids),
            v2_resource_count=len(comparison.v2.knowledge_base_ids()),
            same_count=same,
            v2_only_count=v2_only,
            legacy_only_count=legacy_only,
            difference_reason_codes=reason_codes or "NONE",
            reason="SHADOW_COMPARED",
            status="ok",
        )
    lineage.record("route.shadow.compared", projection)
