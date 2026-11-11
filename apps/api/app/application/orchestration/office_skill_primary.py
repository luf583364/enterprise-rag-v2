"""Compile an explicitly selected, authorized Office skill into the existing chain."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import Field

from app.application.execution.execution_control_context import bind_execution_plan
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef, RuntimeRef
from app.domain.agent_run.state_v2 import AgentRunStateV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.skill_runtime.office import (
    OFFICE_CAPABILITY_ID,
    OFFICE_GOAL_TYPE,
    OFFICE_MAX_ELAPSED_MS,
    OfficeDeliveryV1,
    OfficeExecutionBindingV1,
    OfficeSkillInvocationV1,
)
from app.domain.skill_runtime.workbook_preparation import (
    OfficeWorkbookPreparationV1,
    OfficeWorkbookProposalV1,
)

if TYPE_CHECKING:
    from app.application.orchestration.office_skill_runtime import OfficeExecutor


class OfficeSkillError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class OfficePrimaryRequestV1(ContractModel):
    """Internal request assembled only from trusted ingress and materialized sources."""

    invocation: OfficeSkillInvocationV1 | OfficeWorkbookPreparationV1
    request_ref: RequestRef
    runtime_ref: RuntimeRef
    query_envelope_ref: ArtifactRef
    route_plan: RoutePlan
    grant: AuthorizedScopeGrant
    session_id: ContractId
    workspace_id: ContractId
    max_elapsed_ms: int = Field(default=OFFICE_MAX_ELAPSED_MS, ge=100, le=OFFICE_MAX_ELAPSED_MS)


class OfficeRunPacketV1(OfficePrimaryRequestV1):
    plan: ExecutionPlan
    binding: OfficeExecutionBindingV1


class OfficePrimaryResultV1(ContractModel):
    state: AgentRunStateV2
    delivery: OfficeDeliveryV1 | OfficeWorkbookProposalV1 | None = None


OfficeAccessRevalidator = Callable[
    [OfficeSkillInvocationV1, OfficeExecutionBindingV1, AuthorizedScopeGrant], None
]


class OfficeSkillPrimary:
    """No local orchestration: prepare a sealed plan, then enter the macro runtime."""

    def __init__(
        self,
        executor: OfficeExecutor,
        *,
        require_access: OfficeAccessRevalidator,
        enabled: Callable[[], bool],
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._executor, self._require_access = executor, require_access
        self._enabled = enabled
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run(
        self,
        request: OfficePrimaryRequestV1,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> OfficePrimaryResultV1:
        from app.application.orchestration.office_skill_runtime import OfficeSkillRuntime

        if not self._enabled():
            raise OfficeSkillError("OFFICE_SKILL_DISABLED")
        request = OfficePrimaryRequestV1.model_validate(request.model_dump())
        packet = compile_office_request(request, now=self._clock())
        self._require_access(packet.invocation, packet.binding, packet.grant)
        runtime = OfficeSkillRuntime(
            self._executor,
            require_access=self._require_access,
            enabled=self._enabled,
            clock=self._clock,
        )
        try:
            return await runtime.run(packet, cancellation=cancellation or ExecutionCancellation())
        finally:
            require_stopped = getattr(self._executor, "require_stopped", None)
            if require_stopped is not None:
                require_stopped()


def compile_office_request(request: OfficePrimaryRequestV1, *, now: datetime) -> OfficeRunPacketV1:
    """Retain exact Routing, identity, publication, source and grant authority."""

    ref, route, grant, invocation = (
        request.request_ref,
        request.route_plan,
        request.grant,
        request.invocation,
    )
    if grant.authorization_mode != "enforce" or grant.scope_outcome != "full":
        raise OfficeSkillError("OFFICE_SCOPE_NOT_ENFORCED")
    if not grant.issued_at <= now < grant.expires_at:
        raise OfficeSkillError("SCOPE_GRANT_EXPIRED")
    if grant.authorization_revalidate_at is not None and now >= grant.authorization_revalidate_at:
        raise OfficeSkillError("OFFICE_AUTHORIZATION_REVALIDATION_REQUIRED")
    if (
        route.disposition != "proceed"
        or tuple(goal.goal_type for goal in route.goals) != (OFFICE_GOAL_TYPE,)
        or grant.authorized_goal_types != (OFFICE_GOAL_TYPE,)
        or grant.requested_goal_types != (OFFICE_GOAL_TYPE,)
        or route.scope.scope_intent.derivation != "explicit_user_selection"
        or route.scope.authorized_scope_grant_ref != grant.to_ref()
        or OFFICE_CAPABILITY_ID not in grant.authorized_capability_ids
    ):
        raise OfficeSkillError("OFFICE_EXPLICIT_ROUTE_REQUIRED")
    if (
        route.request_ref.request_id != ref.request_id
        or route.request_ref.trace_id != ref.trace_id
        or route.request_ref.query_envelope_hash != ref.query_envelope_hash
        or route.request_ref.context_packet_id != ref.context_packet_id
        or route.request_ref.context_packet_revision != ref.context_packet_revision
        or request.query_envelope_ref.artifact_id != ref.request_id
        or request.query_envelope_ref.artifact_hash != ref.query_envelope_hash
    ):
        raise OfficeSkillError("OFFICE_REQUEST_BINDING_MISMATCH")
    source_ids = tuple(sorted(source.source_id for source in invocation.sources))
    attachment_refs = tuple(
        sorted(source.attachment_ref for source in invocation.sources if source.attachment_ref)
    )
    if not set(source_ids) <= set(grant.authorized_source_ids):
        raise OfficeSkillError("OFFICE_SOURCE_SCOPE_MISMATCH")
    if attachment_refs != grant.attachment_refs or attachment_refs != tuple(
        sorted(route.scope.scope_intent.requested_resource_refs.attachment_refs)
    ):
        raise OfficeSkillError("OFFICE_ATTACHMENT_SCOPE_MISMATCH")
    if any(
        source.actor_id != ref.actor_id or source.session_id != request.session_id
        for source in invocation.sources
    ):
        raise OfficeSkillError("OFFICE_SOURCE_OWNER_MISMATCH")
    # V1 accepts already verified analysis text only; no database or KB lookup.
    if any(
        (
            grant.authorized_entity_ids,
            grant.knowledge_base_ids,
            grant.document_ids,
            grant.row_policy_refs,
            grant.field_policy_refs,
        )
    ):
        raise OfficeSkillError("OFFICE_DIRECT_DATA_SCOPE_UNSUPPORTED")
    node = ExecutionNode(
        node_id="office-generate",
        tool_name="office.workbook.inspect_structure.v1"
        if isinstance(invocation, OfficeWorkbookPreparationV1)
        else "office_skill_execute",
        capability_id=OFFICE_CAPABILITY_ID,
        inputs={"invocation_hash": invocation.content_hash},
        requirement_ids=["office-sources"],
        source_ids=source_ids,
        attachment_refs=attachment_refs,
    )
    plan = bind_execution_plan(
        ExecutionPlan(
            execution_id=f"office-plan-{ref.agent_run_id}",
            shape="single",
            nodes=[node],
            dependencies={node.node_id: []},
            approved_capabilities=[OFFICE_CAPABILITY_ID],
            required_evidence_ids=["office-sources"],
            requirement_types={"office-sources": "office_source_support"},
            max_calls=1,
            max_elapsed_ms=request.max_elapsed_ms,
        ),
        grant=grant,
        request_ref=ref,
        runtime_ref=request.runtime_ref,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_plan_hash=canonical_sha256(route),
    )
    binding = OfficeExecutionBindingV1(
        run_id=ref.agent_run_id,
        request_id=ref.request_id,
        trace_id=ref.trace_id,
        actor_id=ref.actor_id,
        session_id=request.session_id,
        workspace_id=request.workspace_id,
        invocation_hash=invocation.content_hash,
        scope_grant_hash=grant.grant_hash,
        execution_plan_hash=canonical_sha256(plan),
    )
    return OfficeRunPacketV1(**request.model_dump(), plan=plan, binding=binding)
