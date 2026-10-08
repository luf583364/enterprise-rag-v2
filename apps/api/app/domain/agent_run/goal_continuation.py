"""Execution-owned short-lived checkpoints; never an authorization grant."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field, model_validator

from app.domain.agent_run.goal_execution_plan import GoalNodeScopeBindingV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.agent_run.execution_result import DocumentExcerptsPayload
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.knowledge_revision_full_text import KNOWLEDGE_FULLTEXT_CAPABILITY
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.query_routing.route_plan import GoalSpecV2
from app.domain.query_routing.pending_state import (
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
)

_CURRENT_EXECUTION_GOAL_TOOLS = frozenset(
    {"business_lookup", KNOWLEDGE_FULLTEXT_CAPABILITY, "knowledge_catalog"}
)


def goal_requires_current_execution(tool_name: str) -> bool:
    """These results require a real execution under the newly issued Grant."""
    return tool_name in _CURRENT_EXECUTION_GOAL_TOOLS


def goal_semantics_hash_for_goal(goal: GoalSpecV2) -> str:
    """The one stable original/current Goal comparison used by all layers."""
    return canonical_sha256(
        goal.model_dump(
            mode="json",
            exclude={
                "confidence",
                "reason_codes",
                "requirement_span_ref",
            },
        )
    )


class GoalContinuationReferenceReader(Protocol):
    """Routing may discover an opaque reference, never read Execution payloads."""

    def reference_for_pending(
        self,
        pending: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        *,
        now: datetime,
    ) -> str | None: ...


class GoalContinuationStore(GoalContinuationReferenceReader, Protocol):
    def save(
        self,
        checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2,
        *,
        pending: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        now: datetime,
    ) -> str: ...

    def read_for_execution(
        self,
        checkpoint_id: str,
        *,
        grant: AuthorizedScopeGrantV3,
        original_request_id: str,
        route_plan_id: str,
        conversation_session_id: str,
        now: datetime,
    ) -> GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2: ...

    def delete_chain(
        self,
        pending: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        *,
        now: datetime,
    ) -> None: ...


def continuation_authority_hash(grant: AuthorizedScopeGrantV3) -> str:
    """Stable control-plane identity, excluding per-request IDs and lifetimes."""
    return canonical_sha256(
        {
            name: getattr(grant, name)
            for name in (
                "actor_id",
                "role",
                "workspace",
                "authorization_mode",
                "authorization_revision",
                "data_profile_version",
                "source_binding_version",
                "capability_registry_version",
                "goal_registry_version",
                "release_id",
                "knowledge_query_capability_granted",
                "authorization_source_kinds",
                "authorized_resource_types",
                "authorized_resource_actions",
            )
        }
    )


class CompletedGoalRecordV1(ContractModel):
    scope: GoalNodeScopeBindingV1
    goal_semantics_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    result: GoalToolResultV1

    @model_validator(mode="after")
    def _binding(self) -> "CompletedGoalRecordV1":
        scope, result = self.scope, self.result
        if result.status not in {"ok", "empty"} or (
            result.node_id != scope.node_id
            or result.goal_id != scope.goal_id
            or result.requirement_id != scope.requirement_id
            or result.request_id != scope.request_id
            or result.actor_id != scope.actor_id
            or result.release_id != scope.release_id
            or result.parent_grant_hash != scope.parent_grant_hash
            or result.node_scope_hash != scope.content_hash
            or result.capability_id != scope.capability_id
            or (
                result.typed_payload is not None
                and result.typed_payload.payload_kind != scope.output_type
            )
        ):
            raise ValueError("checkpoint requires an exact completed Goal result")
        return self


class CompletedGoalRecordV2(CompletedGoalRecordV1):
    """The unchanged original result and the original producer's actual receipt."""

    membership_receipt: GoalMembershipReceiptV1 | None = None

    @model_validator(mode="after")
    def _original_membership_proof(self):
        result, receipt = self.result, self.membership_receipt
        knowledge = "knowledge_search" in {result.tool_name, result.capability_id}
        if knowledge and result.status == "ok":
            payload = result.typed_payload
            if (
                result.tool_name != "knowledge_search"
                or result.capability_id != "knowledge_search"
                or receipt is None
                or not isinstance(payload, DocumentExcerptsPayload)
                or not payload.excerpts
                or any(excerpt.knowledge_base_lineage is None for excerpt in payload.excerpts)
                or (receipt.node_id, receipt.result_hash) != (result.node_id, result.content_hash)
                or not result.started_at <= receipt.verified_at <= result.completed_at
                or receipt.lineages_hash
                != canonical_sha256(
                    [
                        excerpt.knowledge_base_lineage.model_dump(mode="json")
                        for excerpt in payload.excerpts
                    ]
                )
            ):
                raise ValueError("GOAL_CONTINUATION_ORIGINAL_MEMBERSHIP_PROOF_MISMATCH")
        elif receipt is not None:
            raise ValueError("GOAL_CONTINUATION_UNEXPECTED_MEMBERSHIP_PROOF")
        return self


class GoalContinuationCheckpointV1(ContractModel):
    schema_version: Literal["goal-continuation-checkpoint.v1"] = "goal-continuation-checkpoint.v1"
    checkpoint_id: NonEmptyStr
    original_request_id: NonEmptyStr
    route_plan_id: NonEmptyStr
    actor_id: NonEmptyStr
    conversation_session_id: NonEmptyStr
    authority_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    records: tuple[CompletedGoalRecordV1, ...] = Field(min_length=1, max_length=64)
    created_at: datetime
    expires_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalContinuationCheckpointV1":
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(
                cls.model_construct(**payload).model_dump(mode="json"),
            ),
        )

    @model_validator(mode="after")
    def _verify(self) -> "GoalContinuationCheckpointV1":
        if any(
            t.tzinfo is None or t.utcoffset() is None for t in (self.created_at, self.expires_at)
        ):
            raise ValueError("checkpoint timestamps require timezone")
        if self.created_at >= self.expires_at:
            raise ValueError("checkpoint expiry must follow creation")
        if len({r.scope.goal_id for r in self.records}) != len(self.records):
            raise ValueError("checkpoint contains duplicate Goals")
        if any(
            r.scope.actor_id != self.actor_id or r.result.completed_at > self.created_at
            for r in self.records
        ):
            raise ValueError("checkpoint result identity or time mismatch")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("checkpoint content hash mismatch")
        return self


class GoalContinuationCheckpointV2(GoalContinuationCheckpointV1):
    schema_version: Literal["goal-continuation-checkpoint.v2"] = "goal-continuation-checkpoint.v2"
    records: tuple[CompletedGoalRecordV2, ...] = Field(min_length=1, max_length=64)


def parse_goal_continuation_checkpoint(
    values: dict,
) -> GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2:
    """Exact schema dispatch; a V1 artifact is never silently promoted to V2."""
    if not isinstance(values, dict):
        raise ValueError("GOAL_CONTINUATION_CHECKPOINT_VERSION_UNSUPPORTED")
    schema = values.get("schema_version")
    checkpoint_type = {
        "goal-continuation-checkpoint.v1": GoalContinuationCheckpointV1,
        "goal-continuation-checkpoint.v2": GoalContinuationCheckpointV2,
    }.get(schema)
    if checkpoint_type is None:
        raise ValueError("GOAL_CONTINUATION_CHECKPOINT_VERSION_UNSUPPORTED")
    return checkpoint_type.model_validate(values)


class GoalContinuationRefV1(ContractModel):
    """Current receipt links to an unchanged original result in the checkpoint."""

    checkpoint_id: NonEmptyStr
    checkpoint_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal_id: NonEmptyStr
    original_request_id: NonEmptyStr
    original_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    current_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["reused", "unavailable"]


class GoalExecutionBatchV2(GoalExecutionBatchV1):
    schema_version: Literal["goal-execution-batch.v2"] = "goal-execution-batch.v2"
    continuation_refs: tuple[GoalContinuationRefV1, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _continuations(self) -> "GoalExecutionBatchV2":
        by_goal = {r.goal_id: r for r in self.results}
        if len({r.goal_id for r in self.continuation_refs}) != len(self.continuation_refs):
            raise ValueError("duplicate continuation receipt")
        for ref in self.continuation_refs:
            current = by_goal.get(ref.goal_id)
            if (
                current is None
                or current.content_hash != ref.current_result_hash
                or ref.original_request_id == self.request_id
                or (ref.outcome == "reused") != (current.status in {"ok", "empty"})
            ):
                raise ValueError("continuation receipt mismatch")
        return self
