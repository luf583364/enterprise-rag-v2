"""Minimal original routing facts retained only for bounded clarification."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Literal, Mapping, Protocol, runtime_checkable

from pydantic import Field, model_validator

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import ResolvedGoalsV1, validate_requirement_spans
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import (
    PendingDocumentIdentityDigestV1,
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
    hash_authorized_document_id,
)
from app.domain.query_routing.scope_grant import AuthorizationScopeSealV1, GoalScopeGrantV1
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    QueryEnvelope,
    QueryEnvelopeV2,
    QueryEnvelopeV3,
)

ORIGINAL_GOAL_ROUTING_CONTEXT_V1 = "original-goal-routing-context.v1"

if TYPE_CHECKING:
    from app.domain.query_routing.subject_continuation import SubjectRoutingContextV1


class OriginalContextPacketProjectionV1(ContractModel):
    """Only fields used to revalidate scope and route identity; never history."""

    envelope: AgentRunEnvelope
    context_packet_id: ContractId
    effective_query: str = Field(min_length=1)
    query_plan: QueryPlan

    @classmethod
    def from_packet(cls, packet: ContextPacket) -> "OriginalContextPacketProjectionV1":
        return cls(
            envelope=packet.envelope,
            context_packet_id=packet.context_packet_id,
            effective_query=packet.effective_query,
            query_plan=packet.query_plan,
        )


class OriginalGoalIdentityV1(ContractModel):
    candidate_id: ContractId
    goal_id: ContractId
    requirement_id: ContractId


class OriginalGoalRoutingContextV1(ContractModel):
    """Encrypted operational continuation input, not replay or an execution grant."""

    schema_version: Literal[ORIGINAL_GOAL_ROUTING_CONTEXT_V1] = ORIGINAL_GOAL_ROUTING_CONTEXT_V1
    query_envelope: QueryEnvelopeV3 | QueryEnvelopeV2 | QueryEnvelope
    packet: OriginalContextPacketProjectionV1
    resolved_goals: ResolvedGoalsV1
    identities: tuple[OriginalGoalIdentityV1, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _original_identity_is_closed(self) -> "OriginalGoalRoutingContextV1":
        envelope = self.query_envelope
        packet = self.packet
        if (
            packet.envelope.request_id != envelope.request_context.request_id
            or packet.envelope.raw_query != envelope.query_input.raw_query
            or packet.envelope.release_id != envelope.runtime_snapshot.release_id
            or (
                packet.envelope.session_id is not None
                and packet.envelope.session_id
                != envelope.conversation_context.conversation_session_id
            )
        ):
            raise ValueError("original context packet does not match QueryEnvelope")
        candidates = self.resolved_goals.candidate.goal_candidates
        if [item.candidate_id for item in self.identities] != [
            item.candidate_id for item in candidates
        ]:
            raise ValueError("original goal identities must follow candidate order")
        for field in ("goal_id", "requirement_id"):
            values = [getattr(item, field) for item in self.identities]
            if len(values) != len(set(values)):
                raise ValueError("original goal identities must be unique")
        validate_requirement_spans(self.resolved_goals.candidate, packet.effective_query)
        return self

    @classmethod
    def capture(
        cls,
        *,
        envelope: QueryEnvelope,
        packet: ContextPacket,
        resolved: ResolvedGoalsV1,
        goal_ids: Mapping[str, str],
        requirement_ids: Mapping[str, str],
    ) -> "OriginalGoalRoutingContextV1":
        candidates = resolved.candidate.goal_candidates
        candidate_ids = {item.candidate_id for item in candidates}
        if set(goal_ids) != candidate_ids or set(requirement_ids) != candidate_ids:
            raise ValueError("original goal mappings must cover every candidate")
        return cls(
            query_envelope=envelope,
            packet=OriginalContextPacketProjectionV1.from_packet(packet),
            resolved_goals=resolved,
            identities=tuple(
                OriginalGoalIdentityV1(
                    candidate_id=item.candidate_id,
                    goal_id=goal_ids[item.candidate_id],
                    requirement_id=requirement_ids[item.candidate_id],
                )
                for item in candidates
            ),
        )

    @property
    def query_envelope_hash(self) -> str:
        return canonical_sha256(self.query_envelope)

    @property
    def goal_ids(self) -> dict[str, str]:
        return {item.candidate_id: item.goal_id for item in self.identities}

    @property
    def requirement_ids(self) -> dict[str, str]:
        return {item.candidate_id: item.requirement_id for item in self.identities}


@runtime_checkable
class OriginalGoalContextStore(Protocol):
    def create_with_original_context(
        self,
        state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        context: OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1,
    ) -> PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5: ...

    def read_original_context_for_resume(
        self,
        state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        *,
        now: datetime,
    ) -> OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1: ...

    def supersede_with_original_context(
        self,
        previous: PendingRouteStateV2 | PendingRouteStateV4,
        successor: PendingRouteStateV2,
        *,
        expected_state_hash: str,
        context: GoalSlotRoutingContextV1,
    ) -> PendingRouteStateV2: ...


class GoalSlotRoutingContextV1(ContractModel):
    """Encrypted original semantics plus the latest deterministic slot resolution.

    No tool results, history or authorization token is stored. Original semantics
    remain immutable; the current snapshot is replaced only with the pending CAS.
    """

    schema_version: Literal["goal-slot-routing-context.v1"] = "goal-slot-routing-context.v1"
    original: OriginalGoalRoutingContextV1
    current: OriginalGoalRoutingContextV1
    scope_ceiling: tuple[GoalScopeGrantV1, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _preserve_original_goals(self) -> "GoalSlotRoutingContextV1":
        if (
            self.original.identities != self.current.identities
            or self.original.packet.effective_query != self.current.packet.effective_query
            or self.original.query_envelope.actor_context.actor_id
            != self.current.query_envelope.actor_context.actor_id
            or self.original.query_envelope.conversation_context.conversation_session_id
            != self.current.query_envelope.conversation_context.conversation_session_id
            or self.original.query_envelope.requested_resources
            != self.current.query_envelope.requested_resources
        ):
            raise ValueError("slot continuation changed original identity or resources")
        original = self.original.resolved_goals.candidate.model_dump(mode="json")
        current = self.current.resolved_goals.candidate.model_dump(mode="json")
        # An edit of a single displayed proposal may narrow its output to monthly
        # rows. All original candidate fields, resources and scopes remain pinned.
        if self.original.resolved_goals.analysis_proposal and len(current["goal_candidates"]) == 1:
            edited = self.current.resolved_goals.candidate.goal_candidates[0]
            answer = edited.analysis_answer
            if (
                edited.goal_type == "business.descriptive_analysis"
                and edited.recent_business_review
                and answer
                and answer.operation == "total"
                and answer.presentation == "monthly_only"
                and "analysis_answer" not in original["goal_candidates"][0]
            ):
                current["goal_candidates"][0].pop("analysis_answer")
        for prior, updated in zip(
            self.original.resolved_goals.goal_resolutions,
            self.current.resolved_goals.goal_resolutions,
            strict=True,
        ):
            if prior.analysis_version != updated.analysis_version:
                raise ValueError("slot continuation changed analysis version")
        for payload in (original, current):
            for goal, local in zip(
                payload["goal_candidates"],
                self.original.resolved_goals.goal_resolutions,
                strict=True,
            ):
                if local.analysis_version is None:
                    goal.pop("standalone_query")
        if (
            original != current
            or {item.goal_id for item in self.scope_ceiling}
            != {item.goal_id for item in self.original.identities}
            or any(item.outcome != "authorized" for item in self.scope_ceiling)
        ):
            raise ValueError("slot continuation changed Goal semantics or scope ceiling")
        return self

    @property
    def scope_hash(self) -> str:
        return canonical_sha256([item.model_dump(mode="json") for item in self.scope_ceiling])


class GoalSlotRoutingContextV2(GoalSlotRoutingContextV1):
    """After document clarification, keep verified identities while filling slots."""

    schema_version: Literal["goal-slot-routing-context.v2"] = "goal-slot-routing-context.v2"
    document_origin_state_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_scope_seal: AuthorizationScopeSealV1
    confirmed_document_identities: tuple[PendingDocumentIdentityDigestV1, ...] = Field(
        min_length=1,
        max_length=32,
    )

    @model_validator(mode="after")
    def _documents_match_original_goal_scope(self) -> "GoalSlotRoutingContextV2":
        scopes = {item.goal_id: item for item in self.scope_ceiling}
        identities = {item.goal_id: item for item in self.original.identities}
        documents = self.confirmed_document_identities
        if len({item.goal_id for item in documents}) != len(documents) or {
            item.goal_id for item in documents
        } != {item.goal_id for item in self.scope_ceiling if item.document_ids}:
            raise ValueError("confirmed documents must cover the document-scoped Goals")
        for document in documents:
            scope = scopes[document.goal_id]
            identity = identities[document.goal_id]
            if (
                document.candidate_id != identity.candidate_id
                or document.requirement_id != identity.requirement_id
                or len(scope.knowledge_base_ids) != 1
                or len(scope.document_ids) != 1
                or hash_authorized_document_id("kb_id", scope.knowledge_base_ids[0])
                != document.kb_id_sha256
                or hash_authorized_document_id("document_id", scope.document_ids[0])
                != document.document_id_sha256
            ):
                raise ValueError("confirmed document changed Goal scope")
        return self
