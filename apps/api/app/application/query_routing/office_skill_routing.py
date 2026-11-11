"""Explicit Office selection enters the existing Routing and scope-grant boundary."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.office_skill_primary import (
    OfficePrimaryRequestV1,
    OfficeSkillError,
    compile_office_request,
)
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef, RuntimeRef
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.skill_runtime.office import (
    OFFICE_CAPABILITY_ID,
    OFFICE_GOAL_TYPE,
    OfficeSkillInvocationV1,
)

OFFICE_GOAL_DEFINITION = GoalDefinition(
    goal_type=OFFICE_GOAL_TYPE,
    domain="conversation",
    allowed_evidence_kinds=("conversation_context", "temporary_attachment"),
    required_evidence_kinds=("conversation_context",),
)

OfficeRoutingAuthorizer = Callable[[QueryEnvelope, OfficeSkillInvocationV1], None]


def register_office_capability(registry: AgentRunRegistry, *, enabled: bool) -> AgentRunRegistry:
    """Register tool availability before freezing runtime provenance, never permission.

    This inventory grants no user access. authorize_office additionally requires
    current managed-skill publication/assignment and owned-source checks.
    """
    if not enabled:
        return registry
    return registry.model_copy(
        update={
            "roles": {
                role: policy.model_copy(
                    update={"capabilities": {*policy.capabilities, OFFICE_CAPABILITY_ID}}
                )
                for role, policy in registry.roles.items()
            }
        }
    )


def register_office_goal(registry: GoalRegistry, *, enabled: bool) -> GoalRegistry:
    if not enabled:
        return registry
    existing = next((item for item in registry.goals if item.goal_type == OFFICE_GOAL_TYPE), None)
    if existing is not None:
        if existing != OFFICE_GOAL_DEFINITION:
            raise OfficeSkillError("OFFICE_GOAL_DEFINITION_MISMATCH")
        return registry
    return GoalRegistry(
        registry_version=f"{registry.registry_version}+office.v1",
        goals=(*registry.goals, OFFICE_GOAL_DEFINITION),
    )


def build_office_route(
    *,
    envelope: QueryEnvelope,
    packet: ContextPacket,
    invocation: OfficeSkillInvocationV1,
    scope_service: AuthorizedScopeService,
    resource_authorization: ResourceAuthorizationRuntimeService,
    goal_registry: GoalRegistry,
    require_authorized_inputs: OfficeRoutingAuthorizer,
    workspace_id: str,
    runtime_data_profile_id: str,
    policy_snapshot_version: str,
    enabled: bool = False,
    slot_schema_version: str = "office-slots.v1",
    run_id: str | None = None,
    now: datetime | None = None,
) -> OfficePrimaryRequestV1:
    """Reuse already-read ContextPacket and issue a genuine enforce-mode grant.

    The callback is a mandatory server dependency, never client input. It must
    re-resolve the publication, current managed grant and exact source contents.
    In particular verified_analysis text must come from a stored AnalysisOutput;
    its source_kind label alone does not prove verification or access.
    """
    if not enabled:
        raise OfficeSkillError("OFFICE_SKILL_DISABLED")
    if resource_authorization.mode != "enforce":
        raise OfficeSkillError("OFFICE_SCOPE_NOT_ENFORCED")
    try:
        definition = goal_registry.require(OFFICE_GOAL_TYPE)
    except KeyError as exc:
        raise OfficeSkillError("OFFICE_GOAL_UNREGISTERED") from exc
    if definition != OFFICE_GOAL_DEFINITION:
        raise OfficeSkillError("OFFICE_GOAL_DEFINITION_MISMATCH")
    if (
        packet.envelope.request_id != envelope.request_context.request_id
        or packet.envelope.session_id != envelope.conversation_context.conversation_session_id
        or packet.envelope.raw_query != envelope.query_input.raw_query
        or packet.envelope.release_id != envelope.runtime_snapshot.release_id
    ):
        raise OfficeSkillError("OFFICE_CONTEXT_BINDING_MISMATCH")
    issued_at = now or datetime.now(UTC)
    grant = scope_service.authorize_office(
        envelope=envelope,
        invocation=invocation,
        require_authorized_inputs=require_authorized_inputs,
        grant_id=f"office-scope-{uuid4()}",
        issued_at=issued_at,
        enabled=enabled,
    )
    grant = resource_authorization.decorate(
        envelope=envelope, grant=grant, issued_at=issued_at
    ).grant
    if grant.authorization_mode != "enforce" or grant.scope_outcome != "full":
        raise OfficeSkillError("OFFICE_SCOPE_NOT_ENFORCED")
    # Avoid publication/source revocation racing the shared runtime decoration.
    require_authorized_inputs(envelope, invocation)
    query_hash = canonical_sha256(envelope)
    route_ref = RouteRequestRef(
        request_id=envelope.request_context.request_id,
        trace_id=envelope.request_context.trace_id,
        query_envelope_hash=query_hash,
        context_packet_id=packet.context_packet_id,
        context_packet_revision=max(1, envelope.conversation_context.message_store_revision),
    )
    requirements = [
        EvidenceRequirement(
            requirement_id="office-sources",
            evidence_kind="conversation_context",
            subject_refs=tuple(source.source_id for source in invocation.sources),
        )
    ]
    route = RoutePlan(
        route_plan_id=f"office-route-{uuid4()}",
        revision=1,
        disposition="proceed",
        request_ref=route_ref,
        query_resolution=QueryResolution(
            effective_query=packet.effective_query,
            dialogue_act="request",
            conversation_action=packet.query_plan.conversation_action,
            relation_type=packet.query_plan.relation_type,
        ),
        goals=(
            GoalSpec(
                goal_id="office-document",
                ordinal=1,
                domain=definition.domain,
                goal_type=OFFICE_GOAL_TYPE,
                objective="生成所选办公文档",
                standalone_query=packet.effective_query,
                confidence=1,
                evidence_requirements=tuple(requirements),
                reason_codes=("OFFICE_EXPLICIT_SELECTION",),
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="explicit_user_selection",
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=envelope.delivery_preference,
        policy_summary=PolicySummary(
            semantic_confidence=1,
            deterministic_rule_hits=("OFFICE_EXPLICIT_SELECTION",),
            authorization_reason_codes=("OFFICE_CURRENT_PUBLICATION_AND_OWNED_SOURCES",),
            goal_registry_version=goal_registry.registry_version,
            slot_schema_version=slot_schema_version,
            policy_snapshot_version=policy_snapshot_version,
        ),
    )
    route = RoutePlanValidator(goal_registry).validate(route, grant=grant)
    runtime = envelope.runtime_snapshot
    request = OfficePrimaryRequestV1(
        invocation=invocation,
        request_ref=RequestRef(
            **route_ref.model_dump(),
            agent_run_id=run_id or packet.envelope.agent_run_id,
            actor_id=envelope.actor_context.actor_id,
            workspace="conversation",
        ),
        runtime_ref=RuntimeRef(
            release_id=runtime.release_id,
            runtime_data_profile_id=runtime_data_profile_id,
            runtime_data_profile_version=runtime.data_profile_version,
            capability_registry_version=runtime.capability_registry_version,
            source_binding_version=runtime.source_binding_version,
            policy_snapshot_version=policy_snapshot_version,
        ),
        query_envelope_ref=ArtifactRef(
            artifact_id=route_ref.request_id,
            revision=1,
            artifact_hash=query_hash,
        ),
        route_plan=route,
        grant=grant,
        session_id=envelope.conversation_context.conversation_session_id,
        workspace_id=workspace_id,
    )
    compile_office_request(request, now=issued_at)
    return request
