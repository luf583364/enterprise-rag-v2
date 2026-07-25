"""Safe, framework-neutral AgentRun control state and monotonic patches."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

AGENT_RUN_STATE_SCHEMA_VERSION = "agent-run-state.v1"
AGENT_RUN_STATE_PATCH_SCHEMA_VERSION = "agent-run-state-patch.v1"
AgentRunLifecycle = Literal[
    "created",
    "plan_validated",
    "executing",
    "execution_partial",
    "execution_completed",
    "evidence_processing",
    "evidence_ready",
    "delta_required",
    "stopped_with_limitations",
    "refused",
    "cancelled",
    "failed",
    "ready_for_analysis",
]

_TERMINAL_LIFECYCLES = {
    "stopped_with_limitations",
    "refused",
    "cancelled",
    "failed",
    "ready_for_analysis",
}
_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "created": {"plan_validated", "refused", "cancelled", "failed"},
    "plan_validated": {"executing", "refused", "cancelled", "failed"},
    "executing": {
        "execution_partial",
        "execution_completed",
        "refused",
        "cancelled",
        "failed",
    },
    "execution_partial": {
        "executing",
        "execution_completed",
        "evidence_processing",
        "stopped_with_limitations",
        "refused",
        "cancelled",
        "failed",
    },
    "execution_completed": {"evidence_processing", "cancelled", "failed"},
    "evidence_processing": {
        "evidence_ready",
        "delta_required",
        "stopped_with_limitations",
        "refused",
        "cancelled",
        "failed",
    },
    "evidence_ready": {
        "ready_for_analysis",
        "delta_required",
        "stopped_with_limitations",
        "refused",
        "cancelled",
        "failed",
    },
    "delta_required": {
        "executing",
        "stopped_with_limitations",
        "refused",
        "cancelled",
        "failed",
    },
}


class AppliedPatchRef(ContractModel):
    idempotency_key: NonEmptyStr
    patch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    applied_revision: int = Field(ge=2)


class ExecutionBudgetState(ContractModel):
    max_calls: int = Field(ge=0)
    used_calls: int = Field(ge=0)
    max_elapsed_ms: int = Field(ge=1)
    elapsed_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _usage_is_bounded(self) -> "ExecutionBudgetState":
        if self.used_calls > self.max_calls:
            raise ValueError("used_calls cannot exceed max_calls")
        if self.elapsed_ms > self.max_elapsed_ms:
            raise ValueError("elapsed_ms cannot exceed max_elapsed_ms")
        return self


class AgentRunControlState(ContractModel):
    execution_round: int = Field(default=1, ge=1)
    superstep: int = Field(default=0, ge=0)
    cancellation_requested: bool = False
    terminal_reason_code: NonEmptyStr | None = None
    applied_patch_refs: tuple[AppliedPatchRef, ...] = Field(default_factory=tuple, max_length=128)

    @model_validator(mode="after")
    def _patch_keys_are_unique(self) -> "AgentRunControlState":
        keys = [item.idempotency_key for item in self.applied_patch_refs]
        if len(keys) != len(set(keys)):
            raise ValueError("applied patch idempotency keys must be unique")
        if self.terminal_reason_code is not None and not self.cancellation_requested:
            raise ValueError("terminal reason requires cancellation_requested")
        return self


class NextAction(ContractModel):
    action: Literal[
        "execute_ready_nodes",
        "seal_execution_batch",
        "process_evidence",
        "request_bounded_delta",
        "continue_to_analysis",
        "continue_to_analysis_limited",
        "stop_with_limitations",
        "refuse",
        "cancel",
        "fail",
    ]
    reason_code: NonEmptyStr
    target_ref: ContractId | None = None


class AgentRunState(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_SCHEMA_VERSION] = AGENT_RUN_STATE_SCHEMA_VERSION
    state_id: ContractId
    agent_run_id: ContractId
    revision: int = Field(ge=1)
    parent_revision_ref: ArtifactRef | None = None
    lifecycle: AgentRunLifecycle
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    execution_batch_refs: tuple[ArtifactRef, ...] = Field(default_factory=tuple, max_length=64)
    evidence_bundle_ref: ArtifactRef | None = None
    checkpoint_ref: ContractId | None = None
    budget_state: ExecutionBudgetState
    control_state: AgentRunControlState = Field(default_factory=AgentRunControlState)
    next_action: NextAction
    error_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("state timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_consistent(self) -> "AgentRunState":
        if self.agent_run_id != self.request_ref.agent_run_id:
            raise ValueError("state agent_run_id must match request_ref")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if (self.revision == 1) != (self.parent_revision_ref is None):
            raise ValueError("only revision 1 may omit parent_revision_ref")
        if self.parent_revision_ref is not None:
            if self.parent_revision_ref.artifact_id != self.state_id:
                raise ValueError("parent revision must reference the same state_id")
            if self.parent_revision_ref.revision != self.revision - 1:
                raise ValueError("parent revision must be immediately previous")
        if self.lifecycle in {"failed", "refused"} and not self.error_refs:
            raise ValueError("failed or refused state requires an error ref")
        if self.lifecycle == "cancelled" and (
            not self.control_state.cancellation_requested
            or self.control_state.terminal_reason_code is None
        ):
            raise ValueError("cancelled state requires a recorded cancellation reason")
        if self.lifecycle in {"execution_partial", "execution_completed"} and not (
            self.execution_batch_refs
        ):
            raise ValueError("execution terminal lifecycle requires an execution batch")
        if (
            self.lifecycle
            in {
                "evidence_ready",
                "delta_required",
                "stopped_with_limitations",
                "ready_for_analysis",
            }
            and self.evidence_bundle_ref is None
        ):
            raise ValueError("evidence decision lifecycle requires an evidence bundle")
        terminal_action = {
            "ready_for_analysis": {"continue_to_analysis"},
            "stopped_with_limitations": {
                "continue_to_analysis_limited",
                "stop_with_limitations",
            },
            "refused": {"refuse"},
            "cancelled": {"cancel"},
            "failed": {"fail"},
        }.get(self.lifecycle)
        if terminal_action is not None and self.next_action.action not in terminal_action:
            raise ValueError("terminal lifecycle does not match next action")
        if self.lifecycle not in _TERMINAL_LIFECYCLES and self.control_state.terminal_reason_code:
            raise ValueError("non-terminal state cannot carry terminal reason")
        _assert_unique_artifacts(self.execution_batch_refs, "execution batch")
        if len(self.error_refs) != len(set(self.error_refs)):
            raise ValueError("error refs must be unique")
        return self

    @property
    def state_hash(self) -> str:
        return canonical_sha256(self)


class AgentRunStatePatch(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_PATCH_SCHEMA_VERSION] = (
        AGENT_RUN_STATE_PATCH_SCHEMA_VERSION
    )
    agent_run_id: ContractId
    expected_revision: int = Field(ge=1)
    source_node: ContractId
    idempotency_key: NonEmptyStr
    lifecycle: AgentRunLifecycle | None = None
    append_execution_batch_refs: tuple[ArtifactRef, ...] = Field(
        default_factory=tuple, max_length=64
    )
    evidence_bundle_ref: ArtifactRef | None = None
    checkpoint_ref: ContractId | None = None
    budget_state: ExecutionBudgetState | None = None
    control_state: AgentRunControlState | None = None
    next_action: NextAction | None = None
    append_error_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def _updated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("patch updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _patch_has_a_change(self) -> "AgentRunStatePatch":
        changes = (
            self.lifecycle is not None,
            bool(self.append_execution_batch_refs),
            self.evidence_bundle_ref is not None,
            self.checkpoint_ref is not None,
            self.budget_state is not None,
            self.control_state is not None,
            self.next_action is not None,
            bool(self.append_error_refs),
        )
        if not any(changes):
            raise ValueError("state patch must contain at least one change")
        _assert_unique_artifacts(self.append_execution_batch_refs, "patch execution batch")
        if len(self.append_error_refs) != len(set(self.append_error_refs)):
            raise ValueError("patch error refs must be unique")
        return self

    @property
    def patch_hash(self) -> str:
        return canonical_sha256(self)


def apply_state_patch(state: AgentRunState, patch: AgentRunStatePatch) -> AgentRunState:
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
    if (
        patch.evidence_bundle_ref is not None
        and state.evidence_bundle_ref is not None
        and state.evidence_bundle_ref != patch.evidence_bundle_ref
    ):
        raise ValueError("evidence bundle ref cannot be overwritten")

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
    appended_batches = (*state.execution_batch_refs, *patch.append_execution_batch_refs)
    _assert_unique_artifacts(appended_batches, "execution batch")
    error_refs = (*state.error_refs, *patch.append_error_refs)
    if len(error_refs) != len(set(error_refs)):
        raise ValueError("error refs cannot be appended twice")

    update: dict[str, object] = {
        "revision": next_revision,
        "parent_revision_ref": ArtifactRef(
            artifact_id=state.state_id,
            revision=state.revision,
            artifact_hash=state.state_hash,
        ),
        "updated_at": patch.updated_at,
        "control_state": control,
        "execution_batch_refs": appended_batches,
        "error_refs": error_refs,
    }
    for field in (
        "lifecycle",
        "evidence_bundle_ref",
        "checkpoint_ref",
        "budget_state",
        "next_action",
    ):
        value = getattr(patch, field)
        if value is not None:
            update[field] = value
    return AgentRunState.model_validate({**state.model_dump(), **update})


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
    current: AgentRunControlState,
    proposed: AgentRunControlState,
) -> None:
    if proposed.applied_patch_refs != current.applied_patch_refs:
        raise ValueError("patch cannot rewrite applied patch history")
    if proposed.execution_round < current.execution_round:
        raise ValueError("patch cannot decrease execution_round")
    if (
        proposed.execution_round == current.execution_round
        and proposed.superstep < current.superstep
    ):
        raise ValueError("patch cannot decrease superstep")
    if current.cancellation_requested and not proposed.cancellation_requested:
        raise ValueError("patch cannot clear cancellation request")


def _assert_unique_artifacts(refs: tuple[ArtifactRef, ...], label: str) -> None:
    identities = [(item.artifact_id, item.revision) for item in refs]
    if len(identities) != len(set(identities)):
        raise ValueError(f"{label} refs must be unique")
