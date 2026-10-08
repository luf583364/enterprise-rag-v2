"""Versioned provenance of an original Goal across a new clarification request."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
from app.domain.query_routing.pending_state import PendingRouteStateV4, PendingRouteStateV5
from app.domain.query_routing.query_envelope import ContractId, ContractModel, QueryEnvelope


class GoalContinuationContextV1(ContractModel):
    """Old semantics are provenance; authorization belongs to the new request."""

    schema_version: Literal["goal-continuation-context.v1"] = "goal-continuation-context.v1"
    original_request_id: ContractId
    current_request_id: ContractId
    original_context_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_context_packet_id: ContractId
    current_query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    pending_state_id: ContractId
    pending_state_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    route_plan_id: ContractId
    next_route_plan_revision: int = Field(ge=2)
    goal_identity_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    current_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _request_identity_changes(self) -> "GoalContinuationContextV1":
        if self.original_request_id == self.current_request_id:
            raise ValueError("clarification continuation requires a new request identity")
        return self

    @classmethod
    def bind(
        cls,
        *,
        state: PendingRouteStateV4 | PendingRouteStateV5,
        original: OriginalGoalRoutingContextV1,
        current: QueryEnvelope,
        current_grant_hash: str,
    ) -> "GoalContinuationContextV1":
        if (
            state.original_request_id != original.query_envelope.request_context.request_id
            or state.query_envelope_hash != original.query_envelope_hash
            or state.actor_id != current.actor_context.actor_id
            or state.conversation_session_id != current.conversation_context.conversation_session_id
            or state.scope_intent.requested_resource_refs != current.requested_resources
            or tuple(
                (item.candidate_id, item.goal_id, item.requirement_id)
                for item in original.identities
            )
            != tuple(
                (item.candidate_id, item.goal_id, item.requirement_id) for item in state.goal_states
            )
        ):
            raise ValueError("continuation source or scope changed")
        return cls(
            original_request_id=state.original_request_id,
            current_request_id=current.request_context.request_id,
            original_context_sha256=canonical_sha256(original),
            original_context_packet_id=original.packet.context_packet_id,
            current_query_envelope_hash=canonical_sha256(current),
            pending_state_id=state.pending_state_id,
            pending_state_hash=state.state_hash,
            route_plan_id=state.route_plan_id,
            next_route_plan_revision=state.route_plan_revision + 1,
            goal_identity_sha256=canonical_sha256(
                [item.model_dump(mode="json") for item in original.identities]
            ),
            current_grant_hash=current_grant_hash,
        )


def current_continuation_packet(
    context: GoalContinuationContextV1,
    *,
    original: OriginalGoalRoutingContextV1,
    current: QueryEnvelope,
) -> ContextPacket:
    """Adapt verified source semantics to the current request without reading memory."""

    if (
        context.original_context_sha256 != canonical_sha256(original)
        or context.current_query_envelope_hash != canonical_sha256(current)
        or context.original_context_packet_id != original.packet.context_packet_id
    ):
        raise ValueError("continuation packet source changed")
    source = original.packet.envelope
    return ContextPacket(
        context_packet_id=f"continuation:{canonical_sha256(context)[:32]}",
        envelope=AgentRunEnvelope(
            agent_run_id=current.request_context.request_id,
            request_id=current.request_context.request_id,
            session_id=current.conversation_context.conversation_session_id,
            workspace_mode=source.workspace_mode,
            raw_query=current.query_input.raw_query,
            release_id=current.runtime_snapshot.release_id,
            model_version=source.model_version,
        ),
        effective_query=original.packet.effective_query,
        query_plan=original.packet.query_plan,
        mode="clarification",
    )
