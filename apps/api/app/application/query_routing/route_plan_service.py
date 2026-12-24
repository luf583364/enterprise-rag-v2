"""Compose and validate immutable RoutePlan revisions from QR-08 results."""

from __future__ import annotations

import hashlib
import json
from app.domain.analytics.time_model import contains_unscoped_month
from app.domain.query_routing.lf_metric_intent import has_unbound_position
from app.domain.query_routing.metric_choice import (
    MetricChoiceV1,
    MetricSelectionV1,
    metric_choice_ref,
)
from app.domain.query_routing.analysis_proposal import display_ref, verified_display
from app.domain.query_routing.semantic_task_context import (
    PendingReplyDecisionV1,
    analysis_stop_message,
)
from app.domain.agent_run.understanding import MultiGoalUnderstandingError
from app.domain.observability.sink import observe_stage
import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Literal
from uuid import uuid4
from dataclasses import dataclass, replace
from app.domain.context.query_plan import (
    ATTACHMENT_SELECTION,
    QueryPlan,
    SubjectReplySelectionUnavailable,
)

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.agent_run.material_lookup import MaterialPlan
from app.application.query_routing.material_lookup import route_material

from app.application.query_routing.analysis_directive_service import (
    AnalysisDirectiveService,
    validate_analysis_directive_v2_sidecar,
)
from app.application.query_routing.goal_routing_service import (
    GoalRoutingResult,
    GoalRoutingService,
    MultiGoalRoutingCandidateV1,
)
from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentSubjectFinalAuthorizationV1,
    MultiGoalAuthorizationUnavailable,
    MultiGoalDocumentClarificationRequiredV2,
    MultiGoalDocumentSubjectsUnresolved,
    needs_goal_document_binding,
    needs_goal_document_subject_binding,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.resource_authorization_runtime_service import (
    RuntimeResourceAuthorizationUnavailable,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
    document_subject_source_hash,
    goal_constraint_refs,
    validate_unmapped_rejection,
)
from app.application.query_routing.multi_goal_route_handoff import (
    MultiGoalRouteHandoffV1,
    MultiGoalRouteHandoffV2,
)
from app.domain.agent_run.goal_continuation import GoalContinuationReferenceReader
from app.application.query_routing.route_clarification_service import (
    analytics_metric_question,
    IssuedPendingRouteState,
    MultiGoalClarificationTransition,
    RouteClarificationService,
    SubjectReplyResolution,
    clarification_focus,
    document_identity_question,
    document_subject_question_v5,
    goal_slot_question,
    slot_clarification_target,
    _resolved_goal_states,
    _fresh_goal_grant,
    _require_goal_scope_ceiling,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalsV1, derived_subject_label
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
from app.domain.query_routing.attachment_shipment import AttachmentShipmentSelection
from app.domain.query_routing.continuation_context import (
    GoalContinuationContextV1,
    current_continuation_packet,
)
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import (
    PendingGoalStateV1,
    PendingRouteResume,
    PendingRouteState,
    PendingRouteStateConflict,
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
    PendingRouteStateUnavailable,
)
from app.domain.query_routing.query_handling_policy import (
    SEMANTIC_UNDERSTANDING_UNAVAILABLE,
)
from app.domain.query_routing.query_envelope import (
    DeliveryPreference,
    QueryEnvelope,
    has_historical_analysis_ref,
    RequestedResources,
)
from app.domain.query_routing.analysis_binding import AnalysisBindingV1
from app.domain.query_routing.route_plan import (
    ClarificationRequest,
    EvidenceRequirement,
    GoalSpecV2,
    RoutePlanV6,
    ROUTE_PLAN_V6_SCHEMA_VERSION,
    GoalSubjectRefV1,
    PolicySummary,
    QueryResolution,
    RejectionDecision,
    RequestRef,
    REPORT_REQUEST_GOAL_TYPE,
    RoutePlan,
    RoutePlanV2,
    RoutePlanV3,
    RoutePlanLineage,
    RouteScope,
    RouteScopeV2,
    RouteScopeV3,
    ScopeIntent,
    UnmappedRequirementRefV1,
)
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant, AuthorizedScopeGrantV3
from app.domain.query_routing.scope_registry_provider import ScopeRegistryVersionUnavailable
from app.domain.query_routing.subject_continuation import SubjectRoutingContextV1
from app.domain.evidence.subject_clarification import SubjectClarificationEvidenceV1

logger = logging.getLogger(__name__)
_VALIDATED_SLOT_REPLY = "validated_slot_reply"


class MultiGoalRouteCompositionUnavailable(ValueError):
    """Safe reason for an unproven v3 route; no executable plan is returned."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _query_resolution(packet: ContextPacket) -> QueryResolution:
    return QueryResolution(
        effective_query=packet.effective_query,
        dialogue_act=packet.query_plan.relation_type,
        conversation_action=packet.query_plan.conversation_action,
        relation_type=packet.query_plan.relation_type,
        memory_selection_ref=packet.context_packet_id,
    )


def _standalone_reply_packet(packet: ContextPacket, query: str) -> ContextPacket:
    """Drop the pending task's context without performing a second memory read."""
    return ContextPacket(
        context_packet_id=packet.context_packet_id,
        envelope=packet.envelope,
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            effective_query=query,
            action="pass_through",
            history_scope="none",
            relation_type="standalone",
        ),
    )


class RoutePlanningResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    status: Literal["disabled", "planned", "failed", "clarify"]
    material: MaterialPlan | None = Field(default=None, exclude_if=lambda v: v is None)
    attachment_shipment: AttachmentShipmentSelection | None = None
    mixed_manifest_hash: str | None = None
    plan: RoutePlanV3 | RoutePlan | None = None
    clarification: ClarificationRequest | None = None
    authorization_outcome: Literal["full", "partial", "denied", "unavailable"] | None = None
    grant: AuthorizedScopeGrant | None = None
    pending_state: PendingRouteState | None = None
    analysis_directive_decision: AnalysisDirectiveDecision | None = None
    analysis_directive: AnalysisDirective | None = None
    analysis_directive_decision_v2: AnalysisDirectiveDecisionV2 | None = None
    analysis_directive_v2: AnalysisDirectiveV2 | None = None
    reason_codes: tuple[str, ...] = ()
    multi_goal_handoff: MultiGoalRouteHandoffV1 | MultiGoalRouteHandoffV2 | None = None

    @model_validator(mode="after")
    def _analysis_directive_matches_decision(self) -> "RoutePlanningResult":
        if self.material is not None and (
            self.status != "planned"
            or any(
                getattr(self, key) is not None
                for key in type(self).model_fields
                if key not in {"status", "material", "reason_codes"}
            )
        ):
            raise ValueError("material lookup requires an exclusive single-goal plan")
        if isinstance(self.plan, RoutePlanV3) and (
            type(self.plan) is not RoutePlanV3
            or self.plan.disposition != "reject"
            or self.plan.goals
            or not self.plan.unmapped_requirements
            or self.plan.scope.authorized_scope_grant_ref is not None
            or self.plan.scope.scope_outcome != "denied"
            or self.grant is not None
            or self.status != "planned"
        ):
            raise ValueError("only a grant-free unmapped rejection may occupy the plan slot")
        if self.multi_goal_handoff is not None and (
            self.plan is not None
            or self.grant is not None
            or self.status not in {"planned", "clarify"}
            or self.clarification != self.multi_goal_handoff.route.clarification
        ):
            raise ValueError("multi-goal handoff cannot occupy the legacy plan/grant slots")
        if (self.status == "clarify") != (self.clarification is not None):
            raise ValueError("clarification result requires a clarification request")
        if self.status == "clarify" and self.plan is not None:
            raise ValueError("multi-goal clarification cannot enter the v1 plan slot")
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

    def context_after_reply(
        self, packet: ContextPacket, continuation: PendingRouteResume
    ) -> ContextPacket:
        """Bind the final Routing decision, not the provisional pending-reply classification."""
        handoff = self.multi_goal_handoff
        if handoff is not None and handoff.previous_pending_state is not None:
            # Slot and document resumes use the request ID as agent run ID.
            # Subject selection keeps the preflight envelope unchanged.
            previous = handoff.previous_pending_state
            resolved = handoff.packet
            expected = packet.envelope
            if resolved.mode == "clarification":
                expected = expected.model_copy(update={"agent_run_id": expected.request_id})
            if (
                previous.pending_state_id != continuation.pending_route_state_id
                or not previous.token_matches(continuation.resume_token)
                or resolved.envelope != expected
                or resolved.selected_turns
                or resolved.recent_window
                or resolved.memory_summary
                or handoff.route.request_ref.context_packet_id != resolved.context_packet_id
                or handoff.route.query_resolution != _query_resolution(resolved)
            ):
                raise ValueError("CONTINUATION_PACKET_MISMATCH")
            return resolved
        route = handoff.route if handoff else self.plan
        if (
            packet.query_plan.rule_hit == _VALIDATED_SLOT_REPLY
            and route is not None
            and route.query_resolution.conversation_action == "new_question"
        ):
            # Reconstruct independently so the Supervisor still detects a changed handoff.
            return _standalone_reply_packet(packet, packet.envelope.raw_query)
        return packet


@dataclass(frozen=True, slots=True)
class _AnalysisReview:
    """A pending edit to revalidate against the live state before merging."""

    action: Literal[
        "analysis_restatement",
        "select_metric",
        "condition_edit",
        "drop_comparison",
        "accept_proposal",
        "explain",
        "unsupported_metric",
        "period_edit",
        "explicit",
    ]
    edit: MetricSelectionV1 | PendingReplyDecisionV1 | None = None


def _choice_displayed(
    state: PendingRouteStateV2, choice: MetricChoiceV1, continuation: PendingRouteResume
) -> bool:
    receipt = continuation.displayed_metric_choice
    return bool(
        receipt and receipt.ref == metric_choice_ref(state) and receipt.question == choice.question
    )


def _pending_reply_action(
    decision: PendingReplyDecisionV1,
    *,
    query: str,
    state: PendingRouteStateV2,
    target: PendingGoalStateV1,
    continuation: PendingRouteResume,
    review: bool,
    choice: MetricChoiceV1 | None,
    displayed: AnalysisBindingV1 | None,
) -> (
    _AnalysisReview
    | Literal[
        "repeat_target",
        "blocked",
        "repeat_choice",
        "unbound_position",
        "uncertain",
        "new_question",
        "cancel",
        "supplement",
        "correct",
    ]
):
    """Decide from the checked reply and pinned context without spending a token or grant."""
    action = decision.action
    missing = target.missing_requirements
    if "analysis_restatement" in missing and action not in {"new_question", "cancel"}:
        return "repeat_target"
    if (
        review
        and not state.unmapped_requirements
        and decision.blocked_reason not in {None, "SEMANTIC_UNCERTAIN"}
    ):
        return "blocked"
    if choice and action not in {"cancel", "new_question"}:
        selection = None
        if action == "select_metric":
            selection = MetricSelectionV1(
                position=decision.position_span.text(query) if decision.position_span else None,
                name=decision.value_span.text(query) if decision.value_span else None,
            )
        if _choice_displayed(state, choice, continuation) and choice.resolve(query, selection):
            return _AnalysisReview("select_metric", selection)
        return "repeat_choice"
    if action == "select_metric":
        raise PendingRouteStateUnavailable("no pending metric choice")
    if (
        target.analysis_version
        and not state.proposal_binding_hash
        and action in {"supplement", "correct"}
        and ("objective" in missing or decision.slot_type == "metric")
        and has_unbound_position(query)
    ):
        return "unbound_position"
    if decision.presentation and not displayed:
        raise PendingRouteStateUnavailable("analysis display edit unavailable")
    if decision.threshold_answer or decision.month_subset:
        if not review or state.proposal_binding_hash:
            raise PendingRouteStateUnavailable("analysis supplement unavailable")
        return _AnalysisReview("condition_edit", decision)
    if action == "drop_comparison":
        if not review or displayed or set(missing) != {"comparison_basis"}:
            raise PendingRouteStateUnavailable("comparison withdrawal unavailable")
        return _AnalysisReview(action)
    if action == "accept_proposal":
        if not review and not state.proposal_binding_hash:
            raise PendingRouteStateUnavailable("no active proposal")
        return _AnalysisReview("accept_proposal" if displayed else "explicit")
    if action in {"explain", "unsupported_metric"}:
        if not review:
            raise PendingRouteStateUnavailable("analysis clarification disabled")
        return _AnalysisReview(action)
    if displayed and (
        action == "correct"
        and decision.slot_type == "time_scope"
        or action == "supplement"
        and decision.metric_id_candidate in (None, displayed.metric_id)
        and contains_unscoped_month(query)
    ):
        return _AnalysisReview("period_edit")
    if state.proposal_binding_hash and not displayed and action not in {"cancel", "new_question"}:
        return _AnalysisReview("explicit")
    return action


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
        multi_goal_route_entry_enabled: bool = False,
        knowledge_snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        document_available: Callable[[str, str], bool] | None = None,
        multi_goal_execution_enabled: bool = False,
        goal_continuation_references: GoalContinuationReferenceReader | None = None,
        subject_clarification_v1: bool = False,
    ) -> None:
        self._goal_routing = goal_routing
        self._validator = validator
        self._clarification = clarification
        self._pending_enabled = pending_enabled
        self._clock = clock
        self._analysis_directive_enabled = analysis_directive_enabled
        self._analysis_directive_v2_enabled = analysis_directive_v2_enabled
        self._analysis_directive = analysis_directive_service or AnalysisDirectiveService()
        self._multi_goal_route_entry_enabled = multi_goal_route_entry_enabled
        self._knowledge_snapshot_service = knowledge_snapshot_service
        self._document_available = document_available
        self._multi_goal_execution_enabled = multi_goal_execution_enabled
        self._goal_continuation_references = goal_continuation_references
        self._subject_clarification_v1 = subject_clarification_v1

    def prepare_subject_reply(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume | None,
        query_rewriter: object | None,
    ) -> QueryPlan | None:
        """Preflight pinned slot/subject replies before general history selection."""
        if not (continuation and self._multi_goal_route_entry_enabled and self._clarification):
            return None
        try:
            if getattr(self._goal_routing, "attachment_shipment_continuation_enabled", False):
                state = self._clarification.shipment_continuation(
                    envelope, continuation, now=self._clock()
                )
                if state is not None:
                    query = envelope.query_input.raw_query
                    return QueryPlan(
                        raw_query=query,
                        effective_query=query,
                        history_scope="none",
                        action="rewrite",
                        relation_type="recent_context_followup",
                        conversation_action="continue_topic",
                        rule_hit="validated_shipment_reply",
                    )
            if self.record_range_lookup_enabled or getattr(
                self._goal_routing, "semantic_task_context_enabled", False
            ):
                state = self._clarification.select_slot_continuation(
                    envelope=envelope, continuation=continuation, now=self._clock()
                )
                if state is not None:
                    self._clarification.resume_goals_with_token(
                        pending_state_id=state.pending_state_id,
                        resume_token=continuation.resume_token,
                        envelope=envelope,
                        goal_registry=self._goal_routing.continuation_authorization(envelope)[1],
                        now=self._clock(),
                    )
                    query = envelope.query_input.raw_query
                    return QueryPlan(
                        raw_query=query,
                        effective_query=query,
                        history_scope="none",
                        action="rewrite",
                        relation_type="recent_context_followup",
                        conversation_action="continue_topic",
                        rule_hit=_VALIDATED_SLOT_REPLY,
                    )
            for select, resume in (
                (
                    self._clarification.select_document_subjects_v5_continuation,
                    self._clarification.resume_document_subjects_v5_with_token,
                ),
                (
                    self._clarification.select_document_identity_v4_continuation,
                    self._clarification.resume_document_identity_v4_with_token,
                ),
            ):
                if select(envelope=envelope, continuation=continuation, now=self._clock()):
                    resume(
                        pending_state_id=continuation.pending_route_state_id,
                        resume_token=continuation.resume_token,
                        envelope=envelope,
                        goal_registry=self._goal_routing.continuation_authorization(envelope)[1],
                        now=self._clock(),
                    )
                    query = envelope.query_input.raw_query
                    return QueryPlan(
                        raw_query=query,
                        effective_query=query,
                        history_scope="none",
                        action="rewrite",
                        relation_type="recent_context_followup",
                        conversation_action="continue_topic",
                        rule_hit="validated_document_reply",
                    )
            pending = self._clarification.subject_context(
                envelope=envelope,
                continuation=continuation,
                registry=lambda: self._goal_routing.continuation_authorization(envelope)[1],
                now=self._clock(),
                enabled=self._subject_clarification_v1,
            )
            if pending is None:
                return None
            _, context = pending
            reply = envelope.query_input.raw_query.strip()
            labels = {s.option.label for s in context.evidence.sources}
            if (
                continuation.selected_option_id is not None
                or reply in labels
                or reply in {"都看一下", "分别回答"}
            ):
                kind = "subject"
            else:
                classify = getattr(query_rewriter, "subject_reply_kind", None)
                if not callable(classify):
                    raise SubjectReplySelectionUnavailable()
                kind = classify(reply)
                if kind not in {"subject", "incomplete", "other"}:
                    raise SubjectReplySelectionUnavailable()
            if kind == "other":
                return None
        except (
            PendingRouteStateUnavailable,
            MultiGoalAuthorizationUnavailable,
            RuntimeResourceAuthorizationUnavailable,
        ):
            # The normal route validator emits the authoritative rejection; no model reads history first.
            kind = "incomplete"
        logger.info(
            "subject reply preflight request_id=%s outcome=%s",
            envelope.request_context.request_id,
            kind,
        )
        query = envelope.query_input.raw_query
        return QueryPlan(
            raw_query=query,
            effective_query=query,
            history_scope="none",
            action="rewrite" if kind == "subject" else "clarify",
            relation_type="recent_context_followup" if kind == "subject" else "ambiguous",
            conversation_action="continue_topic" if kind == "subject" else "clarify",
            router_required=kind == "subject",
            execution_mode="normal" if kind == "subject" else "clarification",
            rule_hit="validated_subject_reply",
        )

    @observe_stage("chat.query_routing")
    def plan(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume | None = None,
        lineage: TraceLineageRecorder | None = None,
        attachment_capability: bool = False,
        attachment_candidate_verification: bool = False,
        _verified_attachment_child: bool = False,
        material_lookup_available: bool = False,
        _after_reply: bool = False,
    ) -> RoutePlanningResult:
        now = self._clock()
        if (
            continuation is not None
            and self._clarification is not None
            and getattr(self._goal_routing, "attachment_shipment_continuation_enabled", False)
        ):
            try:
                mixed = self._clarification.shipment_continuation(envelope, continuation, now=now)
                if mixed is not None:
                    return self._resume_attachment_shipment(
                        mixed, packet, envelope, continuation, now
                    )
            except (
                PermissionError,
                ValueError,
                PendingRouteStateUnavailable,
                PendingRouteStateConflict,
            ):
                return RoutePlanningResult(
                    status="failed", reason_codes=("MIXED_TASK_CONTINUATION_UNAVAILABLE",)
                )
        if (
            self._multi_goal_route_entry_enabled
            and self._clarification is not None
            and continuation is not None
        ):
            try:
                selection = self._clarification.select_subject(
                    envelope=envelope,
                    packet=packet,
                    continuation=continuation,
                    registry=lambda: self._goal_routing.continuation_authorization(envelope)[1],
                    now=now,
                    enabled=self._subject_clarification_v1,
                )
                if selection is not None:
                    if selection.action == "selected":
                        return self._advance_subject(
                            selection, envelope=envelope, packet=packet, now=now
                        )
                    if selection.action == "clarify":
                        return RoutePlanningResult(
                            status="clarify",
                            clarification=self._clarification.repeat_subject(
                                selection, envelope=envelope, now=now
                            ),
                            reason_codes=("SUBJECT_CLARIFICATION_REQUIRED",),
                        )
                    if selection.action == "new_question":
                        continuation = None
                elif continuation.selected_option_id is not None:
                    raise PendingRouteStateUnavailable("unknown subject choice")
                slot_state = self._clarification.select_slot_continuation(
                    envelope=envelope,
                    continuation=continuation,
                    now=now,
                )
                if slot_state is not None:
                    if getattr(self._goal_routing, "semantic_task_context_enabled", False):
                        try:
                            self._clarification.resume_goals_with_token(
                                pending_state_id=slot_state.pending_state_id,
                                resume_token=continuation.resume_token,
                                envelope=envelope,
                                goal_registry=self._goal_routing.continuation_authorization(
                                    envelope
                                )[1],
                                now=now,
                            )
                            target = slot_clarification_target(slot_state)
                            review = (
                                self._multi_goal_execution_enabled
                                and target.analysis_version is not None
                                and target.goal_type
                                in {"business.descriptive_analysis", "business.comparison"}
                                and len(slot_state.goal_states) == 1
                                and getattr(self._goal_routing, "review_enabled", False)
                            )
                            missing = target.missing_requirements
                            displayed = None
                            choice = None
                            if slot_state.metric_choice_hash:
                                if not review or continuation.displayed_proposal:
                                    raise PendingRouteStateUnavailable("metric choice unavailable")
                                source = self._clarification.slot_context_for_resume(
                                    slot_state, now=now
                                )
                                choice = self._metric_choice(slot_state, source, envelope)
                            elif continuation.displayed_metric_choice:
                                raise PendingRouteStateUnavailable("unexpected metric choice")
                            if slot_state.proposal_binding_hash:
                                source = self._clarification.slot_context_for_resume(
                                    slot_state, now=now
                                )
                                original = source.original.query_envelope
                                if (
                                    original.workspace_preference != envelope.workspace_preference
                                    or original.query_input.timezone
                                    != envelope.query_input.timezone
                                ):
                                    raise PendingRouteStateUnavailable("proposal context changed")
                                if review:
                                    displayed = verified_display(
                                        slot_state,
                                        source,
                                        envelope,
                                        continuation.displayed_proposal,
                                    )
                            if review:
                                missing += ("analysis_clarification",)
                            if displayed:
                                missing += ("displayed_sales_proposal",)
                            decision = self._goal_routing.interpret_pending_reply(
                                envelope.query_input.raw_query,
                                goal_types=(target.goal_type,),
                                missing=missing,
                                target_ordinal=target.ordinal,
                                **({"choice_labels": choice.labels} if choice else {}),
                            )
                            _after_reply = True
                        except MultiGoalUnderstandingError:
                            return RoutePlanningResult(
                                status="failed", reason_codes=("SEMANTIC_REPLY_UNAVAILABLE",)
                            )
                        with observe_stage(
                            "routing.pending_reply",
                            action=decision.action,
                            slot_type=decision.slot_type or "none",
                            reason_code=decision.blocked_reason or "none",
                        ):
                            action = _pending_reply_action(
                                decision,
                                query=envelope.query_input.raw_query,
                                state=slot_state,
                                target=target,
                                continuation=continuation,
                                review=review,
                                choice=choice,
                                displayed=displayed,
                            )
                            if action == "repeat_target":
                                return self._repeat_goal_question(
                                    slot_state, continuation, goal_slot_question(slot_state)
                                )
                            if action == "blocked":
                                return self._blocked_analysis_reply(
                                    slot_state, continuation, envelope, decision.blocked_reason
                                )
                            if action == "repeat_choice":
                                # Recheck access without refreshing the menu's lifetime or order.
                                self._metric_choice(slot_state, source, envelope)
                                return self._repeat_goal_question(
                                    slot_state, continuation, choice.question
                                )
                            if action == "unbound_position":
                                return self._repeat_goal_question(
                                    slot_state,
                                    continuation,
                                    "没有可核对的选项顺序，请直接说明要查的指标名称。",
                                )
                            if isinstance(action, _AnalysisReview):
                                return self._advance_goal_slots(
                                    envelope=envelope,
                                    continuation=continuation,
                                    now=self._clock(),
                                    review=action,
                                    displayed=displayed,
                                )
                            if action == "uncertain":
                                return self._repeat_goal_question(
                                    slot_state,
                                    continuation,
                                    "请明确是在补充当前条件、更正条件、取消任务，还是提出一个新问题。"
                                    + goal_slot_question(slot_state),
                                )
                            if action in {"new_question", "cancel"}:
                                self._clarification.terminate_goals(slot_state, now=now)
                                query = envelope.query_input.raw_query
                                packet = _standalone_reply_packet(packet, query)
                                continuation = None
                                if action == "cancel":
                                    from app.domain.query_routing.semantic_task_context import (
                                        adapt_task_candidate,
                                    )

                                    payload = {
                                        "schema_version": "semantic-task-candidate.v1",
                                        "requirements": [
                                            {
                                                "goal_type": None,
                                                "span": {"start": 0, "end": len(query)},
                                                "unmapped_reason": "CANCELLED_BY_USER",
                                            }
                                        ],
                                        "desired_output": "answer",
                                        "deliverable_spec": {"response_mode": "answer_only"},
                                        "confidence": 1.0,
                                    }
                                    candidate = adapt_task_candidate(json.dumps(payload), query, ())
                                    routed = self._goal_routing.resolve_subject_reply(
                                        candidate=candidate, packet=packet, envelope=envelope
                                    )
                                    if isinstance(routed, MultiGoalRoutingCandidateV1):
                                        return self._plan_multi_goal_v2(
                                            routed=routed, packet=packet, envelope=envelope, now=now
                                        )
                                    return RoutePlanningResult(
                                        status="failed",
                                        reason_codes=("SEMANTIC_REPLY_UNAVAILABLE",),
                                    )
                            else:
                                return self._advance_goal_slots(
                                    envelope=envelope,
                                    continuation=continuation,
                                    now=now,
                                    reply_text=decision.verified_text(
                                        envelope.query_input.raw_query,
                                        expected_ordinal=target.ordinal,
                                    ),
                                    metric_id_candidate=decision.metric_id_candidate,
                                    metric_span=decision.value_span,
                                    presentation=decision.presentation,
                                    displayed=displayed if decision.metric_id_candidate else None,
                                    correction_slot=decision.slot_type
                                    if action == "correct"
                                    else None,
                                )
                    else:
                        return self._advance_goal_slots(
                            envelope=envelope,
                            continuation=continuation,
                            now=now,
                        )
                if self._clarification.select_document_subjects_v5_continuation(
                    envelope=envelope,
                    continuation=continuation,
                    now=now,
                ):
                    return self._advance_document_subjects_v5(
                        envelope=envelope,
                        continuation=continuation,
                        now=now,
                    )
                if self._clarification.select_document_identity_v4_continuation(
                    envelope=envelope,
                    continuation=continuation,
                    now=now,
                ):
                    assert continuation is not None
                    return self._advance_document_identity_v4(
                        envelope=envelope,
                        continuation=continuation,
                        now=now,
                    )
            except (
                PendingRouteStateUnavailable,
                PendingRouteStateConflict,
                MultiGoalAuthorizationUnavailable,
                RuntimeResourceAuthorizationUnavailable,
            ) as exc:
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=(
                        (str(exc),)
                        if str(exc)
                        in {
                            "SUBJECT_CLARIFICATION_DISABLED",
                            "SUBJECT_CLARIFICATION_ATTEMPTS_EXHAUSTED",
                        }
                        else ("PENDING_ROUTE_STATE_UNAVAILABLE",)
                    ),
                )
        try:
            previous = (
                self._clarification.pending_for_packet(
                    envelope=envelope,
                    packet=packet,
                    continuation=continuation,
                    now=now,
                    replace_multi_goal_pending=True,
                )
                if self._pending_enabled and self._clarification is not None
                else None
            )
        except PendingRouteStateUnavailable:
            return RoutePlanningResult(
                status="failed",
                reason_codes=("PENDING_ROUTE_STATE_UNAVAILABLE",),
            )
        if (
            material_lookup_available
            and previous is None
            and continuation is None
            and not attachment_capability
            and not attachment_candidate_verification
            and not _verified_attachment_child
        ):
            material = route_material(envelope, packet)
            if material is not None:
                return RoutePlanningResult(
                    status="planned", material=material, reason_codes=("MATERIAL_LOOKUP",)
                )
        routed = self._goal_routing.route(
            packet=packet,
            envelope=envelope,
            lineage=lineage,
            **({"after_reply": True} if _after_reply else {}),
            **({"attachment_capability": True} if attachment_capability else {}),
            **({"verified_attachment_child": True} if _verified_attachment_child else {}),
            **(
                {"attachment_candidate_verification": True}
                if attachment_candidate_verification
                else {}
            ),
        )
        if isinstance(routed, AttachmentShipmentSelection):
            if previous is not None or not self._pending_enabled or self._clarification is None:
                return RoutePlanningResult(
                    status="failed", reason_codes=("MIXED_TASK_PENDING_UNAVAILABLE",)
                )
            child, local = routed.attachment_input(envelope, packet)
            result = self.plan(
                packet=local,
                envelope=child,
                attachment_capability=True,
                _verified_attachment_child=True,
            )
            if (
                result.status != "planned"
                or result.grant is None
                or result.plan.disposition != "proceed"
            ):
                return result
            manifest = self._goal_routing.mixed_attachment_manifest(
                child, result.grant.attachment_refs
            )
            return result.model_copy(
                update={"attachment_shipment": routed, "mixed_manifest_hash": manifest}
            )
        if isinstance(routed, MultiGoalRoutingCandidateV1):
            if previous is not None:
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("MULTI_GOAL_LEGACY_PENDING_UNAVAILABLE",),
                )
            return self._plan_multi_goal_v2(
                routed=routed,
                packet=packet,
                envelope=envelope,
                now=now,
            )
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

    def finish_attachment_shipment(self, envelope, packet, plan, view):
        from app.domain.db.lf_order_detail import SHIPMENT_DETAIL
        from app.domain.db.slots import extract_order_identifiers
        from app.domain.knowledge_base.access_grants import KnowledgeBaseGovernanceValidationError

        selection = plan.attachment_shipment
        if (
            selection is None
            or selection.original_query_hash != canonical_sha256(envelope.query_input.raw_query)
            or view.status not in {"ready", "partial"}
            or not view.citations
        ):
            return None, "附件未取得可交付的已核验摘要，未开始物流查询。"
        if (
            self._goal_routing.mixed_attachment_manifest(envelope, plan.grant.attachment_refs)
            != plan.mixed_manifest_hash
        ):
            raise ValueError("MIXED_TASK_ATTACHMENT_CHANGED")
        try:
            self._goal_routing.lf_detail_rule_access(
                envelope, SHIPMENT_DETAIL, stage="mixed_task_admission"
            )
        except PermissionError:
            return None, "物流明细未获准，本次仅交付附件摘要。"
        except KnowledgeBaseGovernanceValidationError:
            return None, "当前物流明细查询不可用，本次仅交付附件摘要。"
        if extract_order_identifiers(selection.shipment_question):
            child, local = selection.shipment_input(envelope, packet)
            result = self._plan_selected_shipment(
                selection.shipment_requirement_id, local, child, self._clock()
            )
            return result.multi_goal_handoff, "物流查询未能通过当前条件校验，本次仅交付附件摘要。"
        question = self._clarification.open_shipment_after_attachment(
            envelope,
            selection,
            plan.mixed_manifest_hash,
            view.content_hash,
            plan.plan.route_plan_id,
            now=self._clock(),
        )
        return question, question.safe_question

    def revalidate_pending_shipment(self, envelope, state):
        from app.domain.db.lf_order_detail import SHIPMENT_DETAIL

        self._goal_routing.lf_detail_rule_access(
            envelope, SHIPMENT_DETAIL, stage="mixed_task_resume"
        )
        if (
            self._goal_routing.mixed_attachment_manifest(
                envelope, state.scope_intent.requested_resource_refs.attachment_refs
            )
            != state.attachment_manifest_hash
        ):
            raise ValueError("MIXED_TASK_ATTACHMENT_CHANGED")

    def _resume_attachment_shipment(self, state, packet, envelope, continuation, now):
        from app.domain.db.slots import extract_order_identifiers, mask_order_identifiers

        if (
            envelope.requested_resources.attachment_refs
            or envelope.requested_resources.knowledge_base_ids
            or envelope.requested_resources.document_ids
        ):
            raise ValueError("MIXED_TASK_ATTACHMENT_CHANGED")
        self.revalidate_pending_shipment(envelope, state)
        text = envelope.query_input.raw_query
        ids = extract_order_identifiers(text)
        if (
            not ids
            or any(not i.startswith("RD") for i in ids)
            or mask_order_identifiers(text).strip(" \t\r\n。．：:，,")
            not in {"", "订单", "订单号", "订单是", "订单号是"}
        ):
            if self._goal_routing.semantic_task_context_enabled:
                decision = self._goal_routing.interpret_pending_reply(
                    text,
                    goal_types=state.unresolved_goal_types,
                    missing=state.missing_requirements,
                    target_ordinal=2,
                )
                if decision.action in {"new_question", "cancel"}:
                    self._clarification.consume_shipment_continuation(state, now)
                    return self.plan(packet=packet, envelope=envelope, _after_reply=True)
            return RoutePlanningResult(
                status="clarify",
                clarification=self._clarification.repeat_shipment(state, envelope, now),
                reason_codes=("MIXED_TASK_ORDER_REQUIRED",),
            )
        result = self._plan_selected_shipment(state.shipment_requirement_id, packet, envelope, now)
        if result.multi_goal_handoff is not None:
            self._clarification.consume_shipment_continuation(state, now)
        return result

    def _plan_selected_shipment(self, requirement_id, packet, envelope, now):
        from app.domain.agent_run.understanding import parse_understanding_candidate_v2

        text = envelope.query_input.raw_query
        if packet.effective_query != text:
            raise ValueError("MIXED_TASK_REPLY_CHANGED")
        candidate = parse_understanding_candidate_v2(
            json.dumps(
                {
                    "schema_version": "understanding-candidate.v2",
                    "workspace_candidate": "business",
                    "task_candidate": "multi_goal",
                    "confidence": 1.0,
                    "deliverable_spec": {"response_mode": "answer_only"},
                    "goal_candidates": [
                        {
                            "candidate_id": requirement_id,
                            "ordinal": 1,
                            "goal_type": "business.order_shipments",
                            "objective": text,
                            "standalone_query": text,
                            "requirement_span": {"start": 0, "end": len(text)},
                            "output_intent": "list",
                            "confidence": 1.0,
                        }
                    ],
                }
            ),
            effective_query=text,
        )
        routed = self._goal_routing.resolve_subject_reply(
            candidate=candidate, packet=packet, envelope=envelope
        )
        if not isinstance(routed, MultiGoalRoutingCandidateV1):
            return RoutePlanningResult(
                status="failed",
                reason_codes=routed.reason_codes or ("MIXED_TASK_ROUTE_UNAVAILABLE",),
            )
        return self._plan_multi_goal_v2(routed=routed, envelope=envelope, packet=packet, now=now)

    def open_subject_clarification(
        self,
        *,
        handoff: MultiGoalRouteHandoffV1,
        proof: SubjectClarificationEvidenceV1,
        now: datetime,
    ) -> ClarificationRequest | None:
        if (
            not self._subject_clarification_v1
            or not self._pending_enabled
            or self._clarification is None
        ):
            return None
        if handoff.route.revision != 1 or handoff.previous_pending_state is not None:
            return None  # A confirmed subject with missing facts must not start an identity loop.
        original = OriginalGoalRoutingContextV1.capture(
            envelope=handoff.envelope,
            packet=handoff.packet,
            resolved=handoff.resolved,
            goal_ids=handoff.goal_ids,
            requirement_ids={
                c: next(g.requirement_id for g in handoff.route.goals if g.goal_id == gid)
                for c, gid in handoff.goal_ids.items()
            },
        )
        return self._clarification.open_subject(
            SubjectRoutingContextV1(
                original=original, route=handoff.route, ceiling=handoff.grant, evidence=proof
            ),
            now=now,
        )

    @property
    def subject_clarification_enabled(self) -> bool:
        return (
            self._subject_clarification_v1
            and self._pending_enabled
            and self._clarification is not None
        )

    @property
    def record_range_lookup_enabled(self) -> bool:
        return getattr(self._goal_routing, "_record_range_lookup_enabled", False)

    def _advance_subject(
        self,
        selection: SubjectReplyResolution,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        now: datetime,
    ) -> RoutePlanningResult:
        from app.domain.query_routing.subject_continuation import SubjectSelectionProofV1

        state = selection.state
        proof = SubjectSelectionProofV1(context=selection.context, labels=selection.labels)
        original = proof.context.original
        packet = packet.model_copy(
            update={
                "effective_query": original.packet.effective_query,
                "query_plan": original.packet.query_plan,
                "selected_turns": [],
                "recent_window": [],
                "memory_summary": "",
            }
        )
        try:
            routed = self._goal_routing.resolve_subject_reply(
                candidate=proof.context.select(proof.labels), packet=packet, envelope=envelope
            )
            if not isinstance(routed, MultiGoalRoutingCandidateV1):
                raise ValueError("subject routing unavailable")
            routed = replace(
                routed, goal_ids=original.goal_ids, requirement_ids=original.requirement_ids
            )
            grant, decision = _fresh_goal_grant(
                routed.authorization,
                envelope=envelope,
                packet=packet,
                resolved=routed.resolved,
                goal_ids=routed.goal_ids,
                goal_registry=routed.goal_registry,
                grant_id=f"grant:{uuid4().hex}",
                now=now,
                snapshot_service=self._knowledge_snapshot_service,
                document_available=self._document_available,
            )
            if grant.scope_outcome != "full":
                return RoutePlanningResult(
                    status="failed",
                    authorization_outcome=grant.scope_outcome,
                    reason_codes=("SUBJECT_CONTINUATION_AUTHORIZATION_DENIED",),
                )
            _require_goal_scope_ceiling(proof.context, grant)
            transition = MultiGoalClarificationTransition(
                goal_states=_resolved_goal_states(
                    routed.resolved, routed.goal_ids, routed.requirement_ids
                ),
                grant=grant,
                pending=None,
                document_decision=decision,
                subject_selection=proof,
            )
            route = self.compose_v3(
                packet=packet,
                envelope=envelope,
                resolved=routed.resolved,
                grant=grant,
                goal_ids=routed.goal_ids,
                goal_registry=routed.goal_registry,
                previous_pending_state=state,
                transition=transition,
                document_decision=decision,
            )
            self._clarification.consume_subject(state, now=now)
            logger.info(
                "subject clarification resumed request_id=%s pending_id=%s goal_id=%s subject_count=%s",
                envelope.request_context.request_id,
                state.pending_state_id,
                state.clarification_target_goal_id,
                len(selection.labels),
            )
            return self._multi_goal_result(
                MultiGoalRouteHandoffV1(
                    route=route,
                    grant=grant,
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=dict(routed.goal_ids),
                    previous_pending_state=state,
                    transition=transition,
                    document_decision=decision,
                )
            )
        except (ValueError, RuntimeError) as exc:
            logger.warning(
                "subject clarification resume failed request_id=%s pending_id=%s error_type=%s",
                envelope.request_context.request_id,
                state.pending_state_id,
                type(exc).__name__,
            )
            return RoutePlanningResult(
                status="failed", reason_codes=("SUBJECT_CONTINUATION_UNAVAILABLE",)
            )

    def _document_clarification_result(
        self,
        pending: IssuedPendingRouteState,
    ) -> RoutePlanningResult:
        state = pending.state
        if type(state) not in {PendingRouteStateV2, PendingRouteStateV4, PendingRouteStateV5}:
            return RoutePlanningResult(
                status="failed",
                reason_codes=("PENDING_ROUTE_STATE_UNAVAILABLE",),
            )
        return RoutePlanningResult(
            status="clarify",
            clarification=ClarificationRequest(
                clarification_id=_stable_id(
                    "clarification",
                    state.pending_state_id,
                    str(state.attempt),
                ),
                pending_route_state_ref=state.pending_state_id,
                missing_requirements=state.missing_requirements,
                safe_question=(
                    document_subject_question_v5(state)
                    if type(state) is PendingRouteStateV5
                    else document_identity_question(state)
                    if type(state) is PendingRouteStateV4
                    else goal_slot_question(state)
                ),
                attempt=state.attempt,
                max_attempts=state.max_attempts,
                expires_at=state.expires_at,
                resume_token=pending.resume_token,
            ),
            reason_codes=(
                ("PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED",)
                if type(state) is PendingRouteStateV5
                else ("PER_GOAL_DOCUMENT_IDENTITY_UNRESOLVED",)
                if type(state) is PendingRouteStateV4
                else ()
            ),
        )

    def _plan_multi_goal_v2(
        self,
        *,
        routed: MultiGoalRoutingCandidateV1,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        now: datetime,
    ) -> RoutePlanningResult:
        if self._multi_goal_route_entry_enabled and not routed.resolved.candidate.goal_candidates:
            rejected = GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("NO_EXECUTABLE_GOAL",),
            )
            base = self._build_plan(
                route_plan_id=_stable_id("route-plan", envelope.request_context.request_id),
                revision=1,
                packet=packet,
                envelope=envelope,
                routed=rejected,
                disposition="reject",
                lineage_ref=RoutePlanLineage(),
                rejection_code="NO_EXECUTABLE_GOAL",
            )
            payload = base.model_dump(mode="json")
            payload.update(
                schema_version="route-plan.v3",
                unmapped_requirements=[
                    item.model_dump(mode="json") for item in _unmapped_refs(routed.resolved)
                ],
            )
            plan = validate_unmapped_rejection(
                RoutePlanV3.model_validate(payload),
                packet=packet,
                envelope=envelope,
            )
            return RoutePlanningResult(
                status="planned",
                plan=plan,
                authorization_outcome="denied",
                reason_codes=rejected.reason_codes,
            )
        snapshot = self._knowledge_snapshot_service
        available = self._document_available
        if not self._multi_goal_route_entry_enabled or snapshot is None or available is None:
            return RoutePlanningResult(
                status="failed",
                reason_codes=("MULTI_GOAL_PREREQUISITE_UNAVAILABLE",),
            )
        grant_id = f"grant:{uuid4().hex}"
        document_binding = needs_goal_document_binding(
            envelope,
            routed.resolved,
            require_selected_document_proof=True,
            full_text_enabled=routed.authorization.document_full_text_goal_enabled,
        )
        multi_document = document_binding and needs_goal_document_subject_binding(
            routed.resolved,
            full_text_enabled=routed.authorization.document_full_text_goal_enabled,
        )
        decision: (
            GoalDocumentAuthorizationDecisionV1 | GoalDocumentAuthorizationDecisionV2 | None
        ) = None
        try:
            if multi_document:
                decision = routed.authorization.authorize_goal_document_subjects_v2(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    goal_registry=routed.goal_registry,
                    grant_id=grant_id,
                    issued_at=now,
                    snapshot_service=snapshot,
                    document_available=available,
                )
                grant = decision.grant
            elif document_binding:
                decision = routed.authorization.authorize_goal_document_clarification_v2(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    requirement_ids=routed.requirement_ids,
                    goal_registry=routed.goal_registry,
                    grant_id=grant_id,
                    issued_at=now,
                    snapshot_service=snapshot,
                    document_available=available,
                )
                grant = decision.grant
            else:
                grant = routed.authorization.authorize_goal_instances(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    goal_registry=routed.goal_registry,
                    grant_id=grant_id,
                    issued_at=now,
                )
        except MultiGoalDocumentSubjectsUnresolved as exc:
            if self._clarification is None or not self._pending_enabled:
                return RoutePlanningResult(status="failed", reason_codes=(exc.code,))
            try:
                pending = self._clarification.open_document_subjects_v5(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    requirement_ids=routed.requirement_ids,
                    goal_registry=routed.goal_registry,
                    authorization=routed.authorization,
                    snapshot_service=snapshot,
                    document_available=available,
                    route_plan_id=_stable_id("route-plan", envelope.request_context.request_id),
                    scope_intent=_default_scope_intent(envelope),
                    grant_id=f"grant:{uuid4().hex}",
                    now=now,
                )
            except (PendingRouteStateUnavailable, MultiGoalAuthorizationUnavailable):
                return RoutePlanningResult(status="failed", reason_codes=(exc.code,))
            return self._document_clarification_result(pending)
        except MultiGoalDocumentClarificationRequiredV2:
            if self._clarification is None or not self._pending_enabled:
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("PENDING_ROUTE_STATE_DISABLED",),
                )
            try:
                pending = self._clarification.open_document_identity_goals_v4(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    requirement_ids=routed.requirement_ids,
                    goal_registry=routed.goal_registry,
                    authorization=routed.authorization,
                    snapshot_service=snapshot,
                    document_available=available,
                    route_plan_id=_stable_id("route-plan", envelope.request_context.request_id),
                    scope_intent=_default_scope_intent(envelope),
                    grant_id=f"grant:{uuid4().hex}",
                    now=now,
                    capture_original_context=True,
                )
            except (PendingRouteStateUnavailable, MultiGoalAuthorizationUnavailable):
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("MULTI_GOAL_CLARIFICATION_UNAVAILABLE",),
                )
            except RuntimeResourceAuthorizationUnavailable as exc:
                return RoutePlanningResult(status="failed", reason_codes=(str(exc),))
            return self._document_clarification_result(pending)
        except MultiGoalAuthorizationUnavailable as exc:
            return RoutePlanningResult(status="failed", reason_codes=(exc.code,))
        except RuntimeResourceAuthorizationUnavailable as exc:
            return RoutePlanningResult(status="failed", reason_codes=(str(exc),))
        if grant.scope_outcome != "full":
            return RoutePlanningResult(
                status="failed",
                authorization_outcome="denied",
                reason_codes=("MULTI_GOAL_AUTHORIZATION_DENIED",),
            )
        if any(item.missing_requirements for item in routed.resolved.goal_resolutions):
            if self._clarification is None or not self._pending_enabled:
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("PENDING_ROUTE_STATE_DISABLED",),
                )
            try:
                plans: list[RoutePlanV3] = []

                if self._multi_goal_execution_enabled and getattr(
                    self._goal_routing, "review_enabled", False
                ):
                    routed = self._goal_routing.propose_review(routed, grant, envelope)

                def validate_initial(transition: MultiGoalClarificationTransition) -> None:
                    plans.append(
                        self.compose_v3(
                            packet=packet,
                            envelope=envelope,
                            resolved=routed.resolved,
                            grant=transition.grant,
                            goal_ids=routed.goal_ids,
                            goal_registry=routed.goal_registry,
                            pending=transition.pending,
                            document_decision=transition.document_decision,
                        )
                    )

                opened = self._clarification.open_goals(
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=routed.goal_ids,
                    requirement_ids=routed.requirement_ids,
                    goal_registry=routed.goal_registry,
                    authorization=routed.authorization,
                    route_plan_id=_stable_id("route-plan", envelope.request_context.request_id),
                    scope_intent=_default_scope_intent(envelope),
                    grant_id=f"grant:{uuid4().hex}",
                    now=now,
                    capture_original_context=True,
                    validate_transition=validate_initial,
                    snapshot_service=snapshot,
                    document_available=available,
                )
                route = plans[0]
            except MultiGoalRouteCompositionUnavailable as exc:
                return RoutePlanningResult(status="failed", reason_codes=(exc.code,))
            except (ValueError, RuntimeError, PendingRouteStateUnavailable):
                return RoutePlanningResult(
                    status="failed",
                    reason_codes=("MULTI_GOAL_CLARIFICATION_UNAVAILABLE",),
                )
            return self._multi_goal_result(
                MultiGoalRouteHandoffV1(
                    route=route,
                    grant=opened.grant,
                    envelope=envelope,
                    packet=packet,
                    resolved=routed.resolved,
                    goal_ids=dict(routed.goal_ids),
                    pending_state=opened.pending.state,
                    document_decision=opened.document_decision,
                )
            )
        try:
            route = self.compose_v3(
                packet=packet,
                envelope=envelope,
                resolved=routed.resolved,
                grant=grant,
                goal_ids=routed.goal_ids,
                goal_registry=routed.goal_registry,
                document_decision=decision,
            )
        except (MultiGoalRouteCompositionUnavailable, RoutePlanValidationError) as exc:
            return RoutePlanningResult(status="failed", reason_codes=(exc.code,))
        return self._multi_goal_result(
            MultiGoalRouteHandoffV1(
                route=route,
                grant=grant,
                envelope=envelope,
                packet=packet,
                resolved=routed.resolved,
                goal_ids=dict(routed.goal_ids),
                document_decision=decision,
            )
        )

    def _multi_goal_result(self, handoff: MultiGoalRouteHandoffV1) -> RoutePlanningResult:
        clarification = handoff.route.clarification
        if not self._multi_goal_execution_enabled:
            if clarification is not None:
                return RoutePlanningResult(status="clarify", clarification=clarification)
            return RoutePlanningResult(
                status="failed",
                authorization_outcome="full",
                reason_codes=("MULTI_GOAL_EXECUTION_NOT_ENABLED",),
            )
        return RoutePlanningResult(
            status="clarify" if clarification is not None else "planned",
            authorization_outcome="full",
            clarification=clarification,
            multi_goal_handoff=handoff,
        )

    def _metric_choice(self, state, source, envelope):
        original = source.original.query_envelope
        resolved = source.current.resolved_goals
        choice = resolved.metric_choice
        if (
            not choice
            or source.original != source.current
            or state.expires_at <= self._clock()
            or state.metric_choice_hash != canonical_sha256(choice)
            or choice.goal_id != state.goal_states[0].goal_id
            or original.workspace_preference != envelope.workspace_preference
            or original.query_input.timezone != envelope.query_input.timezone
            or envelope.requested_resources.selection_mode != "auto"
        ):
            raise PendingRouteStateUnavailable("metric choice context changed")
        try:
            self._goal_routing.check_metric_choice_access(
                choice, resolved.goal_resolutions[0], envelope
            )
        except ValueError as exc:
            raise PendingRouteStateUnavailable("metric choice unavailable") from exc
        if state.expires_at <= self._clock():
            raise PendingRouteStateUnavailable("metric choice expired")
        return choice

    def _blocked_analysis_reply(self, state, continuation, envelope, reason):
        """Invalidate any displayed offer without authorizing a partial resumption."""
        now = self._clock()
        if state.metric_choice_hash:
            # A menu cannot be revised as a different goal. Rotate its credential
            # without issuing a display receipt or extending the original deadline.
            clarification = self._clarification.recover_pending_task(
                envelope=envelope,
                goal_registry=self._goal_routing.continuation_authorization(envelope)[1],
                pending_state_id=state.pending_state_id,
                expected_revision=state.state_hash,
                now=now,
            )
        else:
            held = self._advance_goal_slots(
                envelope=envelope,
                continuation=continuation,
                now=now,
                review=_AnalysisReview("analysis_restatement"),
            )
            if held.status == "failed":
                return held
            clarification = held.clarification
            if (
                not clarification
                or "analysis_restatement" not in clarification.missing_requirements
            ):
                raise PendingRouteStateUnavailable("analysis restatement unavailable")
        return RoutePlanningResult(
            status="clarify",
            clarification=clarification.model_copy(
                update={"safe_question": analysis_stop_message(reason)}
            ),
        )

    @staticmethod
    def _repeat_goal_question(state, continuation, text):
        return RoutePlanningResult(
            status="clarify",
            clarification=ClarificationRequest(
                clarification_id=_stable_id(
                    "clarification", state.pending_state_id, str(state.attempt)
                ),
                pending_route_state_ref=state.pending_state_id,
                missing_requirements=state.missing_requirements,
                safe_question=text,
                metric_choice_ref=metric_choice_ref(state),
                attempt=state.attempt,
                max_attempts=state.max_attempts,
                expires_at=state.expires_at,
                resume_token=continuation.resume_token,
            ),
        )

    def _advance_goal_slots(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume,
        now: datetime,
        reply_text: str | None = None,
        correction_slot: str | None = None,
        metric_id_candidate: str | None = None,
        metric_span=None,
        presentation=None,
        review: _AnalysisReview | None = None,
        displayed: AnalysisBindingV1 | None = None,
    ) -> RoutePlanningResult:
        try:
            _, registry = self._goal_routing.continuation_authorization(envelope)
            state = self._clarification.resume_goals_with_token(
                pending_state_id=continuation.pending_route_state_id,
                resume_token=continuation.resume_token,
                envelope=envelope,
                goal_registry=registry,
                now=now,
            )
            source = self._clarification.slot_context_for_resume(state, now=now)
            checkpoint_ref = self._checkpoint_reference(state, now=now)
            target = slot_clarification_target(state)
            focus = clarification_focus(target.missing_requirements)
            review_action = review.action if review else None
            if state.metric_choice_hash or review_action == "select_metric":
                choice = self._metric_choice(state, source, envelope)
                if review_action != "select_metric" or not _choice_displayed(
                    state, choice, continuation
                ):
                    raise ValueError("LF_METRIC_CHOICE_MISMATCH")
            if displayed and displayed != verified_display(
                state, source, envelope, continuation.displayed_proposal
            ):
                raise ValueError("LF_ANALYTICS_PROPOSAL_MISMATCH")
            routed, packet = self._goal_routing.resolve_slot_reply(
                source=source.current,
                candidate_id=target.candidate_id,
                requirement=correction_slot or focus.requirement,
                envelope=envelope,
                **(
                    {"review_action": review_action, "displayed": displayed}
                    if review_action or displayed
                    else {}
                ),
                **(
                    {"metric_id_candidate": metric_id_candidate, "metric_span": metric_span}
                    if metric_id_candidate is not None
                    else {}
                ),
                **({"presentation": presentation} if presentation else {}),
                **({"analysis_edit": review.edit} if review and review.edit else {}),
                **(
                    {"reply_text": reply_text, "correction": correction_slot is not None}
                    if reply_text is not None
                    else {}
                ),
                **(
                    {"original_source": source.original}
                    if getattr(self._goal_routing, "semantic_task_context_enabled", False)
                    else {}
                ),
            )
            plans: list[RoutePlanV3] = []

            def validate_transition(transition: MultiGoalClarificationTransition) -> None:
                plans.append(
                    self.compose_v3(
                        packet=packet,
                        envelope=envelope,
                        resolved=routed.resolved,
                        grant=transition.grant,
                        goal_ids=routed.goal_ids,
                        goal_registry=routed.goal_registry,
                        pending=transition.pending,
                        previous_pending_state=state,
                        transition=transition,
                        document_decision=transition.document_decision,
                    )
                )

            transitioned = self._clarification.advance_goals(
                pending_state_id=state.pending_state_id,
                resume_token=continuation.resume_token,
                envelope=envelope,
                packet=packet,
                resolved=routed.resolved,
                affected_goal_ids=frozenset({target.goal_id}),
                goal_registry=registry,
                authorization=routed.authorization,
                grant_id=f"grant:{uuid4().hex}",
                now=self._clock() if review_action else now,
                trusted_source=source,
                validate_transition=validate_transition,
                snapshot_service=self._knowledge_snapshot_service,
                document_available=self._document_available,
                defer_execution_cleanup=self._multi_goal_execution_enabled,
            )
        except (ValueError, RuntimeError):
            return RoutePlanningResult(
                status="failed",
                reason_codes=("MULTI_GOAL_CONTINUATION_UNAVAILABLE",),
            )
        route = plans[0]
        return self._multi_goal_result(
            MultiGoalRouteHandoffV1(
                route=route,
                grant=transitioned.grant,
                envelope=envelope,
                packet=packet,
                resolved=routed.resolved,
                goal_ids=dict(routed.goal_ids),
                pending_state=transitioned.pending.state if transitioned.pending else None,
                previous_pending_state=state,
                transition=transitioned,
                document_decision=transitioned.document_decision,
                checkpoint_ref=checkpoint_ref,
            )
        )

    def _advance_document_identity_v4(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume,
        now: datetime,
    ) -> RoutePlanningResult:
        if (
            self._clarification is None
            or self._knowledge_snapshot_service is None
            or self._document_available is None
        ):
            return RoutePlanningResult(
                status="failed",
                reason_codes=("MULTI_GOAL_PREREQUISITE_UNAVAILABLE",),
            )
        try:
            authorization, registry = self._goal_routing.continuation_authorization(envelope)
            handoffs: list[MultiGoalRouteHandoffV1] = []

            def accept_complete(plan, original, decision, previous, slot_transition=None):
                context = GoalContinuationContextV1.bind(
                    state=previous,
                    original=original,
                    current=envelope,
                    current_grant_hash=decision.grant.grant_hash,
                )
                handoffs.append(
                    MultiGoalRouteHandoffV1(
                        route=plan,
                        grant=decision.grant,
                        envelope=envelope,
                        packet=current_continuation_packet(
                            context, original=original, current=envelope
                        ),
                        resolved=original.resolved_goals,
                        goal_ids=dict(original.goal_ids),
                        previous_pending_state=previous,
                        document_decision=decision,
                        original_context=original,
                        checkpoint_ref=self._checkpoint_reference(previous, now=now),
                        pending_state=slot_transition.pending.state if slot_transition else None,
                        transition=slot_transition,
                    )
                )

            transition = self._clarification.advance_document_identity_v4_from_store(
                pending_state_id=continuation.pending_route_state_id,
                resume_token=continuation.resume_token,
                current_envelope=envelope,
                goal_registry=registry,
                authorization=authorization,
                snapshot_service=self._knowledge_snapshot_service,
                document_available=self._document_available,
                route_composer=self,
                grant_id=f"grant:{uuid4().hex}",
                now=now,
                on_complete=accept_complete,
                defer_execution_cleanup=self._multi_goal_execution_enabled,
            )
        except (
            PendingRouteStateUnavailable,
            MultiGoalAuthorizationUnavailable,
            MultiGoalRouteCompositionUnavailable,
            RoutePlanValidationError,
            ScopeRegistryVersionUnavailable,
        ):
            return RoutePlanningResult(
                status="failed",
                reason_codes=("MULTI_GOAL_CONTINUATION_UNAVAILABLE",),
            )
        except RuntimeResourceAuthorizationUnavailable as exc:
            return RoutePlanningResult(status="failed", reason_codes=(str(exc),))
        if transition.pending is not None:
            if handoffs:
                return self._multi_goal_result(handoffs[0])
            return self._document_clarification_result(transition.pending)
        return self._multi_goal_result(handoffs[0])

    def _advance_document_subjects_v5(
        self,
        *,
        envelope: QueryEnvelope,
        continuation: PendingRouteResume,
        now: datetime,
    ) -> RoutePlanningResult:
        snapshot = self._knowledge_snapshot_service
        available = self._document_available
        if snapshot is None or available is None or self._clarification is None:
            return RoutePlanningResult(
                status="failed", reason_codes=("MULTI_GOAL_PREREQUISITE_UNAVAILABLE",)
            )
        try:
            authorization, registry = self._goal_routing.continuation_authorization(envelope)
            state = self._clarification.resume_document_subjects_v5_with_token(
                pending_state_id=continuation.pending_route_state_id,
                resume_token=continuation.resume_token,
                envelope=envelope,
                goal_registry=registry,
                now=now,
            )
            common = dict(
                pending_state_id=state.pending_state_id,
                resume_token=continuation.resume_token,
                current_envelope=envelope,
                goal_registry=registry,
                authorization=authorization,
                snapshot_service=snapshot,
                document_available=available,
                grant_id=f"grant:{uuid4().hex}",
                now=now,
            )
            if sum(item.confirmed_identity is None for item in state.document_subject_states) > 1:
                pending = self._clarification.advance_document_subjects_v5_from_store(**common)
                return self._document_clarification_result(pending)
            handoffs: list[MultiGoalRouteHandoffV2] = []

            def accept_complete(plan, original, final_authorization, previous):
                context = GoalContinuationContextV1.bind(
                    state=previous,
                    original=original,
                    current=envelope,
                    current_grant_hash=final_authorization.decision.grant.grant_hash,
                )
                handoffs.append(
                    MultiGoalRouteHandoffV2(
                        route=plan,
                        grant=final_authorization.decision.grant,
                        envelope=envelope,
                        packet=current_continuation_packet(
                            context, original=original, current=envelope
                        ),
                        resolved=original.resolved_goals,
                        goal_ids=dict(original.goal_ids),
                        previous_pending_state=previous,
                        document_decision=final_authorization.decision,
                        original_context=original,
                        final_authorization=final_authorization,
                        checkpoint_ref=self._checkpoint_reference(previous, now=now),
                    )
                )

            self._clarification.complete_document_subjects_v5_from_store(
                **common,
                route_composer=self,
                on_complete=accept_complete,
                defer_execution_cleanup=self._multi_goal_execution_enabled,
            )
        except (
            ValueError,
            RuntimeError,
            KeyError,
            PendingRouteStateUnavailable,
            ScopeRegistryVersionUnavailable,
        ):
            return RoutePlanningResult(
                status="failed", reason_codes=("MULTI_GOAL_CONTINUATION_UNAVAILABLE",)
            )
        return self._multi_goal_result(handoffs[0])

    def _checkpoint_reference(self, state, *, now: datetime) -> str | None:
        if not self._multi_goal_execution_enabled:
            return None
        if self._goal_continuation_references is None:
            raise PendingRouteStateUnavailable("execution continuation store unavailable")
        return self._goal_continuation_references.reference_for_pending(state, now=now)

    def terminate_multi_goal_handoff(self, handoff: MultiGoalRouteHandoffV1) -> None:
        """An aborted Execution cannot leave a resumable state that repeats completed work."""
        if handoff.pending_state is not None and self._clarification is not None:
            self._clarification.terminate_goals(handoff.pending_state, now=self._clock())

    def compose_v3(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        resolved: ResolvedGoalsV1,
        grant: AuthorizedScopeGrantV3,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        document_decision: GoalDocumentAuthorizationDecisionV1
        | GoalDocumentAuthorizationDecisionV2
        | None = None,
        pending: IssuedPendingRouteState | None = None,
        previous_pending_state: PendingRouteStateV2 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
    ) -> RoutePlanV3:
        plan = self._build_v3_candidate(
            packet=packet,
            envelope=envelope,
            resolved=resolved,
            grant=grant,
            goal_ids=goal_ids,
            goal_registry=goal_registry,
            pending=pending,
            previous_pending_state=previous_pending_state,
            transition=transition,
        )
        validator = MultiGoalRoutePlanValidator(
            goal_registry, record_range_lookup_enabled=self.record_range_lookup_enabled
        )
        validate = validator.validate_v6 if type(plan) is RoutePlanV6 else validator.validate_v3
        return validate(
            plan,
            grant=grant,
            envelope=envelope,
            packet=packet,
            resolved=resolved,
            goal_ids=goal_ids,
            document_decision=document_decision,
            pending_state=pending.state if pending else None,
            previous_pending_state=previous_pending_state,
            transition=transition,
        )

    def _build_v3_candidate(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        resolved: ResolvedGoalsV1,
        grant: AuthorizedScopeGrantV3,
        goal_ids: Mapping[str, str],
        goal_registry: GoalRegistry,
        pending: IssuedPendingRouteState | None = None,
        previous_pending_state: PendingRouteStateV2 | PendingRouteStateV5 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
    ) -> RoutePlanV3:
        """Opt-in v3 assembly within the existing route owner; no live dispatch."""

        resolved = ResolvedGoalsV1.model_validate(resolved.model_dump(mode="json"))
        if self._validator.registry_hash != goal_registry.registry_hash:
            raise MultiGoalRouteCompositionUnavailable("GOAL_REGISTRY_MISMATCH")
        candidate = resolved.candidate
        if not candidate.goal_candidates:
            raise MultiGoalRouteCompositionUnavailable("NO_EXECUTABLE_GOAL")
        if (
            grant.scope_outcome != "full"
            or set(goal_ids) != {item.candidate_id for item in candidate.goal_candidates}
            or len(set(goal_ids.values())) != len(candidate.goal_candidates)
            or set(goal_ids.values()) != {item.goal_id for item in grant.goal_grants}
        ):
            raise MultiGoalRouteCompositionUnavailable("INSTANCE_GRANT_MISMATCH")
        pending_state = pending.state if pending is not None else None
        if (previous_pending_state is None) != (transition is None):
            raise MultiGoalRouteCompositionUnavailable("MULTI_GOAL_RESUME_PLAN_UNAVAILABLE")
        if transition is not None and (transition.grant != grant or transition.pending != pending):
            raise MultiGoalRouteCompositionUnavailable("PENDING_STATE_MISMATCH")
        if pending_state is not None and not isinstance(pending_state, PendingRouteStateV2):
            raise MultiGoalRouteCompositionUnavailable("MULTI_GOAL_RESUME_PLAN_UNAVAILABLE")
        if (
            previous_pending_state is None
            and pending_state is not None
            and (pending_state.route_plan_revision != 1)
        ):
            raise MultiGoalRouteCompositionUnavailable("MULTI_GOAL_RESUME_PLAN_UNAVAILABLE")
        if (
            previous_pending_state is not None
            and pending_state is not None
            and (
                pending_state.route_plan_revision != previous_pending_state.route_plan_revision + 1
            )
        ):
            raise MultiGoalRouteCompositionUnavailable("MULTI_GOAL_RESUME_PLAN_UNAVAILABLE")
        if pending_state is not None and (
            {item.candidate_id for item in pending_state.goal_states} != set(goal_ids)
        ):
            raise MultiGoalRouteCompositionUnavailable("PENDING_STATE_MISMATCH")
        has_missing = any(local.missing_requirements for local in resolved.goal_resolutions)
        if has_missing != (pending_state is not None):
            raise MultiGoalRouteCompositionUnavailable("PENDING_STATE_MISMATCH")
        if any(
            local.conflicts and not local.missing_requirements
            for local in resolved.goal_resolutions
        ):
            raise MultiGoalRouteCompositionUnavailable("GOAL_CONSTRAINT_BINDING_UNAVAILABLE")
        if any(
            dependency not in goal_ids
            for item in candidate.goal_candidates
            for dependency in item.depends_on_candidate_ids
        ):
            raise MultiGoalRouteCompositionUnavailable("GOAL_BLOCKED_BY_UNMAPPED")
        from app.domain.agent_run.understanding import resolved_candidate_delivery

        delivery_intent = resolved_candidate_delivery(
            candidate, envelope.delivery_preference, packet.effective_query
        )

        goals: list[GoalSpecV2] = []
        state_for_identity = pending_state or previous_pending_state
        pending_by_candidate = (
            {item.candidate_id: item for item in state_for_identity.goal_states}
            if state_for_identity is not None
            else {}
        )
        pending_by_goal = (
            {item.goal_id: item for item in pending_state.goal_states}
            if pending_state is not None
            else {}
        )
        for item, local in zip(candidate.goal_candidates, resolved.goal_resolutions):
            try:
                definition = goal_registry.require(item.goal_type)
            except KeyError as exc:
                raise MultiGoalRouteCompositionUnavailable("UNREGISTERED_GOAL_TYPE") from exc
            goal_id = goal_ids[item.candidate_id]
            instance = next((g for g in grant.goal_grants if g.goal_id == goal_id), None)
            if instance is None:
                raise MultiGoalRouteCompositionUnavailable("INSTANCE_GRANT_MISMATCH")
            if definition.structured_file_evidence_kinds and (
                instance.knowledge_base_ids or instance.document_ids or instance.attachment_refs
            ):
                from app.domain.query_routing.scope_grant import has_goal_file_record_binding

                if not (
                    self.record_range_lookup_enabled
                    and has_goal_file_record_binding(item.goal_type, instance)
                ):
                    raise MultiGoalRouteCompositionUnavailable(
                        "STRUCTURED_FILE_BINDING_UNAVAILABLE"
                    )
            entity_refs = tuple(ref.entity_id for ref in local.entity_refs)
            pending_goal = pending_by_candidate.get(item.candidate_id)
            blocked_by = tuple(
                sorted(
                    pending_by_goal[goal_ids[dependency]].requirement_id
                    for dependency in item.depends_on_candidate_ids
                    if pending_by_goal and pending_by_goal[goal_ids[dependency]].status != "ready"
                )
            )
            requirements = tuple(
                EvidenceRequirement(
                    requirement_id=_stable_id("evidence-requirement", goal_id, kind),
                    evidence_kind=kind,
                    subject_refs=entity_refs,
                )
                for kind in definition.required_kinds_for_source(
                    structured_file_lookup=bool(instance.knowledge_base_ids)
                    and item.goal_type == "business.order.lookup"
                )
            )
            requirement_id = (
                pending_goal.requirement_id if pending_goal is not None else item.candidate_id
            )
            analysis = AnalysisBindingV1.from_resolved(
                local, goal_id=goal_id, requirement_id=requirement_id
            )
            goals.append(
                GoalSpecV2(
                    **({"analysis_binding": analysis} if analysis else {}),
                    analysis_answer=local.analysis_answer_for(item),
                    goal_id=goal_id,
                    ordinal=item.ordinal,
                    domain=definition.domain,
                    goal_type=item.goal_type,
                    objective=item.objective,
                    standalone_query=item.standalone_query,
                    requirement_id=requirement_id,
                    requirement_span_ref=item.requirement_span.model_dump(),
                    subjects=tuple(
                        GoalSubjectRefV1(
                            subject_id=subject.subject_id,
                            display_label=derived_subject_label(
                                grant, goal_id, item, subject, packet.effective_query
                            ),
                        )
                        for subject in item.subject_mentions
                    ),
                    output_intent=item.output_intent,
                    document_answer_purpose=item.document_answer_purpose,
                    overview_points=item.overview_points,
                    entity_refs=entity_refs,
                    resolved_slot_refs=local.resolved_slot_refs,
                    constraint_refs=goal_constraint_refs(
                        local,
                        requirement_id=requirement_id,
                    ),
                    evidence_requirements=requirements,
                    depends_on_goal_ids=tuple(
                        goal_ids[dependency] for dependency in item.depends_on_candidate_ids
                    ),
                    blocked_by_requirement_ids=blocked_by,
                    confidence=item.confidence,
                )
            )
        plan_type = (
            RoutePlanV6
            if any(g.analysis_version for g in resolved.goal_resolutions)
            else RoutePlanV3
        )
        plan = plan_type(
            **(
                {"schema_version": ROUTE_PLAN_V6_SCHEMA_VERSION} if plan_type is RoutePlanV6 else {}
            ),
            route_plan_id=(
                state_for_identity.route_plan_id
                if state_for_identity is not None
                else _stable_id("route-plan", envelope.request_context.request_id)
            ),
            revision=(
                pending_state.route_plan_revision
                if pending_state is not None
                else previous_pending_state.route_plan_revision + 1
                if previous_pending_state is not None
                else 1
            ),
            disposition="clarify" if pending_state is not None else "proceed",
            request_ref=RequestRef(
                request_id=envelope.request_context.request_id,
                trace_id=envelope.request_context.trace_id,
                query_envelope_hash=canonical_sha256(envelope),
                context_packet_id=packet.context_packet_id,
                context_packet_revision=1,
            ),
            query_resolution=_query_resolution(packet),
            goals=tuple(goals),
            unmapped_requirements=_unmapped_refs(resolved),
            scope=RouteScopeV3(
                scope_intent=_default_scope_intent(envelope),
                authorized_scope_grant_ref=grant.to_route_ref_v3(),
                scope_outcome=grant.scope_outcome,
            ),
            delivery_intent=delivery_intent,
            policy_summary=PolicySummary(
                semantic_confidence=candidate.confidence,
                missing_requirements=(
                    pending_state.missing_requirements if pending_state is not None else ()
                ),
                goal_registry_version=goal_registry.registry_version,
                slot_schema_version="deterministic-slots.v1",
                policy_snapshot_version=envelope.runtime_snapshot.configuration_version,
            ),
            clarification=(
                ClarificationRequest(
                    clarification_id=_stable_id(
                        "clarification", pending_state.pending_state_id, str(pending_state.attempt)
                    ),
                    pending_route_state_ref=pending_state.pending_state_id,
                    missing_requirements=pending_state.missing_requirements,
                    metric_choice_ref=metric_choice_ref(pending_state),
                    proposal_ref=display_ref(pending_state),
                    safe_question=goal_slot_question(
                        pending_state,
                        resolved=resolved,
                        time_reply=envelope.query_input.raw_query
                        if self.record_range_lookup_enabled
                        else None,
                    ),
                    attempt=pending_state.attempt,
                    max_attempts=pending_state.max_attempts,
                    expires_at=pending_state.expires_at,
                    resume_token=pending.resume_token,
                )
                if pending_state is not None and pending is not None
                else None
            ),
            lineage=RoutePlanLineage(
                caused_by_trace_id=(
                    previous_pending_state.causality_trace_id
                    if previous_pending_state is not None
                    else None
                ),
                resumes_pending_state_id=(
                    previous_pending_state.pending_state_id
                    if previous_pending_state is not None
                    else None
                ),
                previous_route_plan_id=(
                    previous_pending_state.route_plan_id
                    if previous_pending_state is not None
                    else None
                ),
                previous_route_plan_revision=(
                    previous_pending_state.route_plan_revision
                    if previous_pending_state is not None
                    else None
                ),
            ),
        )
        return plan

    def compose_continuation_v5(
        self,
        *,
        state: PendingRouteStateV5,
        original: OriginalGoalRoutingContextV1,
        current_envelope: QueryEnvelope,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1,
        goal_registry: GoalRegistry,
    ) -> RoutePlanV5:
        """Project authorized names without changing the original Goal semantics."""

        decision = final_authorization.decision
        context = GoalContinuationContextV1.bind(
            state=state,
            original=original,
            current=current_envelope,
            current_grant_hash=decision.grant.grant_hash,
        )
        packet = current_continuation_packet(context, original=original, current=current_envelope)
        transition = MultiGoalClarificationTransition(
            goal_states=tuple(state.goal_states),
            grant=decision.grant,
            pending=None,
            document_decision=decision,
        )
        base = self._build_v3_candidate(
            packet=packet,
            envelope=current_envelope,
            resolved=original.resolved_goals,
            grant=decision.grant,
            goal_ids=original.goal_ids,
            goal_registry=goal_registry,
            previous_pending_state=state,
            transition=transition,
        )
        names = {
            (item.goal_id, item.subject_id): item.display_name
            for item in final_authorization.verified_names
        }
        goals = [
            goal.model_copy(
                update={
                    "subjects": tuple(
                        item.model_copy(
                            update={
                                "display_label": names[(goal.goal_id, item.subject_id)],
                            }
                        )
                        for item in goal.subjects
                    ),
                }
            ).model_dump(mode="json")
            for goal in base.goals
        ]
        plan = RoutePlanV5.model_validate(
            base.model_dump(mode="json")
            | {
                "schema_version": "route-plan.v5",
                "goals": goals,
                "continuation_context": context.model_dump(mode="json"),
                "document_subject_source_hash": document_subject_source_hash(
                    original=original,
                    state=state,
                    envelope=current_envelope,
                    final_authorization=final_authorization,
                ),
            }
        )
        return MultiGoalRoutePlanValidator(
            goal_registry, record_range_lookup_enabled=self.record_range_lookup_enabled
        ).validate_v5(
            plan,
            grant=decision.grant,
            envelope=current_envelope,
            original=original,
            previous_pending_state=state,
            final_authorization=final_authorization,
        )

    def compose_continuation_v4(
        self,
        *,
        state: PendingRouteStateV4,
        original: OriginalGoalRoutingContextV1,
        current_envelope: QueryEnvelope,
        document_decision: GoalDocumentAuthorizationDecisionV1,
        goal_registry: GoalRegistry,
    ) -> RoutePlanV4:
        """Validate a current-request plan with explicit old-semantic lineage.

        This internal v4 plan is not accepted by the legacy Execution adapter.
        """

        target = next(
            (
                item
                for item in state.goal_states
                if item.goal_id == state.clarification_target_goal_id
            ),
            None,
        )
        reply = document_decision.reply_match
        if (
            state.status != "open"
            or target is None
            or target.missing_requirements != ("document_identity",)
            or reply is None
            or reply.binding is None
            or reply.candidate_id != target.candidate_id
            or any(
                item.missing_requirements
                for item in state.goal_states
                if item.goal_id != target.goal_id
            )
            or any(item.missing_requirements for item in original.resolved_goals.goal_resolutions)
            or document_decision.grant.scope_outcome != "full"
            or document_decision.grant.request_id != current_envelope.request_context.request_id
        ):
            raise MultiGoalRouteCompositionUnavailable("CONTINUATION_NOT_COMPLETE")
        context = GoalContinuationContextV1.bind(
            state=state,
            original=original,
            current=current_envelope,
            current_grant_hash=document_decision.grant.grant_hash,
        )
        packet = current_continuation_packet(
            context,
            original=original,
            current=current_envelope,
        )
        base = self.compose_v3(
            packet=packet,
            envelope=current_envelope,
            resolved=original.resolved_goals,
            grant=document_decision.grant,
            goal_ids=original.goal_ids,
            goal_registry=goal_registry,
            document_decision=document_decision,
        )
        by_candidate = {item.candidate_id: item for item in state.goal_states}
        if [item.goal_id for item in base.goals] != [item.goal_id for item in state.goal_states]:
            raise MultiGoalRouteCompositionUnavailable("CONTINUATION_GOALS_CHANGED")
        payload = base.model_dump(mode="json") | {
            "schema_version": "route-plan.v4",
            "route_plan_id": state.route_plan_id,
            "revision": state.route_plan_revision + 1,
            "goals": [
                goal.model_copy(
                    update={
                        "requirement_id": by_candidate[source.candidate_id].requirement_id,
                        "constraint_refs": tuple(
                            ref.model_copy(
                                update={
                                    "origin_requirement_id": by_candidate[
                                        source.candidate_id
                                    ].requirement_id,
                                }
                            )
                            for ref in goal.constraint_refs
                        ),
                    }
                ).model_dump(mode="json")
                for goal, source in zip(
                    base.goals, original.resolved_goals.candidate.goal_candidates
                )
            ],
            "lineage": RoutePlanLineage(
                caused_by_trace_id=state.causality_trace_id,
                resumes_pending_state_id=state.pending_state_id,
                previous_route_plan_id=state.route_plan_id,
                previous_route_plan_revision=state.route_plan_revision,
            ).model_dump(mode="json"),
            "continuation_context": context.model_dump(mode="json"),
        }
        plan = RoutePlanV4.model_validate(payload)
        if (
            plan.request_ref.context_packet_id != packet.context_packet_id
            or plan.query_resolution.effective_query != original.packet.effective_query
            or plan.scope.authorized_scope_grant_ref != document_decision.grant.to_route_ref_v3()
            or any(
                goal.requirement_span_ref.model_dump(mode="json")
                != source.requirement_span.model_dump(mode="json")
                for goal, source in zip(
                    plan.goals, original.resolved_goals.candidate.goal_candidates
                )
            )
        ):
            raise MultiGoalRouteCompositionUnavailable("CONTINUATION_LINEAGE_MISMATCH")
        return plan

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
                safe_question=(
                    analytics_metric_question(
                        routed.resolved.time_range if routed.resolved else None
                    )
                    if focus.requirement == "objective"
                    and issued.state.unresolved_goal_types
                    and set(issued.state.unresolved_goal_types)
                    <= {"business.descriptive_analysis", "business.comparison"}
                    else focus.safe_question
                ),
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
                safe_message_key=_safe_rejection_message_key(
                    code,
                    unsupported=routed.handling_action == "unsupported",
                ),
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
            if has_historical_analysis_ref(envelope)
            else RouteScope(**scope_values)
        )
        plan_type = RoutePlanV2 if has_historical_analysis_ref(envelope) else RoutePlan
        return plan_type(
            route_plan_id=route_plan_id,
            revision=revision,
            disposition=disposition,
            request_ref=RequestRef(
                request_id=envelope.request_context.request_id,
                trace_id=envelope.request_context.trace_id,
                query_envelope_hash=canonical_sha256(envelope),
                context_packet_id=packet.context_packet_id,
                # Each assembled ContextPacket has a new identity and starts at
                # artifact revision 1.  The captured message-store revision is
                # separate conversation lineage and can validly be zero for a
                # new session's first turn.
                context_packet_revision=1,
            ),
            query_resolution=_query_resolution(packet),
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
        validated = self._validator.validate(plan, grant=grant)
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
        # No executable plan or scope may accompany a request to select a
        # missing source. Send the validated question through the chat terminal.
        if pending and pending.missing_requirements == (ATTACHMENT_SELECTION,):
            return RoutePlanningResult(
                status="clarify",
                clarification=validated.clarification,
                pending_state=pending,
                reason_codes=validated.policy_summary.authorization_reason_codes,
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


def _unmapped_refs(resolved: ResolvedGoalsV1) -> tuple[UnmappedRequirementRefV1, ...]:
    return tuple(
        UnmappedRequirementRefV1(
            requirement_id=item.candidate_id,
            ordinal=item.ordinal,
            requirement_span_ref=item.requirement_span.model_dump(),
            safe_reason_code=item.safe_reason_code,
            blocked_by_requirement_ids=item.depends_on_candidate_ids,
        )
        for item in resolved.candidate.unmapped_requirements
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


def _safe_rejection_message_key(code: str, *, unsupported: bool = False) -> str:
    if code == SEMANTIC_UNDERSTANDING_UNAVAILABLE:
        return "route.semantic_understanding.unavailable"
    if code == "CLARIFICATION_ATTEMPTS_EXHAUSTED":
        return "route.clarification.exhausted"
    if code in {
        "CAPABILITY_NOT_AVAILABLE",
        "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",
        "GOAL_MAPPING_NOT_AVAILABLE",
        "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",
    }:
        return "route.capability.not_available"
    if unsupported:
        return "route.request.unsupported"
    return "route.scope.not_available"


def _stable_id(prefix: str, *values: str) -> str:
    digest = hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"
