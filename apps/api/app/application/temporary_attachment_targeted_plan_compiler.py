"""Compile an exact targeted-attachment RoutePlan into one governed tool call.

The raw query remains in the typed :class:`AttachmentTargetedExecutionRequestV1`.
The ExecutionNode deliberately carries only that request's content hash, so the
plan cannot duplicate user text or make it an ungoverned tool input.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.application.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan,
)
from app.application.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.attachment_targeted_execution import (
    AttachmentTargetedExecutionRequestV1,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.plan_validator import PlanValidationError, PlanValidator
from app.domain.context.attachment_analysis import CHUNKER_VERSION
from app.domain.context.temporary_attachment_scope import (
    ATTACHMENT_CHUNKER_VERSION_INPUT,
    ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT,
    ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT,
    ATTACHMENT_MANIFEST_SET_HASH_INPUT,
    ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT,
    ATTACHMENT_ROUTE_PLAN_HASH_INPUT,
    ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS,
    ATTACHMENT_TARGETED_MAX_CALLS,
    ATTACHMENT_TARGETED_MAX_ELAPSED_MS,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
    owner_session_binding_hash,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.route_plan import GoalSpec, RoutePlan
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


ATTACHMENT_TARGETED_EXECUTION_COMPILATION_V1_SCHEMA_VERSION = (
    "attachment-targeted-execution-compilation.v1"
)


class AttachmentTargetedExecutionCompilationV1(ContractModel):
    """The sealed request plus its separately transportable execution plan."""

    schema_version: Literal["attachment-targeted-execution-compilation.v1"] = (
        ATTACHMENT_TARGETED_EXECUTION_COMPILATION_V1_SCHEMA_VERSION
    )
    execution_request: AttachmentTargetedExecutionRequestV1
    execution_plan: ExecutionPlan

    @property
    def compilation_hash(self) -> str:
        return canonical_sha256(self)


class AttachmentTargetedExecutionCompileError(ValueError):
    """Stable refusal emitted before the targeted retrieval tool can run."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class AttachmentTargetedExecutionPlanCompiler:
    """Compile only an active, exact-scope targeted attachment RoutePlan."""

    scope_resolver: TemporaryAttachmentScopeResolver
    enabled: bool = False
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def compile(
        self,
        *,
        route_plan: RoutePlan,
        scope_grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        conversation_session_id: str,
    ) -> AttachmentTargetedExecutionCompilationV1:
        if not self.enabled:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_DISABLED"
            )
        now = self._aware_now()
        goal, requirement_ids, attachment_refs = self._validate_route_closure(
            route_plan=route_plan,
            scope_grant=scope_grant,
            request_ref=request_ref,
            runtime_ref=runtime_ref,
            now=now,
        )
        try:
            resolution = self.scope_resolver.resolve(
                actor_id=scope_grant.actor_id,
                session_id=conversation_session_id,
                attachment_refs=attachment_refs,
            )
        except TemporaryAttachmentScopeResolutionError as exc:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_SCOPE_NOT_AVAILABLE"
            ) from exc

        expected_owner_hash = owner_session_binding_hash(
            actor_id=scope_grant.actor_id,
            session_id=conversation_session_id,
        )
        if (
            tuple(binding.attachment_ref for binding in resolution.manifest_bindings)
            != attachment_refs
            or any(
                binding.owner_session_binding_hash != expected_owner_hash
                for binding in resolution.manifest_bindings
            )
        ):
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_SCOPE_BINDING_MISMATCH"
            )

        execution_request = AttachmentTargetedExecutionRequestV1.create(
            request_ref=request_ref,
            route_plan_id=route_plan.route_plan_id,
            route_plan_revision=route_plan.revision,
            route_plan_hash=canonical_sha256(route_plan),
            scope_grant_ref=scope_grant.to_execution_ref(),
            runtime_ref=runtime_ref,
            goal_id=goal.goal_id,
            original_query=goal.standalone_query,
            requirement_ids=requirement_ids,
            attachment_refs=attachment_refs,
            manifest_set_hash=resolution.manifest_set_hash,
            owner_session_binding_hash=expected_owner_hash,
            chunker_version=CHUNKER_VERSION,
            chunk_target_tokens=ATTACHMENT_TARGETED_CHUNK_TARGET_TOKENS,
            max_calls=ATTACHMENT_TARGETED_MAX_CALLS,
            max_elapsed_ms=ATTACHMENT_TARGETED_MAX_ELAPSED_MS,
            max_parallel_nodes=1,
        )
        plan = self._compile_plan(execution_request)
        try:
            PlanValidator(
                approved_capabilities={TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID},
                approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
            ).validate(plan)
        except PlanValidationError as exc:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_PLAN_INVALID"
            ) from exc
        try:
            bound_plan = bind_execution_plan(
                plan,
                grant=scope_grant,
                request_ref=request_ref,
                runtime_ref=runtime_ref,
                route_plan_id=route_plan.route_plan_id,
                route_plan_revision=route_plan.revision,
                route_plan_hash=execution_request.route_plan_hash,
            )
        except ExecutionScopeViolation as exc:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_SCOPE_BINDING_FAILED"
            ) from exc
        return AttachmentTargetedExecutionCompilationV1(
            execution_request=execution_request,
            execution_plan=bound_plan,
        )

    @staticmethod
    def _validate_route_closure(
        *,
        route_plan: RoutePlan,
        scope_grant: AuthorizedScopeGrant,
        request_ref: RequestRef,
        runtime_ref: RuntimeRef,
        now: datetime,
    ) -> tuple[GoalSpec, tuple[str, ...], tuple[str, ...]]:
        if route_plan.disposition != "proceed" or len(route_plan.goals) != 1:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_ROUTE_PLAN_NOT_EXECUTABLE"
            )
        goal = route_plan.goals[0]
        if goal.goal_type != TEMPORARY_ATTACHMENT_TARGETED_GOAL:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_ROUTE_GOAL_MISMATCH"
            )
        if route_plan.scope.authorized_scope_grant_ref != scope_grant.to_ref():
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_ROUTE_GRANT_MISMATCH"
            )
        route_request = route_plan.request_ref
        if (
            route_request.request_id != request_ref.request_id
            or route_request.trace_id != request_ref.trace_id
            or route_request.query_envelope_hash != request_ref.query_envelope_hash
            or route_request.context_packet_id != request_ref.context_packet_id
            or route_request.context_packet_revision != request_ref.context_packet_revision
            or scope_grant.request_id != request_ref.request_id
            or scope_grant.trace_id != request_ref.trace_id
            or scope_grant.actor_id != request_ref.actor_id
            or scope_grant.workspace != request_ref.workspace
        ):
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_REQUEST_MISMATCH"
            )
        if (
            scope_grant.capability_registry_version != runtime_ref.capability_registry_version
            or scope_grant.data_profile_version != runtime_ref.runtime_data_profile_version
            or scope_grant.source_binding_version != runtime_ref.source_binding_version
        ):
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_RUNTIME_MISMATCH"
            )
        if not scope_grant.issued_at <= now < scope_grant.expires_at:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_SCOPE_GRANT_EXPIRED"
            )
        exact_scope = (
            scope_grant.scope_outcome == "full"
            and scope_grant.requested_goal_types == (TEMPORARY_ATTACHMENT_TARGETED_GOAL,)
            and scope_grant.authorized_goal_types == (TEMPORARY_ATTACHMENT_TARGETED_GOAL,)
            and scope_grant.authorized_capability_ids
            == (TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,)
            and scope_grant.authorized_source_ids == (TEMPORARY_ATTACHMENT_SOURCE_ID,)
            and bool(scope_grant.attachment_refs)
            and not scope_grant.knowledge_base_ids
            and not scope_grant.document_ids
            and not scope_grant.authorized_entity_ids
            and not scope_grant.row_policy_refs
            and not scope_grant.field_policy_refs
        )
        if not exact_scope:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_SCOPE_NOT_EXACT"
            )
        requirements = goal.evidence_requirements
        if not requirements or any(
            item.evidence_kind != "temporary_attachment" or not item.required
            for item in requirements
        ):
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EVIDENCE_REQUIREMENT_INVALID"
            )
        requirement_ids = tuple(item.requirement_id for item in requirements)
        subject_refs = tuple(
            sorted({subject for item in requirements for subject in item.subject_refs})
        )
        requested_refs = tuple(
            sorted(route_plan.scope.scope_intent.requested_resource_refs.attachment_refs)
        )
        if (
            not subject_refs
            or subject_refs != requested_refs
            or requested_refs != scope_grant.attachment_refs
        ):
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EVIDENCE_SCOPE_MISMATCH"
            )
        return goal, requirement_ids, subject_refs

    @staticmethod
    def _compile_plan(
        request: AttachmentTargetedExecutionRequestV1,
    ) -> ExecutionPlan:
        identity = canonical_sha256(
            {
                "template": "attachment-targeted-retrieval.v1",
                "execution_request_hash": request.content_hash,
                "capability_id": TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
                "source_id": TEMPORARY_ATTACHMENT_SOURCE_ID,
            }
        )
        node_id = f"node:attachment-targeted:{identity[:24]}"
        return ExecutionPlan(
            execution_id=f"execution:attachment-targeted:{identity[:24]}",
            revision=1,
            shape="single",
            nodes=[
                ExecutionNode(
                    node_id=node_id,
                    tool_name="attachment_targeted_retrieval",
                    capability_id=TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
                    # Only opaque, typed request/binding hashes cross this boundary.
                    inputs={
                        ATTACHMENT_EXECUTION_REQUEST_HASH_INPUT: request.content_hash,
                        ATTACHMENT_ROUTE_PLAN_HASH_INPUT: request.route_plan_hash,
                        ATTACHMENT_MANIFEST_SET_HASH_INPUT: request.manifest_set_hash,
                        ATTACHMENT_OWNER_SESSION_BINDING_HASH_INPUT: (
                            request.owner_session_binding_hash
                        ),
                        ATTACHMENT_CHUNKER_VERSION_INPUT: request.chunker_version,
                        ATTACHMENT_CHUNK_TARGET_TOKENS_INPUT: str(
                            request.chunk_target_tokens
                        ),
                    },
                    depends_on=[],
                    requirement_ids=list(request.requirement_ids),
                    source_ids=(TEMPORARY_ATTACHMENT_SOURCE_ID,),
                    attachment_refs=request.attachment_refs,
                )
            ],
            dependencies={node_id: []},
            approved_capabilities=[TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID],
            source_binding_id=TEMPORARY_ATTACHMENT_SOURCE_ID,
            required_evidence_ids=list(request.requirement_ids),
            requirement_types={
                requirement_id: "temporary_attachment"
                for requirement_id in request.requirement_ids
            },
            max_calls=request.max_calls,
            max_elapsed_ms=request.max_elapsed_ms,
        )

    def _aware_now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise AttachmentTargetedExecutionCompileError(
                "ATTACHMENT_TARGETED_EXECUTION_CLOCK_INVALID"
            )
        return value


__all__ = [
    "ATTACHMENT_TARGETED_EXECUTION_COMPILATION_V1_SCHEMA_VERSION",
    "AttachmentTargetedExecutionCompilationV1",
    "AttachmentTargetedExecutionCompileError",
    "AttachmentTargetedExecutionPlanCompiler",
]
