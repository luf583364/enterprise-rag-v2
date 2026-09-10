"""Compose and validate immutable RoutePlan revisions from QR-08 results."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.application.analysis_directive_service import (
    AnalysisDirectiveService,
    validate_analysis_directive_v2_sidecar,
)
from app.application.goal_routing_service import GoalRoutingResult, GoalRoutingService
from app.application.route_clarification_service import (
    IssuedPendingRouteState,
    RouteClarificationService,
    clarification_focus,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.observability.lineage import LineageProjection, TraceLineageRecorder
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import (
    PendingRouteResume,
    PendingRouteState,
    PendingRouteStateUnavailable,
)
from app.domain.query_routing.query_handling_policy import (
    SEMANTIC_UNDERSTANDING_UNAVAILABLE,
)
from app.domain.query_routing.query_envelope import (
    DeliveryPreference,
    QueryEnvelope,
    QueryEnvelopeV2,
    RequestedResources,
)
from app.domain.query_routing.route_plan import (
    ClarificationRequest,
    PolicySummary,
    QueryResolution,
    RejectionDecision,
    RequestRef,
    REPORT_REQUEST_GOAL_TYPE,
    RoutePlan,
    RoutePlanV2,
    RoutePlanLineage,
    RouteScope,
    RouteScopeV2,
    ScopeIntent,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class RoutePlanningResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    status: Literal["disabled", "planned", "failed"]
    plan: RoutePlan | None = None
    grant: AuthorizedScopeGrant | None = None
    pending_state: PendingRouteState | None = None
    analysis_directive_decision: AnalysisDirectiveDecision | None = None
    analysis_directive: AnalysisDirective | None = None
    analysis_directive_decision_v2: AnalysisDirectiveDecisionV2 | None = None
    analysis_directive_v2: AnalysisDirectiveV2 | None = None
    reason_codes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _analysis_directive_matches_decision(self) -> "RoutePlanningResult":
        if self.analysis_directive_decision is None:
            if self.analysis_directive is not None:
                raise ValueError("Analysis Directive requires its Routing decision")
        else:
            ready = self.analysis_directive_decision.outcome == "ready"
            if ready != (self.analysis_directive is not None):
                raise ValueError("ready Analysis decision must carry its request-local artifact")
            if (
                self.analysis_directive is not None
                and self.analysis_directive_decision.directive_ref
                != self.analysis_directive.to_ref()
            ):
                raise ValueError("Analysis Directive ref/hash mismatch")
        if self.analysis_directive_decision_v2 is None:
            if self.analysis_directive_v2 is not None:
                raise ValueError("V2 Analysis Directive requires its Routing decision")
            return self
        if self.plan is None:
            raise ValueError("V2 Analysis sidecar requires its request-local RoutePlan")
        validate_analysis_directive_v2_sidecar(
            self.plan,
            self.analysis_directive_decision_v2,
            self.analysis_directive_v2,
        )
        return self


class RoutePlanService:
    """The only QR-08 result -> RoutePlan composition boundary."""

    def __init__(
        self,
        *,
        goal_routing: GoalRoutingService,
        validator: RoutePlanValidator,
        clarification: RouteClarificationService | None,
        pending_enabled: bool,
        clock: Callable[[], datetime],
        analysis_directive_enabled: bool = False,
        analysis_directive_v2_enabled: bool = False,
        analysis_directive_service: AnalysisDirectiveService | None = None,
    ) -> None:
        self._goal_routing = goal_routing
        self._validator = validator
        self._clarification = clarification
        self._pending_enabled = pending_enabled
        self._clock = clock
        self._analysis_directive_enabled = analysis_directive_enabled
        self._analysis_directive_v2_enabled = analysis_directive_v2_enabled
        self._analysis_directive = analysis_directive_service or AnalysisDirectiveService()

    def plan(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume | None = None,
        lineage: TraceLineageRecorder | None = None,
    ) -> RoutePlanningResult:
        now = self._clock()
        try:
            previous = (
                self._clarification.pending_for_packet(
                    envelope=envelope,
                    packet=packet,
                    continuation=continuation,
                    now=now,
                )
                if self._pending_enabled and self._clarification is not None
                else None
            )
        except PendingRouteStateUnavailable:
            return RoutePlanningResult(
                status="failed",
                reason_codes=("PENDING_ROUTE_STATE_UNAVAILABLE",),
            )
        routed = self._goal_routing.route(packet=packet, envelope=envelope, lineage=lineage)
        if routed.status == "disabled":
            return RoutePlanningResult(status="disabled", reason_codes=routed.reason_codes)

        route_plan_id = (
            previous.route_plan_id
            if previous is not None
            else _stable_id("route-plan", envelope.request_context.request_id)
        )
        revision = previous.route_plan_revision + 1 if previous is not None else 1
        lineage_ref = RoutePlanLineage(
            caused_by_trace_id=(previous.causality_trace_id if previous is not None else None),
            resumes_pending_state_id=(previous.pending_state_id if previous is not None else None),
            previous_route_plan_id=(previous.route_plan_id if previous is not None else None),
            previous_route_plan_revision=(
                previous.route_plan_revision if previous is not None else None
            ),
        )

        if (
            routed.status == "clarify"
            and previous is not None
            and (previous.attempt >= previous.max_attempts)
        ):
            self._clarification.close(
                previous,
                reason="CLARIFICATION_ATTEMPTS_EXHAUSTED",
                now=now,
            )
            plan = self._build_plan(
                route_plan_id=route_plan_id,
                revision=revision,
                packet=packet,
                envelope=envelope,
                routed=routed,
                disposition="reject",
                lineage_ref=lineage_ref,
                rejection_code="CLARIFICATION_ATTEMPTS_EXHAUSTED",
            )
            return self._validated(plan, routed.grant, None, lineage)

        issued: IssuedPendingRouteState | None = None
        if routed.status == "clarify":
            if not self._pending_enabled or self._clarification is None:
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("PENDING_ROUTE_STATE_DISABLED",),
                )
            scope_intent = routed.scope_intent or _default_scope_intent(envelope)
            resolved_refs = (
                tuple(routed.resolved.resolved_slot_refs) if routed.resolved is not None else ()
            )
            unresolved_goals = (
                tuple(item.goal_type for item in routed.candidate.goal_candidates)
                if routed.candidate is not None
                else ()
            )
            if previous is None:
                issued = self._clarification.open(
                    envelope=envelope,
                    route_plan_id=route_plan_id,
                    route_plan_revision=revision,
                    unresolved_goal_types=unresolved_goals,
                    resolved_slot_refs=resolved_refs,
                    missing_requirements=routed.missing_requirements,
                    scope_intent=scope_intent,
                    grant_ref=routed.grant.to_ref() if routed.grant is not None else None,
                    now=now,
                )
            else:
                issued = self._clarification.advance(
                    previous,
                    envelope=envelope,
                    now=now,
                    route_plan_revision=revision,
                    missing_requirements=routed.missing_requirements,
                    resolved_slot_refs=resolved_refs,
                    scope_intent=scope_intent,
                    grant_ref=routed.grant.to_ref() if routed.grant is not None else None,
                )

        plan = self._build_plan(
            route_plan_id=route_plan_id,
            revision=revision,
            packet=packet,
            envelope=envelope,
            routed=routed,
            disposition=routed.status,
            lineage_ref=lineage_ref,
            issued=issued,
            rejection_code=(
                routed.reason_codes[0]
                if routed.status == "reject" and routed.reason_codes
                else None
            ),
        )
        if previous is not None and routed.status in {"proceed", "reject"}:
            self._clarification.close(
                previous,
                reason=(
                    "CLARIFICATION_RESOLVED"
                    if routed.status == "proceed"
                    else "CLARIFICATION_REJECTED"
                ),
                now=now,
            )
        return self._validated(
            plan,
            routed.grant,
            issued.state if issued is not None else None,
            lineage,
        )

    def _build_plan(
        self,
        *,
        route_plan_id: str,
        revision: int,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        routed: GoalRoutingResult,
        disposition: Literal["proceed", "clarify", "reject"],
        lineage_ref: RoutePlanLineage,
        issued: IssuedPendingRouteState | None = None,
        rejection_code: str | None = None,
    ) -> RoutePlan:
        grant_ref = routed.grant.to_ref() if routed.grant is not None else None
        scope_outcome = routed.grant.scope_outcome if routed.grant is not None else "denied"
        limitations = routed.grant.limitation_codes if routed.grant is not None else ()
        clarification = None
        rejection = None
        declared_missing_requirements: tuple[str, ...] = ()
        if disposition == "clarify":
            if issued is None:
                raise ValueError("clarify requires issued pending state")
            # RoutePlan v1 keeps the complete audited blocker set.  The user
            # still receives one question because safe_question is focused on
            # exactly one deterministic requirement.
            declared_missing_requirements = issued.state.missing_requirements
            focus = clarification_focus(declared_missing_requirements)
            clarification = ClarificationRequest(
                clarification_id=_stable_id(
                    "clarification",
                    issued.state.pending_state_id,
                    str(issued.state.attempt),
                ),
                pending_route_state_ref=issued.state.pending_state_id,
                missing_requirements=declared_missing_requirements,
                safe_question=focus.safe_question,
                safe_options=(),
                attempt=issued.state.attempt,
                max_attempts=issued.state.max_attempts,
                expires_at=issued.state.expires_at,
                resume_token=issued.resume_token,
            )
        elif disposition == "reject":
            code = rejection_code or "SCOPE_NOT_AVAILABLE"
            rejection = RejectionDecision(
                rejection_code=code,
                safe_message_key=_safe_rejection_message_key(code),
                retryable=code == SEMANTIC_UNDERSTANDING_UNAVAILABLE,
                audit_ref=_stable_id("audit", envelope.request_context.request_id, code),
                internal_reason_ref=_stable_id(
                    "reason",
                    envelope.request_context.request_id,
                    code,
                ),
            )

        resolved = routed.resolved
        scope_values = dict(
            scope_intent=routed.scope_intent or _default_scope_intent(envelope),
            authorized_scope_grant_ref=grant_ref,
            scope_outcome=scope_outcome,
            limitation_codes=limitations,
        )
        scope = (
            RouteScopeV2(**scope_values)
            if isinstance(envelope, QueryEnvelopeV2)
            else RouteScope(**scope_values)
        )
        plan_type = RoutePlanV2 if isinstance(envelope, QueryEnvelopeV2) else RoutePlan
        return plan_type(
            route_plan_id=route_plan_id,
            revision=revision,
            disposition=disposition,
            request_ref=RequestRef(
                request_id=envelope.request_context.request_id,
                trace_id=envelope.request_context.trace_id,
                query_envelope_hash=canonical_sha256(envelope),
                context_packet_id=packet.context_packet_id,
                context_packet_revision=envelope.conversation_context.message_store_revision,
            ),
            query_resolution=QueryResolution(
                effective_query=packet.effective_query,
                dialogue_act=packet.query_plan.relation_type,
                conversation_action=packet.query_plan.conversation_action,
                relation_type=packet.query_plan.relation_type,
                memory_selection_ref=packet.context_packet_id,
            ),
            goals=routed.goals,
            scope=scope,
            delivery_intent=_resolved_delivery_intent(envelope, routed),
            policy_summary=PolicySummary(
                semantic_confidence=(
                    routed.candidate.confidence if routed.candidate is not None else 0.0
                ),
                deterministic_rule_hits=(
                    tuple(resolved.deterministic_rule_hits) if resolved is not None else ()
                ),
                candidate_conflicts=(
                    tuple(resolved.candidate_conflicts) if resolved is not None else ()
                ),
                missing_requirements=(
                    declared_missing_requirements if disposition == "clarify" else ()
                ),
                authorization_reason_codes=routed.reason_codes,
                goal_registry_version=self._validator.registry_version,
                slot_schema_version="deterministic-slots.v1",
                policy_snapshot_version=envelope.runtime_snapshot.configuration_version,
            ),
            clarification=clarification,
            rejection=rejection,
            lineage=lineage_ref,
        )

    def _validated(
        self,
        plan: RoutePlan,
        grant: AuthorizedScopeGrant | None,
        pending: PendingRouteState | None,
        lineage: TraceLineageRecorder | None,
    ) -> RoutePlanningResult:
        validated = self._validator.validate(plan)
        directive_result = (
            self._analysis_directive.build(validated) if self._analysis_directive_enabled else None
        )
        directive_result_v2 = (
            self._analysis_directive.build_v2(validated)
            if self._analysis_directive_v2_enabled
            else None
        )
        if lineage is not None:
            plan_hash = canonical_sha256(validated)
            lineage.record(
                "route.plan.created",
                LineageProjection(
                    schema="route_plan",
                    ref=validated.route_plan_id,
                    hash=f"sha256:{plan_hash}",
                    count=len(validated.goals),
                    reason="ROUTE_PLANNED",
                    status="ok",
                ),
            )
        return RoutePlanningResult(
            status="planned",
            plan=validated,
            grant=grant,
            pending_state=pending,
            analysis_directive_decision=(
                directive_result.decision if directive_result is not None else None
            ),
            analysis_directive=(
                directive_result.directive if directive_result is not None else None
            ),
            analysis_directive_decision_v2=(
                directive_result_v2.decision if directive_result_v2 is not None else None
            ),
            analysis_directive_v2=(
                directive_result_v2.directive if directive_result_v2 is not None else None
            ),
            reason_codes=tuple(dict.fromkeys(plan.policy_summary.authorization_reason_codes)),
        )


def _default_scope_intent(envelope: QueryEnvelope) -> ScopeIntent:
    requested = envelope.requested_resources
    explicit = bool(
        requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
    )
    return ScopeIntent(
        requested_resource_refs=requested or RequestedResources(),
        derivation="explicit_user_selection" if explicit else "llm_candidate",
    )


def _resolved_delivery_intent(
    envelope: QueryEnvelope,
    routed: GoalRoutingResult,
) -> DeliveryPreference:
    """Bind report delivery to the governed Goal rather than an input hint."""

    has_report_goal = any(goal.goal_type == REPORT_REQUEST_GOAL_TYPE for goal in routed.goals)
    requested_mode = envelope.delivery_preference.mode
    mode: Literal["answer", "analysis", "report"] = (
        "report" if has_report_goal else "answer" if requested_mode == "report" else requested_mode
    )
    return envelope.delivery_preference.model_copy(update={"mode": mode})


def _safe_rejection_message_key(code: str) -> str:
    if code == SEMANTIC_UNDERSTANDING_UNAVAILABLE:
        return "route.semantic_understanding.unavailable"
    if code == "CLARIFICATION_ATTEMPTS_EXHAUSTED":
        return "route.clarification.exhausted"
    if code in {
        "CAPABILITY_NOT_AVAILABLE",
        "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",
        "GOAL_MAPPING_NOT_AVAILABLE",
    }:
        return "route.capability.not_available"
    return "route.scope.not_available"


def _stable_id(prefix: str, *values: str) -> str:
    digest = hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"
