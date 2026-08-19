"""Checkpoint-safe state for the complete five-layer AgentRun lifecycle.

The state contains control data and immutable artifact references only. Full
queries, tool payloads, evidence text, prompts and delivery bodies are resolved
outside the checkpoint through the governed ArtifactResolver application port.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.state import AppliedPatchRef, ExecutionBudgetState
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

AGENT_RUN_STATE_V2_SCHEMA_VERSION = "agent-run-state.v2"
AGENT_RUN_STATE_PATCH_V2_SCHEMA_VERSION = "agent-run-state-patch.v2"
SafeReasonCode = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{2,127}$")]
AgentRunNodeIdV2 = Literal[
    "query_routing",
    "execution",
    "evidence",
    "analysis",
    "delivery",
    "persist_delivery",
    "emit_delivery",
    "orchestrator",
]

AgentRunLifecycleV2 = Literal[
    "created",
    "routing",
    "route_ready",
    "executing",
    "execution_ready",
    "evidence_processing",
    "evidence_ready",
    "evidence_ready_limited",
    "delta_required",
    "analyzing",
    "analysis_ready",
    "analysis_ready_limited",
    "delivery_planning",
    "delivery_ready",
    "delivery_ready_degraded",
    "persisting",
    "persisted",
    "emitting",
    "completed",
    "clarification_required",
    "refused",
    "cancelled",
    "failed",
]

_TERMINAL_LIFECYCLES = {
    "completed",
    "clarification_required",
    "refused",
    "cancelled",
    "failed",
}
_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "created": {"routing", "clarification_required", "refused", "cancelled", "failed"},
    "routing": {"route_ready", "clarification_required", "refused", "cancelled", "failed"},
    "route_ready": {"executing", "refused", "cancelled", "failed"},
    "executing": {"execution_ready", "refused", "cancelled", "failed"},
    "execution_ready": {"evidence_processing", "cancelled", "failed"},
    "evidence_processing": {
        "evidence_ready",
        "evidence_ready_limited",
        "delta_required",
        "refused",
        "cancelled",
        "failed",
    },
    "delta_required": {
        "executing",
        "evidence_ready_limited",
        "refused",
        "cancelled",
        "failed",
    },
    "evidence_ready": {"analyzing", "cancelled", "failed"},
    "evidence_ready_limited": {"analyzing", "cancelled", "failed"},
    "analyzing": {
        "analysis_ready",
        "analysis_ready_limited",
        "delta_required",
        "refused",
        "cancelled",
        "failed",
    },
    "analysis_ready": {"delivery_planning", "cancelled", "failed"},
    "analysis_ready_limited": {"delivery_planning", "cancelled", "failed"},
    "delivery_planning": {
        "delivery_ready",
        "delivery_ready_degraded",
        "refused",
        "cancelled",
        "failed",
    },
    "delivery_ready": {"persisting", "cancelled", "failed"},
    "delivery_ready_degraded": {"persisting", "cancelled", "failed"},
    "persisting": {"persisted", "cancelled", "failed"},
    "persisted": {"emitting", "cancelled", "failed"},
    "emitting": {"completed", "cancelled", "failed"},
}


class AgentRunNextActionV2(ContractModel):
    action: Literal[
        "route_request",
        "execute_plan",
        "process_evidence",
        "request_bounded_delta",
        "run_analysis",
        "run_analysis_limited",
        "plan_delivery",
        "plan_delivery_limited",
        "persist_delivery",
        "emit_delivery",
        "complete",
        "request_clarification",
        "refuse",
        "cancel",
        "fail",
    ]
    reason_code: SafeReasonCode
    target_ref: ContractId | None = None


class SafeRunErrorV2(ContractModel):
    """Payload-free error safe for ordinary checkpoints and traces."""

    error_id: ContractId
    code: SafeReasonCode
    source_node: AgentRunNodeIdV2
    retryable: bool = False
    internal_error_ref: ContractId | None = None


class AgentRunControlStateV2(ContractModel):
    execution_round: int = Field(default=1, ge=1)
    superstep: int = Field(default=0, ge=0)
    bounded_replans_used: int = Field(default=0, ge=0, le=1)
    cancellation_requested: bool = False
    cancellation_reason_code: SafeReasonCode | None = None
    applied_patch_refs: tuple[AppliedPatchRef, ...] = Field(default_factory=tuple, max_length=256)

    @model_validator(mode="after")
    def _control_is_closed(self) -> "AgentRunControlStateV2":
        keys = [item.idempotency_key for item in self.applied_patch_refs]
        if len(keys) != len(set(keys)):
            raise ValueError("applied patch idempotency keys must be unique")
        if self.cancellation_requested != (self.cancellation_reason_code is not None):
            raise ValueError("cancellation request requires exactly one safe reason")
        if self.bounded_replans_used > self.execution_round - 1:
            raise ValueError("bounded replans cannot exceed completed execution rounds")
        return self


class AgentRunStateV2(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_V2_SCHEMA_VERSION] = AGENT_RUN_STATE_V2_SCHEMA_VERSION
    state_id: ContractId
    agent_run_id: ContractId
    revision: int = Field(ge=1)
    parent_revision_ref: ArtifactRef | None = None
    lifecycle: AgentRunLifecycleV2
    request_ref: RequestRef
    query_envelope_ref: ArtifactRef
    context_packet_ref: ArtifactRef | None = None
    route_plan_ref: ArtifactRef | None = None
    pending_route_state_ref: ArtifactRef | None = None
    execution_plan_ref: ArtifactRef | None = None
    scope_grant_ref: ScopeGrantRef | None = None
    runtime_ref: RuntimeRef
    knowledge_base_snapshot_ref: ArtifactRef | None = None
    execution_batch_refs: tuple[ArtifactRef, ...] = Field(default_factory=tuple, max_length=64)
    evidence_bundle_ref: ArtifactRef | None = None
    delta_requirement_ref: ArtifactRef | None = None
    analysis_input_ref: ArtifactRef | None = None
    analysis_output_ref: ArtifactRef | None = None
    delivery_plan_ref: ArtifactRef | None = None
    answer_view_ref: ArtifactRef | None = None
    persisted_delivery_ref: ArtifactRef | None = None
    emission_ref: ArtifactRef | None = None
    budget_state: ExecutionBudgetState
    control_state: AgentRunControlStateV2 = Field(default_factory=AgentRunControlStateV2)
    next_action: AgentRunNextActionV2
    reason_codes: tuple[SafeReasonCode, ...] = Field(min_length=1, max_length=128)
    safe_errors: tuple[SafeRunErrorV2, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("state timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_closed(self) -> "AgentRunStateV2":
        if self.agent_run_id != self.request_ref.agent_run_id:
            raise ValueError("state agent_run_id must match request_ref")
        if self.query_envelope_ref.artifact_hash != self.request_ref.query_envelope_hash:
            raise ValueError("query envelope ref hash must match request_ref")
        if self.context_packet_ref is not None and (
            self.context_packet_ref.artifact_id != self.request_ref.context_packet_id
            or self.context_packet_ref.revision != self.request_ref.context_packet_revision
        ):
            raise ValueError("ContextPacket ref id/revision must match request_ref")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if self.knowledge_base_snapshot_ref is not None and self.scope_grant_ref is None:
            raise ValueError("knowledge base snapshot ref requires ScopeGrant ref")
        if (self.revision == 1) != (self.parent_revision_ref is None):
            raise ValueError("only revision 1 may omit parent_revision_ref")
        if self.parent_revision_ref is not None:
            if self.parent_revision_ref.artifact_id != self.state_id:
                raise ValueError("parent revision must reference the same state_id")
            if self.parent_revision_ref.revision != self.revision - 1:
                raise ValueError("parent revision must be immediately previous")
        _assert_unique_refs(self.execution_batch_refs, "execution batch")
        _assert_unique(self.reason_codes, "reason codes")
        _assert_unique((item.error_id for item in self.safe_errors), "safe error ids")
        _validate_action(self.lifecycle, self.next_action.action)
        self._validate_required_refs()
        if self.lifecycle == "failed" and not self.safe_errors:
            raise ValueError("failed state requires a safe error")
        if self.lifecycle == "cancelled" and not self.control_state.cancellation_requested:
            raise ValueError("cancelled state requires a cancellation request")
        return self

    def _validate_required_refs(self) -> None:
        if self.lifecycle in {"created", "routing", "refused", "cancelled", "failed"}:
            return
        if self.lifecycle == "clarification_required":
            if self.context_packet_ref is None or self.route_plan_ref is None:
                raise ValueError("clarification state requires ContextPacket and RoutePlan refs")
            return
        if (
            self.context_packet_ref is None
            or self.route_plan_ref is None
            or self.scope_grant_ref is None
        ):
            raise ValueError(
                "post-routing state requires ContextPacket, RoutePlan and ScopeGrant refs"
            )
        if self.lifecycle == "route_ready":
            return
        if self.execution_plan_ref is None:
            raise ValueError("post-planning state requires an ExecutionPlan ref")
        if self.lifecycle == "executing":
            return
        if not self.execution_batch_refs:
            raise ValueError("post-execution state requires an Execution batch ref")
        if self.lifecycle in {"execution_ready", "evidence_processing"}:
            return
        if self.evidence_bundle_ref is None:
            raise ValueError("post-evidence state requires an Evidence Bundle ref")
        if self.lifecycle == "delta_required":
            if self.delta_requirement_ref is None:
                raise ValueError("Delta state requires a requirement ref")
            return
        if self.analysis_input_ref is None:
            raise ValueError("Analysis state requires an Analysis input ref")
        if self.lifecycle in {
            "evidence_ready",
            "evidence_ready_limited",
            "analyzing",
        }:
            return
        if self.analysis_output_ref is None:
            raise ValueError("post-Analysis state requires an Analysis output ref")
        if self.lifecycle in {
            "analysis_ready",
            "analysis_ready_limited",
            "delivery_planning",
        }:
            return
        if self.delivery_plan_ref is None or self.answer_view_ref is None:
            raise ValueError("post-Delivery state requires Delivery Plan and Answer View refs")
        if self.lifecycle in {
            "delivery_ready",
            "delivery_ready_degraded",
            "persisting",
        }:
            return
        if self.persisted_delivery_ref is None:
            raise ValueError("post-persist state requires a persisted Delivery ref")
        if self.lifecycle in {"persisted", "emitting"}:
            return
        if self.lifecycle == "completed" and self.emission_ref is None:
            raise ValueError("completed state requires an emission ref")

    @property
    def state_hash(self) -> str:
        return canonical_sha256(self)


class AgentRunStatePatchV2(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_PATCH_V2_SCHEMA_VERSION] = (
        AGENT_RUN_STATE_PATCH_V2_SCHEMA_VERSION
    )
    agent_run_id: ContractId
    expected_revision: int = Field(ge=1)
    source_node: AgentRunNodeIdV2
    idempotency_key: NonEmptyStr
    lifecycle: AgentRunLifecycleV2 | None = None
    context_packet_ref: ArtifactRef | None = None
    route_plan_ref: ArtifactRef | None = None
    pending_route_state_ref: ArtifactRef | None = None
    execution_plan_ref: ArtifactRef | None = None
    scope_grant_ref: ScopeGrantRef | None = None
    knowledge_base_snapshot_ref: ArtifactRef | None = None
    append_execution_batch_refs: tuple[ArtifactRef, ...] = Field(
        default_factory=tuple, max_length=64
    )
    evidence_bundle_ref: ArtifactRef | None = None
    delta_requirement_ref: ArtifactRef | None = None
    analysis_input_ref: ArtifactRef | None = None
    analysis_output_ref: ArtifactRef | None = None
    delivery_plan_ref: ArtifactRef | None = None
    answer_view_ref: ArtifactRef | None = None
    persisted_delivery_ref: ArtifactRef | None = None
    emission_ref: ArtifactRef | None = None
    budget_state: ExecutionBudgetState | None = None
    control_state: AgentRunControlStateV2 | None = None
    next_action: AgentRunNextActionV2 | None = None
    append_reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)
    append_safe_errors: tuple[SafeRunErrorV2, ...] = Field(default_factory=tuple, max_length=32)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def _updated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("patch updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _patch_is_closed(self) -> "AgentRunStatePatchV2":
        changes = (
            self.lifecycle is not None,
            self.context_packet_ref is not None,
            self.route_plan_ref is not None,
            self.pending_route_state_ref is not None,
            self.execution_plan_ref is not None,
            self.scope_grant_ref is not None,
            self.knowledge_base_snapshot_ref is not None,
            bool(self.append_execution_batch_refs),
            self.evidence_bundle_ref is not None,
            self.delta_requirement_ref is not None,
            self.analysis_input_ref is not None,
            self.analysis_output_ref is not None,
            self.delivery_plan_ref is not None,
            self.answer_view_ref is not None,
            self.persisted_delivery_ref is not None,
            self.emission_ref is not None,
            self.budget_state is not None,
            self.control_state is not None,
            self.next_action is not None,
            bool(self.append_reason_codes),
            bool(self.append_safe_errors),
        )
        if not any(changes):
            raise ValueError("state patch must contain at least one change")
        _assert_unique_refs(self.append_execution_batch_refs, "patch execution batch")
        _assert_unique(self.append_reason_codes, "patch reason codes")
        _assert_unique((item.error_id for item in self.append_safe_errors), "patch safe error ids")
        return self

    @property
    def patch_hash(self) -> str:
        return canonical_sha256(self)


def apply_state_patch_v2(
    state: AgentRunStateV2,
    patch: AgentRunStatePatchV2,
) -> AgentRunStateV2:
    if patch.agent_run_id != state.agent_run_id:
        raise ValueError("patch agent_run_id mismatch")
    replay = next(
        (
            item
            for item in state.control_state.applied_patch_refs
            if item.idempotency_key == patch.idempotency_key
        ),
        None,
    )
    if replay is not None:
        if replay.patch_hash != patch.patch_hash:
            raise ValueError("idempotency key reused with different patch")
        return state
    if patch.expected_revision != state.revision:
        raise ValueError("stale state patch revision")
    if not _patch_has_semantic_change(state, patch):
        raise ValueError("state patch has no semantic change")
    _assert_node_owns_patch(patch)
    if patch.updated_at < state.updated_at:
        raise ValueError("patch updated_at cannot move backwards")
    if state.lifecycle in _TERMINAL_LIFECYCLES:
        raise ValueError("terminal state cannot be patched")
    if patch.lifecycle is not None and patch.lifecycle not in _ALLOWED_TRANSITIONS[state.lifecycle]:
        raise ValueError("illegal lifecycle transition")
    if patch.budget_state is not None:
        _assert_budget_not_expanded(state.budget_state, patch.budget_state)
    if patch.control_state is not None:
        _assert_control_not_rewound(state.control_state, patch.control_state)
    _assert_bounded_delta_transition(state, patch)
    _assert_immutable_ref(state.route_plan_ref, patch.route_plan_ref, "route plan")
    _assert_immutable_ref(
        state.context_packet_ref,
        patch.context_packet_ref,
        "context packet",
    )
    _assert_immutable_ref(
        state.pending_route_state_ref,
        patch.pending_route_state_ref,
        "pending route state",
    )
    _assert_immutable_ref(state.scope_grant_ref, patch.scope_grant_ref, "scope grant")
    _assert_immutable_ref(
        state.knowledge_base_snapshot_ref,
        patch.knowledge_base_snapshot_ref,
        "knowledge base snapshot",
    )
    _assert_versioned_ref(
        state.execution_plan_ref,
        patch.execution_plan_ref,
        "execution plan",
    )
    _assert_versioned_ref(
        state.evidence_bundle_ref,
        patch.evidence_bundle_ref,
        "evidence bundle",
    )
    _assert_immutable_ref(
        state.delta_requirement_ref,
        patch.delta_requirement_ref,
        "delta requirement",
    )
    for field, label in (
        ("analysis_input_ref", "analysis input"),
        ("analysis_output_ref", "analysis output"),
        ("delivery_plan_ref", "delivery plan"),
        ("answer_view_ref", "answer view"),
        ("persisted_delivery_ref", "persisted delivery"),
        ("emission_ref", "emission"),
    ):
        _assert_immutable_ref(getattr(state, field), getattr(patch, field), label)

    batches = (*state.execution_batch_refs, *patch.append_execution_batch_refs)
    _assert_unique_refs(batches, "execution batch")
    errors = (*state.safe_errors, *patch.append_safe_errors)
    _assert_unique((item.error_id for item in errors), "safe error ids")
    reasons = tuple(dict.fromkeys((*state.reason_codes, *patch.append_reason_codes)))
    next_revision = state.revision + 1
    control = patch.control_state or state.control_state
    control = control.model_copy(
        update={
            "applied_patch_refs": (
                *control.applied_patch_refs,
                AppliedPatchRef(
                    idempotency_key=patch.idempotency_key,
                    patch_hash=patch.patch_hash,
                    applied_revision=next_revision,
                ),
            )
        }
    )
    update: dict[str, object] = {
        "revision": next_revision,
        "parent_revision_ref": ArtifactRef(
            artifact_id=state.state_id,
            revision=state.revision,
            artifact_hash=state.state_hash,
        ),
        "execution_batch_refs": batches,
        "control_state": control,
        "reason_codes": reasons,
        "safe_errors": errors,
        "updated_at": patch.updated_at,
    }
    for field in (
        "lifecycle",
        "route_plan_ref",
        "context_packet_ref",
        "pending_route_state_ref",
        "execution_plan_ref",
        "scope_grant_ref",
        "knowledge_base_snapshot_ref",
        "evidence_bundle_ref",
        "delta_requirement_ref",
        "analysis_input_ref",
        "analysis_output_ref",
        "delivery_plan_ref",
        "answer_view_ref",
        "persisted_delivery_ref",
        "emission_ref",
        "budget_state",
        "next_action",
    ):
        value = getattr(patch, field)
        if value is not None:
            update[field] = value
    return AgentRunStateV2.model_validate({**state.model_dump(), **update})


def _validate_action(lifecycle: str, action: str) -> None:
    expected = {
        "created": {"route_request"},
        "routing": {"route_request"},
        "route_ready": {"execute_plan"},
        "executing": {"execute_plan"},
        "execution_ready": {"process_evidence"},
        "evidence_processing": {"process_evidence"},
        "delta_required": {"request_bounded_delta"},
        "evidence_ready": {"run_analysis"},
        "evidence_ready_limited": {"run_analysis_limited"},
        "analyzing": {"run_analysis", "run_analysis_limited"},
        "analysis_ready": {"plan_delivery"},
        "analysis_ready_limited": {"plan_delivery_limited"},
        "delivery_planning": {"plan_delivery", "plan_delivery_limited"},
        "delivery_ready": {"persist_delivery"},
        "delivery_ready_degraded": {"persist_delivery"},
        "persisting": {"persist_delivery"},
        "persisted": {"emit_delivery"},
        "emitting": {"emit_delivery"},
        "completed": {"complete"},
        "clarification_required": {"request_clarification"},
        "refused": {"refuse"},
        "cancelled": {"cancel"},
        "failed": {"fail"},
    }[lifecycle]
    if action not in expected:
        raise ValueError("lifecycle does not match next action")


def _assert_budget_not_expanded(
    current: ExecutionBudgetState,
    proposed: ExecutionBudgetState,
) -> None:
    if proposed.max_calls > current.max_calls:
        raise ValueError("patch cannot increase max_calls")
    if proposed.used_calls < current.used_calls:
        raise ValueError("patch cannot decrease used_calls")
    if proposed.max_elapsed_ms > current.max_elapsed_ms:
        raise ValueError("patch cannot increase max_elapsed_ms")
    if proposed.elapsed_ms < current.elapsed_ms:
        raise ValueError("patch cannot decrease elapsed_ms")


def _assert_control_not_rewound(
    current: AgentRunControlStateV2,
    proposed: AgentRunControlStateV2,
) -> None:
    if proposed.applied_patch_refs != current.applied_patch_refs:
        raise ValueError("patch cannot rewrite applied patch history")
    if proposed.execution_round < current.execution_round:
        raise ValueError("patch cannot decrease execution_round")
    if proposed.execution_round > current.execution_round + 1:
        raise ValueError("patch cannot skip execution_round")
    if (
        proposed.execution_round == current.execution_round
        and proposed.superstep < current.superstep
    ):
        raise ValueError("patch cannot decrease superstep")
    if proposed.bounded_replans_used < current.bounded_replans_used:
        raise ValueError("patch cannot decrease bounded_replans_used")
    if proposed.bounded_replans_used > current.bounded_replans_used + 1:
        raise ValueError("patch cannot add more than one bounded replan")
    if current.cancellation_requested and not proposed.cancellation_requested:
        raise ValueError("patch cannot clear cancellation request")


def _assert_bounded_delta_transition(
    state: AgentRunStateV2,
    patch: AgentRunStatePatchV2,
) -> None:
    proposed_control = patch.control_state or state.control_state
    entering_delta = patch.lifecycle == "delta_required"
    resuming_execution = state.lifecycle == "delta_required" and patch.lifecycle == "executing"
    execution_round_advanced = (
        proposed_control.execution_round > state.control_state.execution_round
    )

    if entering_delta:
        if state.control_state.bounded_replans_used >= 1:
            raise ValueError("bounded delta budget is already exhausted")
        if state.delta_requirement_ref is None and patch.delta_requirement_ref is None:
            raise ValueError("Delta transition requires a requirement ref")
    if (
        state.delta_requirement_ref is None
        and patch.delta_requirement_ref is not None
        and not entering_delta
    ):
        raise ValueError("Delta requirement may be created only when entering Delta")
    if execution_round_advanced and not resuming_execution:
        raise ValueError("execution_round may advance only when Delta resumes Execution")
    if proposed_control.bounded_replans_used > state.control_state.bounded_replans_used:
        if not resuming_execution:
            raise ValueError("bounded replan may advance only when Delta resumes Execution")
        if proposed_control.bounded_replans_used != state.control_state.bounded_replans_used + 1:
            raise ValueError("bounded replan count must advance exactly once")
        if proposed_control.execution_round != state.control_state.execution_round + 1:
            raise ValueError("Delta Execution must advance exactly one execution round")
    elif resuming_execution:
        raise ValueError("Delta Execution must consume the bounded replan")
    if resuming_execution and (
        patch.execution_plan_ref is None or patch.execution_plan_ref == state.execution_plan_ref
    ):
        raise ValueError("Delta Execution requires a new ExecutionPlan revision")

    if state.execution_plan_ref is not None and patch.execution_plan_ref is not None:
        if patch.execution_plan_ref != state.execution_plan_ref and not resuming_execution:
            raise ValueError("ExecutionPlan may advance only for bounded Delta")
    if state.evidence_bundle_ref is not None and patch.evidence_bundle_ref is not None:
        if patch.evidence_bundle_ref != state.evidence_bundle_ref and not (
            state.lifecycle == "evidence_processing"
            and state.control_state.bounded_replans_used == 1
            and patch.lifecycle in {"evidence_ready", "evidence_ready_limited"}
        ):
            raise ValueError("Evidence Bundle may advance only after bounded Delta")


def _assert_immutable_ref(
    current: object | None,
    proposed: object | None,
    label: str,
) -> None:
    if current is not None and proposed is not None and current != proposed:
        raise ValueError(f"{label} ref cannot be overwritten")


def _assert_versioned_ref(
    current: ArtifactRef | None,
    proposed: ArtifactRef | None,
    label: str,
) -> None:
    if current is None or proposed is None or current == proposed:
        return
    if (
        proposed.artifact_id != current.artifact_id
        or proposed.revision != current.revision + 1
        or proposed.artifact_hash == current.artifact_hash
    ):
        raise ValueError(f"{label} ref must advance exactly one immutable revision")


def _assert_unique_refs(refs: tuple[ArtifactRef, ...], label: str) -> None:
    _assert_unique(((item.artifact_id, item.revision) for item in refs), f"{label} refs")


def _assert_unique(values, label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _patch_has_semantic_change(
    state: AgentRunStateV2,
    patch: AgentRunStatePatchV2,
) -> bool:
    scalar_fields = (
        "lifecycle",
        "route_plan_ref",
        "context_packet_ref",
        "pending_route_state_ref",
        "execution_plan_ref",
        "scope_grant_ref",
        "knowledge_base_snapshot_ref",
        "evidence_bundle_ref",
        "delta_requirement_ref",
        "analysis_input_ref",
        "analysis_output_ref",
        "delivery_plan_ref",
        "answer_view_ref",
        "persisted_delivery_ref",
        "emission_ref",
        "budget_state",
        "control_state",
        "next_action",
    )
    if any(
        (value := getattr(patch, field)) is not None and value != getattr(state, field)
        for field in scalar_fields
    ):
        return True
    if patch.append_execution_batch_refs or patch.append_safe_errors:
        return True
    return any(code not in state.reason_codes for code in patch.append_reason_codes)


def _assert_node_owns_patch(patch: AgentRunStatePatchV2) -> None:
    ownership = {
        "query_routing": {
            "context_packet_ref",
            "route_plan_ref",
            "pending_route_state_ref",
            "scope_grant_ref",
        },
        "execution": {
            "execution_plan_ref",
            "knowledge_base_snapshot_ref",
            "append_execution_batch_refs",
            "budget_state",
            "control_state",
        },
        "evidence": {
            "evidence_bundle_ref",
            "delta_requirement_ref",
            "analysis_input_ref",
        },
        "analysis": {"analysis_output_ref", "delta_requirement_ref"},
        "delivery": {"delivery_plan_ref", "answer_view_ref"},
        "persist_delivery": {"persisted_delivery_ref"},
        "emit_delivery": {"emission_ref"},
        "orchestrator": {"control_state"},
    }[patch.source_node]
    written = {
        field
        for field in (
            "route_plan_ref",
            "context_packet_ref",
            "pending_route_state_ref",
            "execution_plan_ref",
            "scope_grant_ref",
            "knowledge_base_snapshot_ref",
            "append_execution_batch_refs",
            "evidence_bundle_ref",
            "delta_requirement_ref",
            "analysis_input_ref",
            "analysis_output_ref",
            "delivery_plan_ref",
            "answer_view_ref",
            "persisted_delivery_ref",
            "emission_ref",
            "budget_state",
            "control_state",
        )
        if (
            bool(getattr(patch, field))
            if field == "append_execution_batch_refs"
            else getattr(patch, field) is not None
        )
    }
    forbidden = sorted(written - ownership)
    if forbidden:
        raise ValueError(f"{patch.source_node} does not own patch fields: {','.join(forbidden)}")
    if patch.source_node != "orchestrator" and any(
        error.source_node != patch.source_node for error in patch.append_safe_errors
    ):
        raise ValueError("node cannot append a safe error owned by another layer")
