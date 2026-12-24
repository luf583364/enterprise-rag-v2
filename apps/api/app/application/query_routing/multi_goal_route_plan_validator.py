"""Application-layer proof for an internal multi-goal route; no execution cutover."""

from __future__ import annotations

import hashlib
from app.domain.query_routing.metric_choice import metric_choice_ref
from app.domain.query_routing.analysis_binding import AnalysisPeriodV1
from app.domain.query_routing.analysis_proposal import display_ref
from collections.abc import Mapping
from typing import Any

from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentSubjectFinalAuthorizationV1,
    require_document_scope_derivation,
)
from app.application.query_routing.route_clarification_service import (
    MultiGoalClarificationTransition,
    _resolved_goal_states,
    goal_slot_question,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.policy import GOAL_CAPABILITY_REQUIREMENTS
from app.domain.agent_run.resolver import (
    ResolvedGoalV1,
    ResolvedGoalsV1,
    derived_subject_label,
    validate_requirement_span_coverage,
)
from app.domain.agent_run.understanding import MultiGoalUnderstandingError, RequirementSpanV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.continuation_context import (
    GoalContinuationContextV1,
    current_continuation_packet,
)
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import (
    PendingRouteStateUnavailable,
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
    PendingRouteStateV6,
    hash_authorized_document_id,
    hash_resume_token,
)
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import GoalConstraintRefV1, RoutePlanV3, RoutePlanV6
from app.domain.query_routing.analysis_binding import AnalysisBindingV1, ANALYSIS_GOALS
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
    _find_forbidden_field,
    _unresolved_blocking_slots,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


def validate_unmapped_rejection(
    candidate: RoutePlanV3,
    *,
    packet: ContextPacket,
    envelope: QueryEnvelope,
) -> RoutePlanV3:
    """Recheck a nonexecuting rejection against this request and its original spans."""
    plan = RoutePlanV3.model_validate(candidate.model_dump(mode="json"))
    if (
        type(candidate) is not RoutePlanV3
        or plan.disposition != "reject"
        or plan.goals
        or not plan.unmapped_requirements
        or plan.scope.authorized_scope_grant_ref is not None
        or plan.scope.scope_outcome != "denied"
        or plan.request_ref.request_id != envelope.request_context.request_id
        or plan.request_ref.trace_id != envelope.request_context.trace_id
        or plan.request_ref.query_envelope_hash != canonical_sha256(envelope)
        or plan.request_ref.context_packet_id != packet.context_packet_id
        or plan.request_ref.context_packet_revision != 1
        or packet.envelope.request_id != envelope.request_context.request_id
        or packet.envelope.raw_query != envelope.query_input.raw_query
        or packet.envelope.release_id != envelope.runtime_snapshot.release_id
        or plan.query_resolution.effective_query != packet.effective_query
        or plan.scope.scope_intent.requested_resource_refs != envelope.requested_resources
        or plan.policy_summary.policy_snapshot_version
        != envelope.runtime_snapshot.configuration_version
    ):
        raise ValueError("UNMAPPED_REJECTION_SOURCE_MISMATCH")
    ordinal_by_id = {item.requirement_id: item.ordinal for item in plan.unmapped_requirements}
    if any(
        ordinal_by_id.get(dependency, item.ordinal) >= item.ordinal
        for item in plan.unmapped_requirements
        for dependency in item.blocked_by_requirement_ids
    ):
        raise ValueError("UNMAPPED_REJECTION_DEPENDENCY_MISMATCH")
    validate_requirement_span_coverage(
        tuple(
            RequirementSpanV1.model_validate(item.requirement_span_ref.model_dump())
            for item in plan.unmapped_requirements
        ),
        packet.effective_query,
    )
    return plan


def goal_constraint_refs(
    local: ResolvedGoalV1,
    *,
    requirement_id: str,
) -> tuple[GoalConstraintRefV1, ...]:
    """Project only deterministic slots; candidate values never become bindings.

    The requirement owns the constraint. Shared-source provenance remains in
    the verified candidate/ResolvedGoals source bound to this same route.
    Unresolved versions deliberately produce no resolved constraint reference.
    """

    kinds = {
        "time_scope": "time",
        "business_identifier": "business_identifier",
        "comparison_basis": "comparison_basis",
        "metric": "metric",
    }
    return tuple(
        GoalConstraintRefV1(
            kind=kinds[parts[1]],
            resolved_ref=ref,
            origin_requirement_id=requirement_id,
        )
        for ref in local.resolved_slot_refs
        if len(parts := ref.split(":", 2)) == 3 and parts[0] == "slot" and parts[1] in kinds
    )


def document_subject_source_hash(
    *,
    original: OriginalGoalRoutingContextV1,
    state: PendingRouteStateV5,
    envelope: QueryEnvelope,
    final_authorization: GoalDocumentSubjectFinalAuthorizationV1,
) -> str:
    """Seal original mentions, reviewed replies, and current authorized names in order."""

    decision = final_authorization.decision
    if (
        state.status != "open"
        or state.query_envelope_hash != original.query_envelope_hash
        or state.current_request_id == envelope.request_context.request_id
        or final_authorization.pending_state_hash != state.state_hash
        or final_authorization.current_query_envelope_hash != canonical_sha256(envelope)
        or final_authorization.reply_query_hash != canonical_sha256(envelope.query_input.raw_query)
        or decision.grant.request_id != envelope.request_context.request_id
    ):
        raise RoutePlanValidationError(
            "DOCUMENT_LINEAGE_MISMATCH",
            path="continuation_context",
            detail="V5 state or current reply changed",
        )
    mentions = tuple(
        (
            original.goal_ids[goal.candidate_id],
            original.requirement_ids[goal.candidate_id],
            goal.candidate_id,
            index,
            mention,
        )
        for goal in original.resolved_goals.candidate.goal_candidates
        if goal.goal_type == "knowledge.question_answer"
        for index, mention in enumerate(goal.subject_mentions, start=1)
    )
    states = state.document_subject_states
    names = final_authorization.verified_names
    bindings = decision.subject_bindings
    if len(mentions) != len(states) or len(states) != len(names) or len(names) != len(bindings):
        raise RoutePlanValidationError(
            "DOCUMENT_LINEAGE_MISMATCH", path="goals", detail="V5 subject count changed"
        )
    parts = []
    for (goal_id, requirement_id, candidate_id, ordinal, mention), saved, name, bound in zip(
        mentions, states, names, bindings
    ):
        binding = bound.subject_binding
        if (
            (
                saved.goal_id,
                saved.requirement_id,
                saved.candidate_id,
                saved.subject_ordinal,
                saved.subject_id,
            )
            != (goal_id, requirement_id, candidate_id, ordinal, mention.subject_id)
            or (name.goal_id, name.subject_id) != (goal_id, mention.subject_id)
            or (bound.goal_id, binding.subject_id) != (goal_id, mention.subject_id)
            or hashlib.sha256(name.display_name.encode("utf-8")).hexdigest()
            != binding.binding.matched_name_sha256
        ):
            raise RoutePlanValidationError(
                "DOCUMENT_LINEAGE_MISMATCH", path="goals", detail="V5 subject identity changed"
            )
        prior = saved.confirmed_identity
        if prior is None:
            if (
                saved.subject_id != state.clarification_target_subject_id
                or saved.goal_id != state.clarification_target_goal_id
            ):
                raise RoutePlanValidationError(
                    "DOCUMENT_LINEAGE_MISMATCH", path="goals", detail="V5 final target changed"
                )
            reply = (
                envelope.request_context.request_id,
                canonical_sha256(envelope),
                final_authorization.reply_query_hash,
            )
        else:
            document = binding.binding
            if (
                prior.kb_id_sha256 != hash_authorized_document_id("kb_id", document.kb_id)
                or prior.document_id_sha256
                != hash_authorized_document_id("document_id", document.document_id)
                or prior.release_id_sha256
                != hash_authorized_document_id("release_id", document.release_id)
                or prior.revision_id_sha256
                != hash_authorized_document_id("revision_id", document.revision_id)
                or prior.content_hash != document.content_hash
                or prior.matched_name_sha256 != document.matched_name_sha256
            ):
                raise RoutePlanValidationError(
                    "DOCUMENT_LINEAGE_MISMATCH", path="goals", detail="V5 saved document changed"
                )
            reply = (
                saved.reply_source_request_id,
                saved.reply_source_envelope_hash,
                saved.reply_source_query_hash,
            )
        parts.append(
            {
                "goal_id": goal_id,
                "candidate_id": candidate_id,
                "subject_id": mention.subject_id,
                "subject_ordinal": ordinal,
                "original_label_hash": canonical_sha256(mention.label),
                "original_span_hash": canonical_sha256(mention.span) if mention.span else None,
                "reply_source": reply,
                "authorized_name_hash": hashlib.sha256(
                    name.display_name.encode("utf-8")
                ).hexdigest(),
            }
        )
    return canonical_sha256(
        {
            "schema_version": "document-subject-source.v1",
            "original_context_hash": canonical_sha256(original),
            "pending_state_hash": state.state_hash,
            "current_query_envelope_hash": canonical_sha256(envelope),
            "decision_hash": decision.decision_hash,
            "subjects": parts,
        }
    )


class MultiGoalRoutePlanValidator(RoutePlanValidator):
    """Explicit source-backed v3 validator; the old entry point stays closed."""

    def __init__(self, registry, *, record_range_lookup_enabled: bool = False):
        super().__init__(registry)
        self._record_range_lookup_enabled = record_range_lookup_enabled

    def validate_v3(
        self,
        candidate: RoutePlanV3 | Mapping[str, Any],
        **proof: Any,
    ) -> RoutePlanV3:
        if "continuation_source" in proof:
            raise ValueError("v4 continuation requires validate_v4")
        return self._validate_multi(candidate, **proof)

    def validate_v6(self, candidate: RoutePlanV6, **proof: Any) -> RoutePlanV6:
        return self._validate_multi(candidate, typed_analysis=True, **proof)

    def validate_v4(
        self,
        candidate: RoutePlanV4,
        *,
        grant: AuthorizedScopeGrantV3,
        envelope: QueryEnvelope,
        original: OriginalGoalRoutingContextV1,
        previous_pending_state: PendingRouteStateV4,
        document_decision: GoalDocumentAuthorizationDecisionV1,
    ) -> RoutePlanV4:
        """Verify original semantics and fresh authorization without downgrading v4."""
        if not isinstance(original, OriginalGoalRoutingContextV1) or (
            type(previous_pending_state) is not PendingRouteStateV4
            or not isinstance(document_decision, GoalDocumentAuthorizationDecisionV1)
        ):
            raise ValueError("v4 continuation proof missing")
        original = OriginalGoalRoutingContextV1.model_validate(original.model_dump(mode="json"))
        state = PendingRouteStateV4.model_validate(previous_pending_state.model_dump(mode="json"))
        context = GoalContinuationContextV1.bind(
            state=state,
            original=original,
            current=envelope,
            current_grant_hash=grant.grant_hash,
        )
        plan = RoutePlanV4.model_validate(candidate.model_dump(mode="json"))
        if plan.continuation_context != context:
            raise RoutePlanValidationError(
                "CONTINUATION_LINEAGE_MISMATCH",
                path="continuation_context",
                detail="original/current context changed",
            )
        packet = current_continuation_packet(context, original=original, current=envelope)
        transition = MultiGoalClarificationTransition(
            goal_states=_resolved_goal_states(
                original.resolved_goals, original.goal_ids, original.requirement_ids
            ),
            grant=grant,
            pending=None,
            document_decision=document_decision,
        )
        return self._validate_multi(
            plan,
            grant=grant,
            envelope=envelope,
            packet=packet,
            resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            document_decision=document_decision,
            previous_pending_state=state,
            transition=transition,
            continuation_source=original,
        )

    def validate_v5(
        self,
        candidate: RoutePlanV5,
        *,
        grant: AuthorizedScopeGrantV3,
        envelope: QueryEnvelope,
        original: OriginalGoalRoutingContextV1,
        previous_pending_state: PendingRouteStateV5,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1,
    ) -> RoutePlanV5:
        """Recheck every subject and the current Grant before Execution sees V5."""

        if (
            type(previous_pending_state) is not PendingRouteStateV5
            or type(final_authorization) is not GoalDocumentSubjectFinalAuthorizationV1
            or final_authorization.decision.grant != grant
        ):
            raise RoutePlanValidationError(
                "DOCUMENT_LINEAGE_MISMATCH", path="scope", detail="V5 final authorization missing"
            )
        original = OriginalGoalRoutingContextV1.model_validate(original.model_dump(mode="json"))
        state = PendingRouteStateV5.model_validate(previous_pending_state.model_dump(mode="json"))
        context = GoalContinuationContextV1.bind(
            state=state,
            original=original,
            current=envelope,
            current_grant_hash=grant.grant_hash,
        )
        plan = RoutePlanV5.model_validate(candidate.model_dump(mode="json"))
        if (
            plan.continuation_context != context
            or plan.document_subject_source_hash
            != document_subject_source_hash(
                original=original,
                state=state,
                envelope=envelope,
                final_authorization=final_authorization,
            )
        ):
            raise RoutePlanValidationError(
                "DOCUMENT_LINEAGE_MISMATCH",
                path="continuation_context",
                detail="V5 subject source changed",
            )
        packet = current_continuation_packet(context, original=original, current=envelope)
        transition = MultiGoalClarificationTransition(
            goal_states=_resolved_goal_states(
                original.resolved_goals, original.goal_ids, original.requirement_ids
            ),
            grant=grant,
            pending=None,
            document_decision=final_authorization.decision,
        )
        return self._validate_multi(
            plan,
            grant=grant,
            envelope=envelope,
            packet=packet,
            resolved=original.resolved_goals,
            goal_ids=original.goal_ids,
            document_decision=final_authorization.decision,
            previous_pending_state=state,
            transition=transition,
            continuation_source=original,
            final_authorization=final_authorization,
        )

    def _validate_multi(
        self,
        candidate: RoutePlanV3 | Mapping[str, Any],
        *,
        grant: AuthorizedScopeGrantV3,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        document_decision: GoalDocumentAuthorizationDecisionV1
        | GoalDocumentAuthorizationDecisionV2
        | None = None,
        pending_state: PendingRouteStateV2 | None = None,
        previous_pending_state: PendingRouteStateV2 | PendingRouteStateV5 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
        continuation_source: OriginalGoalRoutingContextV1 | None = None,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1 | None = None,
        typed_analysis: bool = False,
    ) -> RoutePlanV3:
        """Internal-only route proof; it does not permit v3 Execution binding."""

        try:
            grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump())
            if grant.document_scope_derivation is not None:
                if document_decision is None or document_decision.grant != grant:
                    raise ValueError("document derivation decision missing")
                require_document_scope_derivation(document_decision)
        except ValueError as exc:
            raise RoutePlanValidationError(
                "DOCUMENT_LINEAGE_MISMATCH", path="scope", detail="document derivation invalid"
            ) from exc

        raw = (
            candidate.model_dump(mode="json")
            if isinstance(candidate, RoutePlanV3)
            else dict(candidate)
        )
        forbidden = _find_forbidden_field(raw)
        if forbidden is not None:
            path, field = forbidden
            raise RoutePlanValidationError("FORBIDDEN_EXECUTION_FIELD", path=path, detail=field)
        if typed_analysis != any(item.analysis_version for item in resolved.goal_resolutions):
            raise ValueError("LF_ANALYTICS_VERSION_MISMATCH")
        if typed_analysis and (continuation_source is not None or final_authorization is not None):
            raise ValueError("LF_ANALYTICS_SOURCE_INVALID")
        plan_type = (
            RoutePlanV6
            if typed_analysis
            else RoutePlanV5
            if final_authorization is not None
            else RoutePlanV4
            if continuation_source is not None
            else RoutePlanV3
        )
        plan = plan_type.model_validate(raw)
        self._validate_registry_version(plan)
        from app.domain.agent_run.understanding import resolved_candidate_delivery

        if (
            plan.request_ref.request_id != envelope.request_context.request_id
            or plan.request_ref.trace_id != envelope.request_context.trace_id
            or plan.request_ref.query_envelope_hash != canonical_sha256(envelope)
            or plan.request_ref.context_packet_id != packet.context_packet_id
            or plan.request_ref.context_packet_revision != 1
            or packet.envelope.request_id != envelope.request_context.request_id
            or packet.envelope.raw_query != envelope.query_input.raw_query
            or packet.envelope.release_id != envelope.runtime_snapshot.release_id
            or plan.query_resolution.effective_query != packet.effective_query
            or plan.scope.scope_intent.requested_resource_refs != envelope.requested_resources
            or plan.delivery_intent
            != resolved_candidate_delivery(
                resolved.candidate, envelope.delivery_preference, packet.effective_query
            )
            or plan.policy_summary.policy_snapshot_version
            != envelope.runtime_snapshot.configuration_version
        ):
            raise RoutePlanValidationError(
                "REQUEST_CONTEXT_MISMATCH", path="request_ref", detail="request binding mismatch"
            )
        if (
            grant.scope_outcome != "full"
            or plan.disposition not in {"proceed", "clarify"}
            or plan.scope.scope_outcome != "full"
            or plan.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
            or grant.request_id != envelope.request_context.request_id
            or grant.trace_id != envelope.request_context.trace_id
            or grant.actor_id != envelope.actor_context.actor_id
            or grant.role != envelope.actor_context.role
            or grant.authorization_revision != envelope.actor_context.authorization_revision
            or grant.query_envelope_hash != canonical_sha256(envelope)
            or grant.release_id != envelope.runtime_snapshot.release_id
            or grant.goal_registry_version != self.registry_version
            or grant.capability_registry_version
            != envelope.runtime_snapshot.capability_registry_version
            or grant.data_profile_version != envelope.runtime_snapshot.data_profile_version
            or grant.source_binding_version != envelope.runtime_snapshot.source_binding_version
        ):
            raise RoutePlanValidationError(
                "INSTANCE_GRANT_MISMATCH", path="scope", detail="v3 Grant does not bind route"
            )
        if previous_pending_state is not None:
            previous_type = (
                PendingRouteStateV6
                if type(previous_pending_state) is PendingRouteStateV6
                else PendingRouteStateV5
                if type(previous_pending_state) is PendingRouteStateV5
                else PendingRouteStateV4
                if type(previous_pending_state) is PendingRouteStateV4
                else PendingRouteStateV2
            )
            previous_pending_state = previous_type.model_validate(
                previous_pending_state.model_dump(mode="json")
            )
            if type(previous_pending_state) is PendingRouteStateV4 and (
                document_decision is None
                or document_decision.grant != grant
                or document_decision.reply_match is None
                or document_decision.reply_match.binding is None
                or (pending_state is None and continuation_source is None)
                or transition is None
                or {
                    item.candidate_id
                    for item in previous_pending_state.goal_states
                    if "document_identity" in item.missing_requirements
                }
                != {document_decision.reply_match.candidate_id}
            ):
                raise RoutePlanValidationError(
                    "DOCUMENT_LINEAGE_MISMATCH",
                    path="lineage",
                    detail="document-to-slot transition requires final verified document reply",
                )
        if (previous_pending_state is None) != (transition is None):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="lineage", detail="transition required"
            )
        if type(previous_pending_state) is PendingRouteStateV6:
            if transition is None or transition.subject_selection is None:
                raise ValueError("subject selection proof missing")
            transition.subject_selection.require(
                state=previous_pending_state, resolved=resolved, packet=packet, grant=grant
            )
            from app.application.query_routing.route_clarification_service import (
                _require_goal_scope_ceiling,
            )

            _require_goal_scope_ceiling(transition.subject_selection.context, grant)
        if transition is not None and (
            transition.grant != grant
            or (transition.pending.state if transition.pending is not None else None)
            != pending_state
        ):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="lineage", detail="transition binding mismatch"
            )
        expected_lineage = (
            (
                previous_pending_state.route_plan_id,
                previous_pending_state.route_plan_revision,
                previous_pending_state.pending_state_id,
                previous_pending_state.causality_trace_id,
            )
            if previous_pending_state is not None
            else (None, None, None, None)
        )
        actual_lineage = (
            plan.lineage.previous_route_plan_id,
            plan.lineage.previous_route_plan_revision,
            plan.lineage.resumes_pending_state_id,
            plan.lineage.caused_by_trace_id,
        )
        if (
            actual_lineage != expected_lineage
            or (previous_pending_state is None and plan.revision != 1)
            or (
                previous_pending_state is not None
                and (
                    previous_pending_state.status != "open"
                    or plan.route_plan_id != previous_pending_state.route_plan_id
                    or plan.revision != previous_pending_state.route_plan_revision + 1
                    or previous_pending_state.current_request_id
                    == envelope.request_context.request_id
                    or previous_pending_state.actor_id != envelope.actor_context.actor_id
                    or previous_pending_state.conversation_session_id
                    != envelope.conversation_context.conversation_session_id
                    or previous_pending_state.auth_session_id
                    != envelope.actor_context.auth_session_id
                    or previous_pending_state.identity_version
                    != envelope.actor_context.identity_version
                    or previous_pending_state.actor_role != envelope.actor_context.role
                    or previous_pending_state.authorization_revision
                    != envelope.actor_context.authorization_revision
                    or previous_pending_state.release_id != envelope.runtime_snapshot.release_id
                    or previous_pending_state.configuration_version
                    != envelope.runtime_snapshot.configuration_version
                    or previous_pending_state.goal_registry_version != self.registry_version
                    or previous_pending_state.capability_registry_version
                    != envelope.runtime_snapshot.capability_registry_version
                    or previous_pending_state.standard_business_model_version
                    != envelope.runtime_snapshot.standard_business_model_version
                    or previous_pending_state.source_binding_version
                    != envelope.runtime_snapshot.source_binding_version
                    or previous_pending_state.data_profile_version
                    != envelope.runtime_snapshot.data_profile_version
                    or previous_pending_state.scope_intent != plan.scope.scope_intent
                )
            )
        ):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="lineage", detail="previous revision mismatch"
            )
        if plan.disposition == "clarify":
            if pending_state is None:
                raise RoutePlanValidationError(
                    "PENDING_STATE_MISMATCH", path="clarification", detail="v2 state required"
                )
            pending_state = PendingRouteStateV2.model_validate(
                pending_state.model_dump(mode="json")
            )
            clarification = plan.clarification
            if (
                clarification is None
                or pending_state.status != "open"
                or pending_state.query_envelope_hash != canonical_sha256(envelope)
                or pending_state.authorization_grant_hash != grant.grant_hash
                or pending_state.actor_id != envelope.actor_context.actor_id
                or pending_state.conversation_session_id
                != envelope.conversation_context.conversation_session_id
                or pending_state.auth_session_id != envelope.actor_context.auth_session_id
                or pending_state.identity_version != envelope.actor_context.identity_version
                or pending_state.actor_role != envelope.actor_context.role
                or pending_state.authorization_revision
                != envelope.actor_context.authorization_revision
                or pending_state.release_id != envelope.runtime_snapshot.release_id
                or pending_state.configuration_version
                != envelope.runtime_snapshot.configuration_version
                or pending_state.goal_registry_version != self.registry_version
                or pending_state.capability_registry_version
                != envelope.runtime_snapshot.capability_registry_version
                or pending_state.standard_business_model_version
                != envelope.runtime_snapshot.standard_business_model_version
                or pending_state.source_binding_version
                != envelope.runtime_snapshot.source_binding_version
                or pending_state.data_profile_version
                != envelope.runtime_snapshot.data_profile_version
                or pending_state.current_request_id != envelope.request_context.request_id
                or pending_state.current_trace_id != envelope.request_context.trace_id
                or pending_state.original_request_id
                != (
                    previous_pending_state.original_request_id
                    if previous_pending_state is not None
                    else envelope.request_context.request_id
                )
                or pending_state.original_trace_id
                != (
                    previous_pending_state.original_trace_id
                    if previous_pending_state is not None
                    else envelope.request_context.trace_id
                )
                or pending_state.previous_pending_state_id
                != (
                    previous_pending_state.pending_state_id
                    if previous_pending_state is not None
                    else None
                )
                or (
                    previous_pending_state is not None
                    and (
                        pending_state.attempt != previous_pending_state.attempt + 1
                        or pending_state.expires_at != previous_pending_state.expires_at
                    )
                )
                or pending_state.route_plan_id != plan.route_plan_id
                or pending_state.route_plan_revision != plan.revision
                or pending_state.scope_intent != plan.scope.scope_intent
                or pending_state.missing_requirements != plan.policy_summary.missing_requirements
                or clarification.pending_route_state_ref != pending_state.pending_state_id
                or clarification.missing_requirements != pending_state.missing_requirements
                or clarification.attempt != pending_state.attempt
                or clarification.max_attempts != pending_state.max_attempts
                or clarification.expires_at != pending_state.expires_at
                or clarification.metric_choice_ref != metric_choice_ref(pending_state)
                or pending_state.metric_choice_hash
                != (canonical_sha256(resolved.metric_choice) if resolved.metric_choice else None)
                or clarification.proposal_ref != display_ref(pending_state)
                or pending_state.proposal_binding_hash
                != (resolved.analysis_proposal.binding_hash if resolved.analysis_proposal else None)
                or clarification.safe_question
                != goal_slot_question(
                    pending_state,
                    resolved=resolved,
                    time_reply=envelope.query_input.raw_query
                    if self._record_range_lookup_enabled
                    else None,
                )
                or clarification.safe_options
                or hash_resume_token(clarification.resume_token) != pending_state.resume_token_hash
            ):
                raise RoutePlanValidationError(
                    "PENDING_STATE_MISMATCH", path="clarification", detail="state binding mismatch"
                )
        elif pending_state is not None or plan.policy_summary.missing_requirements:
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="clarification", detail="proceed has pending state"
            )
        resolved = ResolvedGoalsV1.model_validate(resolved.model_dump(mode="json"))
        try:
            resolved.validate_sources(packet.effective_query, envelope=envelope)
        except MultiGoalUnderstandingError as exc:
            raise RoutePlanValidationError(
                "REQUIREMENT_SOURCE_INVALID", path="goals", detail=str(exc)
            ) from exc
        source_goals = resolved.candidate.goal_candidates
        source_unmapped = resolved.candidate.unmapped_requirements
        if transition is not None and previous_pending_state is not None:
            requirement_ids = {
                item.candidate_id: item.requirement_id
                for item in previous_pending_state.goal_states
            }
            try:
                expected_states = _resolved_goal_states(resolved, goal_ids, requirement_ids)
            except (ValueError, KeyError, PendingRouteStateUnavailable) as exc:
                raise RoutePlanValidationError(
                    "PENDING_STATE_MISMATCH", path="goals", detail="state projection failed"
                ) from exc
            if (
                transition.goal_states != expected_states
                or (pending_state is not None and pending_state.goal_states != expected_states)
                or (
                    pending_state is None
                    and any(item.status != "ready" for item in expected_states)
                )
            ):
                raise RoutePlanValidationError(
                    "PENDING_STATE_MISMATCH", path="goals", detail="transition goals differ"
                )
        if previous_pending_state is not None and (
            len(previous_pending_state.goal_states) != len(source_goals)
            or any(
                old.candidate_id != source.candidate_id
                or old.goal_id != goal_ids.get(source.candidate_id)
                or old.goal_type != source.goal_type
                or old.ordinal != source.ordinal
                or old.requirement_text_sha256 != source.requirement_span.text_sha256
                or old.depends_on_goal_ids
                != tuple(
                    sorted(
                        goal_ids.get(dependency, "")
                        for dependency in source.depends_on_candidate_ids
                    )
                )
                for old, source in zip(previous_pending_state.goal_states, source_goals)
            )
            or len(previous_pending_state.unmapped_requirements) != len(source_unmapped)
            or any(
                old.candidate_id != source.candidate_id
                or old.ordinal != source.ordinal
                or old.requirement_text_sha256 != source.requirement_span.text_sha256
                or old.safe_reason_code != source.safe_reason_code
                or old.depends_on_candidate_ids != source.depends_on_candidate_ids
                for old, source in zip(
                    previous_pending_state.unmapped_requirements, source_unmapped
                )
            )
        ):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="goals", detail="previous requirement set changed"
            )
        if (
            previous_pending_state is not None
            and pending_state is not None
            and (
                any(
                    old.goal_id != new.goal_id
                    or old.requirement_id != new.requirement_id
                    or old.candidate_id != new.candidate_id
                    or old.requirement_text_sha256 != new.requirement_text_sha256
                    for old, new in zip(
                        previous_pending_state.goal_states, pending_state.goal_states
                    )
                )
            )
        ):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="goals", detail="successor goal identity changed"
            )
        if pending_state is not None and (
            len(pending_state.unmapped_requirements) != len(source_unmapped)
            or any(
                saved.candidate_id != source.candidate_id
                or saved.ordinal != source.ordinal
                or saved.requirement_text_sha256 != source.requirement_span.text_sha256
                or saved.safe_reason_code != source.safe_reason_code
                or saved.depends_on_candidate_ids != source.depends_on_candidate_ids
                for saved, source in zip(pending_state.unmapped_requirements, source_unmapped)
            )
        ):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH",
                path="unmapped_requirements",
                detail="pending requirement set mismatch",
            )
        if (
            set(goal_ids) != {item.candidate_id for item in source_goals}
            or len(set(goal_ids.values())) != len(source_goals)
            or len(plan.goals) != len(source_goals)
            or len(plan.unmapped_requirements) != len(source_unmapped)
        ):
            raise RoutePlanValidationError(
                "REQUIREMENT_SET_MISMATCH", path="goals", detail="instance count mismatch"
            )
        by_grant = {item.goal_id: item for item in grant.goal_grants}
        if set(by_grant) != set(goal_ids.values()):
            raise RoutePlanValidationError(
                "INSTANCE_GRANT_MISMATCH", path="goals", detail="goal ID set mismatch"
            )
        if any(item.document_ids for item in grant.goal_grants):
            if type(document_decision) is GoalDocumentAuthorizationDecisionV2:
                grouped: dict[str, list] = {}
                for item in document_decision.subject_bindings:
                    grouped.setdefault(item.goal_id, []).append(item.subject_binding)
                subjects_by_goal = {goal.goal_id: goal.subjects for goal in plan.goals}
                valid = (
                    pending_state is None
                    and (
                        previous_pending_state is None
                        and transition is None
                        and continuation_source is None
                        and final_authorization is None
                        or type(previous_pending_state) is PendingRouteStateV5
                        and transition is not None
                        and continuation_source is not None
                        and final_authorization is not None
                        and final_authorization.decision == document_decision
                    )
                    and document_decision.grant == grant
                    and bool(document_decision.request_upper_grant_hash)
                    and bool(document_decision.knowledge_snapshot_hash)
                    and set(grouped)
                    == {item.goal_id for item in grant.goal_grants if item.document_ids}
                )
                if valid:
                    for goal_id, bindings in grouped.items():
                        subjects = subjects_by_goal.get(goal_id, ())
                        if [item.subject_id for item in bindings] != [
                            item.subject_id for item in subjects
                        ] or any(
                            hashlib.sha256(subject.display_label.encode("utf-8")).hexdigest()
                            != item.binding.matched_name_sha256
                            for subject, item in zip(subjects, bindings)
                        ):
                            valid = False
                            break
                if not valid:
                    raise RoutePlanValidationError(
                        "DOCUMENT_LINEAGE_MISMATCH",
                        path="scope",
                        detail="document subject proof missing",
                    )
            elif (
                type(document_decision) is not GoalDocumentAuthorizationDecisionV1
                or document_decision.grant != grant
                or not document_decision.request_upper_grant_hash
                or not document_decision.knowledge_snapshot_hash
                or {item.goal_id for item in document_decision.document_bindings}
                != {item.goal_id for item in grant.goal_grants if item.document_ids}
                or any(
                    item.binding.kb_id not in by_grant[item.goal_id].knowledge_base_ids
                    or item.binding.document_id not in by_grant[item.goal_id].document_ids
                    for item in document_decision.document_bindings
                )
            ):
                raise RoutePlanValidationError(
                    "DOCUMENT_LINEAGE_MISMATCH", path="scope", detail="document proof missing"
                )
        pending_by_goal = (
            {item.goal_id: item for item in pending_state.goal_states}
            if pending_state is not None
            else {}
        )
        identity_by_goal = (
            {item.goal_id: item for item in (pending_state or previous_pending_state).goal_states}
            if pending_state is not None or previous_pending_state is not None
            else {}
        )
        if pending_state is not None and set(pending_by_goal) != set(goal_ids.values()):
            raise RoutePlanValidationError(
                "PENDING_STATE_MISMATCH", path="goals", detail="pending goal set mismatch"
            )
        for index, (goal, source, local) in enumerate(
            zip(plan.goals, source_goals, resolved.goal_resolutions)
        ):
            path = f"goals[{index}]"
            span = source.requirement_span
            if any(item not in goal_ids for item in source.depends_on_candidate_ids):
                raise RoutePlanValidationError(
                    "GOAL_BLOCKED_BY_UNMAPPED", path=path, detail="unmapped dependency"
                )
            expected_dependencies = tuple(
                goal_ids[item] for item in source.depends_on_candidate_ids
            )
            pending_goal = pending_by_goal.get(goal.goal_id)
            blocked_by = tuple(
                sorted(
                    pending_by_goal[dependency].requirement_id
                    for dependency in expected_dependencies
                    if pending_by_goal and pending_by_goal[dependency].status != "ready"
                )
            )
            if typed_analysis:
                if (goal.goal_type in ANALYSIS_GOALS) != bool(local.analysis_version):
                    raise ValueError("LF_ANALYTICS_BINDING_SCOPE_INVALID")
                reply_refs = [
                    ref for ref in local.resolved_slot_refs if ref.startswith("slot:threshold:")
                ]
                if local.threshold_reply or reply_refs:
                    answer = local.threshold_reply
                    if (
                        not answer
                        or reply_refs != [answer.threshold_ref]
                        or not source.analysis_answer
                        or not source.analysis_answer.needs_threshold
                        or len(plan.goals) != 1
                        or not previous_pending_state
                        or transition is None
                        or pending_state
                        or previous_pending_state.missing_requirements != ("threshold",)
                        or answer.presentation != source.analysis_answer.presentation
                    ):
                        raise ValueError("LF_THRESHOLD_SOURCE_MISMATCH")
                    answer.verify_threshold_edit(envelope.query_input.raw_query, local.metric_id)
                expected = AnalysisBindingV1.from_resolved(
                    local, goal_id=goal.goal_id, requirement_id=goal.requirement_id
                )
                choice = resolved.metric_choice
                prior_hash = (
                    previous_pending_state.metric_choice_hash if previous_pending_state else None
                )
                if choice or source.metric_alternatives or prior_hash or resolved.metric_selection:
                    if (
                        not choice
                        or len(plan.goals) != 1
                        or choice.goal_id != goal.goal_id
                        or choice.labels != source.metric_alternatives
                        or not local.time_scope
                        or choice.period != AnalysisPeriodV1.from_range(local.time_scope)
                        or local.comparison_period
                        or local.confirmed_proposal_hash
                        or resolved.analysis_proposal
                    ):
                        raise ValueError("LF_METRIC_CHOICE_MISMATCH")
                    if pending_state:
                        if previous_pending_state or resolved.metric_selection or local.metric_id:
                            raise ValueError("LF_METRIC_CHOICE_MISMATCH")
                    elif (
                        not transition
                        or not local.metric_id
                        or prior_hash != canonical_sha256(choice)
                        or choice.resolve(envelope.query_input.raw_query, resolved.metric_selection)
                        != local.metric_id
                    ):
                        raise ValueError("LF_METRIC_CHOICE_MISMATCH")
                if local.confirmed_proposal_hash and (
                    previous_pending_state is None
                    or previous_pending_state.proposal_binding_hash != local.confirmed_proposal_hash
                    or len(plan.goals) != 1
                    or pending_state is not None
                    or transition is None
                ):
                    raise ValueError("LF_ANALYTICS_PROPOSAL_MISMATCH")
                if goal.analysis_binding != expected or (
                    goal.goal_type in ANALYSIS_GOALS
                    and expected is None
                    and (pending_goal is None or pending_goal.status == "ready")
                ):
                    raise ValueError("LF_ANALYTICS_BINDING_MISMATCH")
            if pending_goal is not None and (
                pending_goal.analysis_version != local.analysis_version
                or pending_goal.candidate_id != source.candidate_id
                or pending_goal.goal_type != source.goal_type
                or pending_goal.ordinal != source.ordinal
                or pending_goal.requirement_text_sha256 != source.requirement_span.text_sha256
                or pending_goal.depends_on_goal_ids != tuple(sorted(expected_dependencies))
                or pending_goal.missing_requirements
                != tuple(sorted(set(local.missing_requirements)))
                or pending_goal.resolved_slot_refs != tuple(sorted(set(local.resolved_slot_refs)))
                or pending_goal.inherited_constraint_origins
                != tuple(sorted(set(local.inherited_constraint_origins)))
            ):
                raise RoutePlanValidationError(
                    "PENDING_STATE_MISMATCH", path=path, detail="goal state mismatch"
                )
            if (
                goal.requirement_id
                != (
                    identity_by_goal[goal.goal_id].requirement_id
                    if goal.goal_id in identity_by_goal
                    else source.candidate_id
                )
                or goal.goal_id != goal_ids[source.candidate_id]
                or goal.ordinal != source.ordinal
                or goal.goal_type != source.goal_type
                or goal.objective != source.objective
                or goal.standalone_query != source.standalone_query
                or goal.confidence != source.confidence
                or goal.output_intent != source.output_intent
                or goal.document_answer_purpose != source.document_answer_purpose
                or goal.overview_points != source.overview_points
                or goal.analysis_answer != local.analysis_answer_for(source)
                or source.confidence < 0.6
                or goal.requirement_span_ref.start != span.start
                or goal.requirement_span_ref.end != span.end
                or goal.requirement_span_ref.text_sha256 != span.text_sha256
                or goal.depends_on_goal_ids != expected_dependencies
                or goal.entity_refs != tuple(item.entity_id for item in local.entity_refs)
                or goal.resolved_slot_refs != local.resolved_slot_refs
                or goal.blocked_by_requirement_ids != blocked_by
                or goal.constraint_refs
                != goal_constraint_refs(
                    local,
                    requirement_id=goal.requirement_id,
                )
                or tuple(
                    (item.subject_id, item.display_label, item.resolved_entity_ref)
                    for item in goal.subjects
                )
                != tuple(
                    (
                        item.subject_id,
                        next(
                            (
                                name.display_name
                                for name in final_authorization.verified_names
                                if name.goal_id == goal.goal_id
                                and name.subject_id == item.subject_id
                            ),
                            item.label,
                        )
                        if final_authorization is not None
                        else derived_subject_label(
                            grant, goal.goal_id, source, item, packet.effective_query
                        ),
                        None,
                    )
                    for item in source.subject_mentions
                )
                or (local.missing_requirements and pending_goal is None)
                or (local.conflicts and not local.missing_requirements)
            ):
                raise RoutePlanValidationError(
                    "GOAL_SOURCE_MISMATCH", path=path, detail="goal projection differs from source"
                )
            instance = by_grant[goal.goal_id]
            if (
                instance.goal_type != goal.goal_type
                or instance.outcome != "authorized"
                or not GOAL_CAPABILITY_REQUIREMENTS.get(goal.goal_type, frozenset()).issubset(
                    instance.authorized_capability_ids
                )
                or not set(goal.entity_refs).issubset(instance.authorized_entity_ids)
                or (
                    goal.goal_type == "knowledge.question_answer"
                    and not (
                        instance.knowledge_base_ids
                        or instance.document_ids
                        or instance.attachment_refs
                    )
                )
            ):
                raise RoutePlanValidationError(
                    "INSTANCE_GRANT_MISMATCH", path=path, detail="goal not authorized"
                )
            try:
                definition = self._registry.require(goal.goal_type)
            except KeyError as exc:
                raise RoutePlanValidationError(
                    "UNREGISTERED_GOAL_TYPE", path=f"{path}.goal_type", detail=goal.goal_type
                ) from exc
            from app.domain.query_routing.scope_grant import has_goal_file_record_binding

            file_record = has_goal_file_record_binding(goal.goal_type, instance)
            if file_record and not self._record_range_lookup_enabled:
                raise RoutePlanValidationError(
                    "STRUCTURED_FILE_BINDING_UNAVAILABLE", path=path, detail="file records disabled"
                )
            self._validate_goal_definition(
                goal, definition, path=path, structured_file_lookup=file_record
            )
            if (
                self._record_range_lookup_enabled
                and goal.goal_type == "business.order.lookup"
                and local.record_query_type == "order_by_brand"
                and (local.time_scope is None and "time_scope" not in local.missing_requirements)
            ):
                raise RoutePlanValidationError(
                    "BLOCKING_SLOT_UNRESOLVED", path=path, detail="record range time missing"
                )
            unresolved = _unresolved_blocking_slots(goal, definition)
            if unresolved and (
                pending_goal is None or not unresolved.issubset(pending_goal.missing_requirements)
            ):
                raise RoutePlanValidationError(
                    "BLOCKING_SLOT_UNRESOLVED", path=path, detail="blocking slot missing"
                )
        for index, (item, source) in enumerate(zip(plan.unmapped_requirements, source_unmapped)):
            span = source.requirement_span
            if (
                item.requirement_id != source.candidate_id
                or item.ordinal != source.ordinal
                or item.safe_reason_code != source.safe_reason_code
                or item.requirement_span_ref.start != span.start
                or item.requirement_span_ref.end != span.end
                or item.requirement_span_ref.text_sha256 != span.text_sha256
                or item.blocked_by_requirement_ids != source.depends_on_candidate_ids
            ):
                raise RoutePlanValidationError(
                    "REQUIREMENT_SET_MISMATCH",
                    path=f"unmapped_requirements[{index}]",
                    detail="unmapped requirement differs from source",
                )
        return plan
