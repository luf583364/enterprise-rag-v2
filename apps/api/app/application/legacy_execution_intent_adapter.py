"""Temporary QR-11 adapter from governed Goals to existing execution paths.

The mapping is explicit and allowlisted.  It is the only place where legacy
``doc/db/hybrid/chat/business`` labels are derived from a RoutePlan; those
labels never flow back into the semantic contract.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.policy import GOAL_CAPABILITY_REQUIREMENTS
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope, RequestedResources
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class LegacyExecutionIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    route: Literal["doc", "db", "hybrid", "chat", "business"]
    route_plan_id: str
    route_plan_revision: int
    route_plan_hash: str
    grant_id: str
    grant_hash: str
    request_id: str
    trace_id: str
    actor_id: str
    role: str
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    release_id: str
    capability_registry_version: str
    data_profile_version: str
    source_binding_version: str
    authorized_capability_ids: tuple[str, ...]
    authorized_source_ids: tuple[str, ...]
    authorized_entity_ids: tuple[str, ...]
    knowledge_base_ids: tuple[str, ...]
    document_ids: tuple[str, ...]
    attachment_refs: tuple[str, ...]
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    period_start: date | None = None
    period_end: date | None = None
    reason_codes: tuple[str, ...]


class LegacyExecutionIntentDenied(PermissionError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class LegacyExecutionIntentAdapter:
    def __init__(
        self,
        validator: RoutePlanValidator,
        *,
        clock: Callable[[], datetime],
        structured_file_lookup_enabled: bool = False,
    ) -> None:
        self._validator = validator
        self._clock = clock
        self._structured_file_lookup_enabled = structured_file_lookup_enabled

    def adapt(
        self,
        *,
        plan: RoutePlan,
        grant: AuthorizedScopeGrant | None,
        envelope: QueryEnvelope,
    ) -> LegacyExecutionIntent:
        try:
            validated = self._validator.validate(plan)
        except (TypeError, ValueError) as exc:
            raise LegacyExecutionIntentDenied("ROUTE_PLAN_INVALID") from exc
        if validated.disposition != "proceed":
            raise LegacyExecutionIntentDenied("ROUTE_PLAN_NOT_EXECUTABLE")
        request = envelope.request_context
        if (
            validated.request_ref.request_id != request.request_id
            or validated.request_ref.trace_id != request.trace_id
        ):
            raise LegacyExecutionIntentDenied("ROUTE_PLAN_REQUEST_MISMATCH")
        if validated.request_ref.query_envelope_hash != canonical_sha256(envelope):
            raise LegacyExecutionIntentDenied("QUERY_ENVELOPE_HASH_MISMATCH")
        if grant is None:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_MISSING")
        ref = validated.scope.authorized_scope_grant_ref
        if ref is None:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_REF_MISSING")
        if (
            ref.grant_id != grant.grant_id
            or ref.grant_hash != grant.grant_hash
            or ref.grant_version != grant.grant_version
            or ref.expires_at != grant.expires_at
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_MISMATCH")
        now = self._clock()
        if now < grant.issued_at:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_NOT_YET_VALID")
        if now >= grant.expires_at:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_EXPIRED")
        if grant.request_id != request.request_id or grant.trace_id != request.trace_id:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_REQUEST_MISMATCH")
        if grant.actor_id != envelope.actor_context.actor_id:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_ACTOR_MISMATCH")
        if grant.role != envelope.actor_context.role:
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_ROLE_MISMATCH")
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
                raise LegacyExecutionIntentDenied(code)
        requested = {goal.goal_type for goal in validated.goals}
        if requested != set(grant.authorized_goal_types):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_GOAL_MISMATCH")
        required_capabilities = set().union(
            *(GOAL_CAPABILITY_REQUIREMENTS.get(goal_type, frozenset()) for goal_type in requested)
        )
        if not required_capabilities.issubset(grant.authorized_capability_ids):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_CAPABILITY_MISMATCH")
        if any(
            not set(goal.entity_refs).issubset(grant.authorized_entity_ids)
            for goal in validated.goals
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_ENTITY_MISMATCH")
        plan_resources = validated.scope.scope_intent.requested_resource_refs
        direct_answer_requested = requested == {"conversation.social_reply"}
        if direct_answer_requested:
            if plan_resources != RequestedResources():
                raise LegacyExecutionIntentDenied("DIRECT_ANSWER_RESOURCE_SCOPE_NOT_EMPTY")
        elif plan_resources != envelope.requested_resources:
            raise LegacyExecutionIntentDenied("ROUTE_PLAN_RESOURCE_INTENT_MISMATCH")
        knowledge_goal_requested = "knowledge.question_answer" in requested
        structured_file_lookup_requested = _structured_file_lookup_requested(
            requested,
            plan_resources,
            enabled=self._structured_file_lookup_enabled,
        )
        if knowledge_goal_requested:
            resource_checks = (
                (plan_resources.knowledge_base_ids, grant.knowledge_base_ids),
                (plan_resources.document_ids, grant.document_ids),
                (plan_resources.attachment_refs, grant.attachment_refs),
            )
            if any(not set(wanted).issubset(allowed) for wanted, allowed in resource_checks):
                raise LegacyExecutionIntentDenied("SCOPE_GRANT_RESOURCE_MISMATCH")
        elif structured_file_lookup_requested:
            if "knowledge_search" not in grant.authorized_capability_ids:
                raise LegacyExecutionIntentDenied("SCOPE_GRANT_CAPABILITY_MISMATCH")
            resource_checks = (
                (plan_resources.knowledge_base_ids, grant.knowledge_base_ids),
                (plan_resources.document_ids, grant.document_ids),
                (plan_resources.attachment_refs, grant.attachment_refs),
            )
            if any(not set(wanted).issubset(allowed) for wanted, allowed in resource_checks):
                raise LegacyExecutionIntentDenied("SCOPE_GRANT_RESOURCE_MISMATCH")

        route = legacy_route_for_goal_types(
            requested,
            structured_file_lookup=structured_file_lookup_requested,
        )
        if grant.workspace != _workspace_for_legacy_route(
            route,
            structured_file_lookup=structured_file_lookup_requested,
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_WORKSPACE_MISMATCH")
        if (
            validated.scope.scope_outcome != grant.scope_outcome
            or validated.scope.limitation_codes != grant.limitation_codes
        ):
            raise LegacyExecutionIntentDenied("SCOPE_GRANT_PROJECTION_MISMATCH")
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
        return LegacyExecutionIntent(
            route=route,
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


def legacy_route_for_goal_types(
    goal_types: set[str],
    *,
    structured_file_lookup: bool = False,
) -> str:
    """Canonical allowlist from governed Goal sets to the legacy seam.

    QR-10 comparison and QR-11 execution adaptation must use this single
    function so Shadow cannot report a mapping that the execution seam would
    later reject.
    """

    known = {
        "knowledge.question_answer",
        "business.order.lookup",
        "business.descriptive_analysis",
        "business.comparison",
        "conversation.social_reply",
        "conversation.history_recall",
        "delivery.report_request",
    }
    if not goal_types or not goal_types.issubset(known):
        raise LegacyExecutionIntentDenied("GOAL_MAPPING_NOT_AVAILABLE")

    conversation = {
        "conversation.social_reply",
        "conversation.history_recall",
    }
    business_analysis = {
        "business.descriptive_analysis",
        "business.comparison",
        "delivery.report_request",
    }
    if goal_types.issubset(conversation):
        return "chat"
    if goal_types == {"knowledge.question_answer"}:
        return "doc"
    if goal_types == {"business.order.lookup"} and structured_file_lookup:
        return "doc"
    if goal_types == {"business.order.lookup"}:
        return "db"
    if goal_types == {"knowledge.question_answer", "business.order.lookup"}:
        return "hybrid"
    if goal_types.issubset(business_analysis):
        return "business"
    # The existing execution chain cannot losslessly satisfy other composite
    # Goal sets.  Refuse instead of silently dropping a Goal.
    raise LegacyExecutionIntentDenied("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE")


def _workspace_for_legacy_route(
    route: Literal["doc", "db", "hybrid", "chat", "business"],
    *,
    structured_file_lookup: bool = False,
) -> Literal["knowledge", "business", "hybrid", "conversation"]:
    if route == "doc":
        return "business" if structured_file_lookup else "knowledge"
    if route in {"db", "business"}:
        return "business"
    if route == "hybrid":
        return "hybrid"
    return "conversation"


def _structured_file_lookup_requested(
    goal_types: set[str],
    resources: RequestedResources,
    *,
    enabled: bool,
) -> bool:
    """Select the file-backed execution capability from explicit scope only."""

    return (
        enabled
        and goal_types == {"business.order.lookup"}
        and bool(
            resources.knowledge_base_ids or resources.document_ids or resources.attachment_refs
        )
    )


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
        raise LegacyExecutionIntentDenied("TIME_SCOPE_CONFLICT")
    scope = next(iter(scopes))
    try:
        start_text, end_text = scope.split("/", maxsplit=1)
        start = date.fromisoformat(start_text)
        end = date.fromisoformat(end_text)
    except (AttributeError, TypeError, ValueError) as exc:
        raise LegacyExecutionIntentDenied("TIME_SCOPE_INVALID") from exc
    if end < start:
        raise LegacyExecutionIntentDenied("TIME_SCOPE_INVALID")
    return start, end
