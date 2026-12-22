"""Resolve approved Goals to existing execution targets with the original scope checks."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Literal


from app.domain.agent_run.policy import GOAL_CAPABILITY_REQUIREMENTS
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalsV1
from app.domain.db.slots import extract_slots
from app.domain.query_routing.lf_metric_intent import analytical_metric_status
from app.application.access.authorized_scope_service import (
    GoalDocumentAuthorizationDecisionV1,
    GoalDocumentAuthorizationDecisionV2,
    GoalDocumentSubjectFinalAuthorizationV1,
)
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.route_clarification_service import (
    MultiGoalClarificationTransition,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import PendingRouteStateV2, PendingRouteStateV5
from app.domain.query_routing.query_envelope import QueryEnvelope, RequestedResources
from app.domain.query_routing.route_plan import RoutePlan, RoutePlanV3, RoutePlanV6
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    AuthorizedScopeGrantV3,
    has_structured_file_lookup_binding,
)


from app.domain.agent_run.goal_execution_resolution import (
    ExecutionResolutionError,
    ExecutionTarget,
    GoalExecutionResolution,
    GoalExecutionResolutionV2,
    GoalCapabilityBindingV1,
    LEGACY_ROUTE_BY_TARGET,
    target_for_goal_types,
)


class GoalExecutionResolver:
    def __init__(
        self,
        validator: RoutePlanValidator,
        *,
        clock: Callable[[], datetime],
        structured_file_lookup_enabled: bool = False,
        legacy_hybrid_enabled: bool = True,
        knowledge_record_enabled: bool = False,
        document_full_text_goal_enabled: bool = False,
        document_synthesis_enabled: bool = False,
        multi_goal_order_lookup_enabled: bool = False,
        record_range_lookup_enabled: bool = False,
        governed_order_range_lookup_enabled: bool = False,
    ) -> None:
        self._validator = validator
        self._clock = clock
        self._structured_file_lookup_enabled = structured_file_lookup_enabled
        self._legacy_hybrid_enabled = legacy_hybrid_enabled
        self._knowledge_record_enabled = knowledge_record_enabled
        self._document_full_text_goal_enabled = document_full_text_goal_enabled
        self._document_synthesis_enabled = document_synthesis_enabled
        self._multi_goal_order_lookup_enabled = multi_goal_order_lookup_enabled
        self._record_range_lookup_enabled = record_range_lookup_enabled
        self._governed_order_range_lookup_enabled = governed_order_range_lookup_enabled

    def resolve_v3_bindings(
        self,
        *,
        plan: RoutePlanV3,
        grant: AuthorizedScopeGrantV3,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        validator: MultiGoalRoutePlanValidator,
        available_capability_ids: frozenset[str],
        dependency_capability_ids: frozenset[str] | None = None,
        document_decision: GoalDocumentAuthorizationDecisionV1
        | GoalDocumentAuthorizationDecisionV2
        | None = None,
        pending_state: PendingRouteStateV2 | None = None,
        previous_pending_state: PendingRouteStateV2 | PendingRouteStateV5 | None = None,
        transition: MultiGoalClarificationTransition | None = None,
        original_context: OriginalGoalRoutingContextV1 | None = None,
        final_authorization: GoalDocumentSubjectFinalAuthorizationV1 | None = None,
    ) -> GoalExecutionResolutionV2:
        """Bind each verified v3 instance without authorizing or compiling a tool call."""

        if plan.schema_version not in {
            "route-plan.v3",
            "route-plan.v4",
            "route-plan.v5",
            "route-plan.v6",
        }:
            raise ExecutionResolutionError("ROUTE_PLAN_VERSION_UNSUPPORTED")
        if (plan.disposition == "clarify") != (pending_state is not None):
            raise ExecutionResolutionError("PENDING_STATE_REQUIRED")
        try:
            verified = (
                validator.validate_v5(
                    plan,
                    grant=grant,
                    envelope=envelope,
                    original=original_context,
                    previous_pending_state=previous_pending_state,
                    final_authorization=final_authorization,
                )
                if type(plan) is RoutePlanV5
                else validator.validate_v4(
                    plan,
                    grant=grant,
                    envelope=envelope,
                    original=original_context,
                    previous_pending_state=previous_pending_state,
                    document_decision=document_decision,
                )
                if type(plan) is RoutePlanV4
                else (
                    validator.validate_v6 if type(plan) is RoutePlanV6 else validator.validate_v3
                )(
                    plan,
                    grant=grant,
                    envelope=envelope,
                    packet=packet,
                    resolved=resolved,
                    goal_ids=goal_ids,
                    document_decision=document_decision,
                    pending_state=pending_state,
                    previous_pending_state=previous_pending_state,
                    transition=transition,
                )
            )
        except (TypeError, ValueError) as exc:
            raise ExecutionResolutionError("ROUTE_PLAN_INVALID") from exc
        if verified.disposition not in {"proceed", "clarify"} or grant.scope_outcome != "full":
            raise ExecutionResolutionError("ROUTE_PLAN_NOT_EXECUTABLE")
        now = self._clock()
        if now < grant.issued_at or now >= grant.expires_at:
            raise ExecutionResolutionError("SCOPE_GRANT_EXPIRED")
        if pending_state is not None and (
            pending_state.status != "open" or now >= pending_state.expires_at
        ):
            raise ExecutionResolutionError("PENDING_STATE_EXPIRED")
        grants_by_goal = {item.goal_id: item for item in grant.goal_grants}
        if set(grants_by_goal) != {goal.goal_id for goal in verified.goals}:
            raise ExecutionResolutionError("SCOPE_GRANT_GOAL_MISMATCH")
        bindings = []
        pending_by_goal = (
            {item.goal_id: item for item in pending_state.goal_states}
            if pending_state is not None
            else {}
        )
        for goal in verified.goals:
            instance = grants_by_goal[goal.goal_id]
            if instance.outcome != "authorized" or instance.goal_type != goal.goal_type:
                raise ExecutionResolutionError("SCOPE_GRANT_GOAL_MISMATCH")
            if (
                goal.output_intent == "document_catalog"
                and goal.goal_type != "knowledge.question_answer"
            ):
                raise ExecutionResolutionError("GOAL_CATALOG_TYPE_UNSUPPORTED")
            full_text = (
                goal.goal_type == "knowledge.question_answer"
                and (
                    goal.output_intent == "summary"
                    or self._document_synthesis_enabled
                    and goal.output_intent == "comparison"
                    and len(instance.document_ids) >= 2
                )
                and self._document_full_text_goal_enabled
                and bool(instance.document_ids)
                and "knowledge_document_full_text" in instance.authorized_capability_ids
            )
            unsupported_knowledge_intent = goal.goal_type == "knowledge.question_answer" and (
                goal.output_intent in {"export", "report"}
                or goal.output_intent in {"summary", "comparison"}
                and not full_text
            )
            from app.domain.query_routing.scope_grant import has_goal_file_record_binding

            file_record = has_goal_file_record_binding(goal.goal_type, instance)
            database_range = (
                self._governed_order_range_lookup_enabled
                and self._record_range_lookup_enabled
                and goal.goal_type == "business.order.lookup"
                and not file_record
                and extract_slots(goal.standalone_query).is_record_range
            )
            from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES

            required = (
                frozenset({DETAIL_GOAL_RULES[goal.goal_type]})
                if goal.goal_type in DETAIL_GOAL_RULES
                else frozenset({"business_order_range_lookup"})
                if database_range
                else frozenset({"knowledge_search"})
                if file_record and self._record_range_lookup_enabled
                else frozenset({"knowledge_catalog"})
                if goal.output_intent == "document_catalog"
                else frozenset({"knowledge_document_full_text"})
                if full_text
                else GOAL_CAPABILITY_REQUIREMENTS.get(goal.goal_type)
            )
            if required is None or not required.issubset(instance.authorized_capability_ids):
                raise ExecutionResolutionError("SCOPE_GRANT_CAPABILITY_MISMATCH")
            pending_goal = pending_by_goal.get(goal.goal_id)
            if pending_goal is not None and pending_goal.status != "ready":
                disposition = pending_goal.status
                capability_ids: tuple[str, ...] = ()
            elif (
                unsupported_knowledge_intent
                or goal.goal_type in {"business.descriptive_analysis", "business.comparison"}
                and goal.analysis_binding is None
                and analytical_metric_status(goal.standalone_query) == "unapproved"
                or dependency_capability_ids is not None
                and bool(goal.depends_on_goal_ids)
                and not required.issubset(dependency_capability_ids)
                or goal.output_intent == "export"
                or self._record_range_lookup_enabled
                and goal.goal_type == "business.order.lookup"
                and not file_record
                and extract_slots(goal.standalone_query).is_record_range
                and not database_range
                or goal.goal_type == "business.order.lookup"
                and (
                    not (
                        self._record_range_lookup_enabled
                        if file_record
                        else self._multi_goal_order_lookup_enabled
                    )
                    or goal.output_intent not in {"answer", "list"}
                )
            ):
                disposition = "unavailable"
                capability_ids = ()
            elif goal.goal_type == "delivery.report_request":
                disposition = "delivery_only"
                capability_ids: tuple[str, ...] = ()
            elif not required:
                disposition = "analysis_only"
                capability_ids = ()
            elif required.issubset(available_capability_ids):
                disposition = "candidate"
                capability_ids = tuple(sorted(required))
            else:
                disposition = "unavailable"
                capability_ids = ()
            bindings.append(
                GoalCapabilityBindingV1(
                    goal_id=goal.goal_id,
                    requirement_id=goal.requirement_id,
                    ordinal=goal.ordinal,
                    goal_type=goal.goal_type,
                    goal_grant_hash=canonical_sha256(instance),
                    capability_ids=capability_ids,
                    disposition=disposition,
                )
            )
        return GoalExecutionResolutionV2.build(
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            actor_id=envelope.actor_context.actor_id,
            route_plan_id=verified.route_plan_id,
            route_plan_revision=verified.revision,
            route_plan_hash=canonical_sha256(verified),
            route_disposition=verified.disposition,
            pending_state_id=(pending_state.pending_state_id if pending_state else None),
            pending_state_hash=(pending_state.state_hash if pending_state else None),
            grant_id=grant.grant_id,
            grant_hash=grant.grant_hash,
            release_id=grant.release_id,
            capability_registry_version=grant.capability_registry_version,
            bindings=tuple(bindings),
            unmapped_requirements=verified.unmapped_requirements,
        )

    def resolve(
        self,
        *,
        plan: RoutePlan,
        grant: AuthorizedScopeGrant | None,
        envelope: QueryEnvelope,
    ) -> GoalExecutionResolution:
        try:
            validated = self._validator.validate(plan, grant=grant)
        except (TypeError, ValueError) as exc:
            raise ExecutionResolutionError("ROUTE_PLAN_INVALID") from exc
        if validated.disposition != "proceed":
            raise ExecutionResolutionError("ROUTE_PLAN_NOT_EXECUTABLE")
        request = envelope.request_context
        if (
            validated.request_ref.request_id != request.request_id
            or validated.request_ref.trace_id != request.trace_id
        ):
            raise ExecutionResolutionError("ROUTE_PLAN_REQUEST_MISMATCH")
        if validated.request_ref.query_envelope_hash != canonical_sha256(envelope):
            raise ExecutionResolutionError("QUERY_ENVELOPE_HASH_MISMATCH")
        if grant is None:
            raise ExecutionResolutionError("SCOPE_GRANT_MISSING")
        ref = validated.scope.authorized_scope_grant_ref
        if ref is None:
            raise ExecutionResolutionError("SCOPE_GRANT_REF_MISSING")
        if (
            ref.grant_id != grant.grant_id
            or ref.grant_hash != grant.grant_hash
            or ref.grant_version != grant.grant_version
            or ref.expires_at != grant.expires_at
        ):
            raise ExecutionResolutionError("SCOPE_GRANT_MISMATCH")
        now = self._clock()
        if now < grant.issued_at:
            raise ExecutionResolutionError("SCOPE_GRANT_NOT_YET_VALID")
        if now >= grant.expires_at:
            raise ExecutionResolutionError("SCOPE_GRANT_EXPIRED")
        if grant.request_id != request.request_id or grant.trace_id != request.trace_id:
            raise ExecutionResolutionError("SCOPE_GRANT_REQUEST_MISMATCH")
        if grant.actor_id != envelope.actor_context.actor_id:
            raise ExecutionResolutionError("SCOPE_GRANT_ACTOR_MISMATCH")
        if grant.role != envelope.actor_context.role:
            raise ExecutionResolutionError("SCOPE_GRANT_ROLE_MISMATCH")
        runtime = envelope.runtime_snapshot
        version_checks = (
            (
                grant.capability_registry_version == runtime.capability_registry_version,
                "CAPABILITY_REGISTRY_VERSION_MISMATCH",
            ),
            (
                grant.data_profile_version == runtime.data_profile_version,
                "DATA_PROFILE_VERSION_MISMATCH",
            ),
            (
                grant.source_binding_version == runtime.source_binding_version,
                "SOURCE_BINDING_VERSION_MISMATCH",
            ),
        )
        for matches, code in version_checks:
            if not matches:
                raise ExecutionResolutionError(code)
        requested = {goal.goal_type for goal in validated.goals}
        if requested != set(grant.authorized_goal_types):
            raise ExecutionResolutionError("SCOPE_GRANT_GOAL_MISMATCH")
        required_capabilities = set().union(
            *(GOAL_CAPABILITY_REQUIREMENTS.get(goal_type, frozenset()) for goal_type in requested)
        )
        if not required_capabilities.issubset(grant.authorized_capability_ids):
            raise ExecutionResolutionError("SCOPE_GRANT_CAPABILITY_MISMATCH")
        if any(
            not set(goal.entity_refs).issubset(grant.authorized_entity_ids)
            for goal in validated.goals
        ):
            raise ExecutionResolutionError("SCOPE_GRANT_ENTITY_MISMATCH")
        plan_resources = validated.scope.scope_intent.requested_resource_refs
        direct_answer_requested = requested == {"conversation.social_reply"}
        if direct_answer_requested:
            if plan_resources != RequestedResources():
                raise ExecutionResolutionError("DIRECT_ANSWER_RESOURCE_SCOPE_NOT_EMPTY")
        elif plan_resources != envelope.requested_resources:
            raise ExecutionResolutionError("ROUTE_PLAN_RESOURCE_INTENT_MISMATCH")
        knowledge_goal_requested = "knowledge.question_answer" in requested
        structured_file_lookup_requested = (
            self._structured_file_lookup_enabled and has_structured_file_lookup_binding(grant)
        )
        if knowledge_goal_requested:
            resource_checks = (
                (plan_resources.knowledge_base_ids, grant.knowledge_base_ids),
                (plan_resources.document_ids, grant.document_ids),
                (plan_resources.attachment_refs, grant.attachment_refs),
            )
            if any(not set(wanted).issubset(allowed) for wanted, allowed in resource_checks):
                raise ExecutionResolutionError("SCOPE_GRANT_RESOURCE_MISMATCH")
        elif structured_file_lookup_requested:
            if "knowledge_search" not in grant.authorized_capability_ids:
                raise ExecutionResolutionError("SCOPE_GRANT_CAPABILITY_MISMATCH")
            resource_checks = (
                (plan_resources.knowledge_base_ids, grant.knowledge_base_ids),
                (plan_resources.document_ids, grant.document_ids),
                (plan_resources.attachment_refs, grant.attachment_refs),
            )
            if any(not set(wanted).issubset(allowed) for wanted, allowed in resource_checks):
                raise ExecutionResolutionError("SCOPE_GRANT_RESOURCE_MISMATCH")

        target = target_for_goal_types(
            requested,
            structured_file_lookup=structured_file_lookup_requested,
            legacy_hybrid_enabled=self._legacy_hybrid_enabled,
            knowledge_record_enabled=self._knowledge_record_enabled,
        )
        route = LEGACY_ROUTE_BY_TARGET[target]
        if grant.workspace != _workspace_for_target(
            target,
            structured_file_lookup=structured_file_lookup_requested,
        ):
            raise ExecutionResolutionError("SCOPE_GRANT_WORKSPACE_MISMATCH")
        if (
            validated.scope.scope_outcome != grant.scope_outcome
            or validated.scope.limitation_codes != grant.limitation_codes
        ):
            raise ExecutionResolutionError("SCOPE_GRANT_PROJECTION_MISMATCH")
        period_start, period_end = _plan_time_range(validated)
        ignored_knowledge_resource_intent = (
            not knowledge_goal_requested
            and not structured_file_lookup_requested
            and bool(
                plan_resources.knowledge_base_ids
                or plan_resources.document_ids
                or plan_resources.attachment_refs
            )
        )
        direct_answer_reason = ("DIRECT_ANSWER_NO_TOOLS",) if direct_answer_requested else ()
        return GoalExecutionResolution(
            target=target,
            goal_ids=tuple(goal.goal_id for goal in validated.goals),
            route_plan_id=validated.route_plan_id,
            route_plan_revision=validated.revision,
            route_plan_hash=canonical_sha256(validated),
            grant_id=grant.grant_id,
            grant_hash=grant.grant_hash,
            request_id=request.request_id,
            trace_id=request.trace_id,
            actor_id=grant.actor_id,
            role=grant.role,
            workspace=grant.workspace,
            release_id=runtime.release_id,
            capability_registry_version=grant.capability_registry_version,
            data_profile_version=grant.data_profile_version,
            source_binding_version=grant.source_binding_version,
            authorized_capability_ids=grant.authorized_capability_ids,
            authorized_source_ids=grant.authorized_source_ids,
            authorized_entity_ids=grant.authorized_entity_ids,
            knowledge_base_ids=grant.knowledge_base_ids,
            document_ids=grant.document_ids,
            attachment_refs=grant.attachment_refs,
            row_policy_refs=grant.row_policy_refs,
            field_policy_refs=grant.field_policy_refs,
            period_start=period_start,
            period_end=period_end,
            reason_codes=(
                "ROUTE_PLAN_EXECUTION_ADAPTED",
                f"LEGACY_ROUTE_{route.upper()}",
                *direct_answer_reason,
                *(
                    ("KNOWLEDGE_RESOURCE_INTENT_NOT_APPLICABLE",)
                    if ignored_knowledge_resource_intent
                    else ()
                ),
                *(
                    ("STRUCTURED_FILE_LOOKUP_SOURCE_SELECTED",)
                    if structured_file_lookup_requested
                    else ()
                ),
            ),
        )


def _workspace_for_target(
    target: ExecutionTarget,
    *,
    structured_file_lookup: bool = False,
) -> Literal["knowledge", "business", "hybrid", "conversation"]:
    if target == "document":
        return "business" if structured_file_lookup else "knowledge"
    if target == "web_search":
        return "knowledge"
    if target in {"record_lookup", "business_analysis"}:
        return "business"
    if target in {"legacy_hybrid", "knowledge_record"}:
        return "hybrid"
    return "conversation"


def _plan_time_range(plan: RoutePlan) -> tuple[date | None, date | None]:
    scopes = {
        requirement.time_scope
        for goal in plan.goals
        for requirement in goal.evidence_requirements
        if requirement.time_scope is not None
    }
    if plan.scope.scope_intent.time_scope is not None:
        scopes.add(plan.scope.scope_intent.time_scope)
    if not scopes:
        return None, None
    if len(scopes) != 1:
        raise ExecutionResolutionError("TIME_SCOPE_CONFLICT")
    scope = next(iter(scopes))
    try:
        start_text, end_text = scope.split("/", maxsplit=1)
        start = date.fromisoformat(start_text)
        end = date.fromisoformat(end_text)
    except (AttributeError, TypeError, ValueError) as exc:
        raise ExecutionResolutionError("TIME_SCOPE_INVALID") from exc
    if end < start:
        raise ExecutionResolutionError("TIME_SCOPE_INVALID")
    return start, end
