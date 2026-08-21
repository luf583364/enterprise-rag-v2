"""Shared AgentRun V2 lifecycle and monotonic-control invariants.

This module is the single source of truth for rules that AgentRun State V2 and
State V3 intentionally share. Version-specific artifact schemas, ownership,
closure checks and bounded-Delta reducers remain in their owning contracts.
"""

from __future__ import annotations

from typing import Protocol

from app.domain.agent_run.state import AppliedPatchRef, ExecutionBudgetState

AGENT_RUN_TERMINAL_LIFECYCLES_V2 = frozenset(
    {"completed", "clarification_required", "refused", "cancelled", "failed"}
)

AGENT_RUN_ALLOWED_TRANSITIONS_V2: dict[str, frozenset[str]] = {
    "created": frozenset({"routing", "clarification_required", "refused", "cancelled", "failed"}),
    "routing": frozenset(
        {"route_ready", "clarification_required", "refused", "cancelled", "failed"}
    ),
    "route_ready": frozenset({"executing", "refused", "cancelled", "failed"}),
    "executing": frozenset({"execution_ready", "refused", "cancelled", "failed"}),
    "execution_ready": frozenset({"evidence_processing", "cancelled", "failed"}),
    "evidence_processing": frozenset(
        {
            "evidence_ready",
            "evidence_ready_limited",
            "delta_required",
            "refused",
            "cancelled",
            "failed",
        }
    ),
    "delta_required": frozenset(
        {"executing", "evidence_ready_limited", "refused", "cancelled", "failed"}
    ),
    "evidence_ready": frozenset({"analyzing", "cancelled", "failed"}),
    "evidence_ready_limited": frozenset({"analyzing", "cancelled", "failed"}),
    "analyzing": frozenset(
        {
            "analysis_ready",
            "analysis_ready_limited",
            "delta_required",
            "refused",
            "cancelled",
            "failed",
        }
    ),
    "analysis_ready": frozenset({"delivery_planning", "cancelled", "failed"}),
    "analysis_ready_limited": frozenset({"delivery_planning", "cancelled", "failed"}),
    "delivery_planning": frozenset(
        {"delivery_ready", "delivery_ready_degraded", "refused", "cancelled", "failed"}
    ),
    "delivery_ready": frozenset({"persisting", "cancelled", "failed"}),
    "delivery_ready_degraded": frozenset({"persisting", "cancelled", "failed"}),
    "persisting": frozenset({"persisted", "cancelled", "failed"}),
    "persisted": frozenset({"emitting", "cancelled", "failed"}),
    "emitting": frozenset({"completed", "cancelled", "failed"}),
}

AGENT_RUN_EXPECTED_ACTIONS_V2: dict[str, frozenset[str]] = {
    "created": frozenset({"route_request"}),
    "routing": frozenset({"route_request"}),
    "route_ready": frozenset({"execute_plan"}),
    "executing": frozenset({"execute_plan"}),
    "execution_ready": frozenset({"process_evidence"}),
    "evidence_processing": frozenset({"process_evidence"}),
    "delta_required": frozenset({"request_bounded_delta"}),
    "evidence_ready": frozenset({"run_analysis"}),
    "evidence_ready_limited": frozenset({"run_analysis_limited"}),
    "analyzing": frozenset({"run_analysis", "run_analysis_limited"}),
    "analysis_ready": frozenset({"plan_delivery"}),
    "analysis_ready_limited": frozenset({"plan_delivery_limited"}),
    "delivery_planning": frozenset({"plan_delivery", "plan_delivery_limited"}),
    "delivery_ready": frozenset({"persist_delivery"}),
    "delivery_ready_degraded": frozenset({"persist_delivery"}),
    "persisting": frozenset({"persist_delivery"}),
    "persisted": frozenset({"emit_delivery"}),
    "emitting": frozenset({"emit_delivery"}),
    "completed": frozenset({"complete"}),
    "clarification_required": frozenset({"request_clarification"}),
    "refused": frozenset({"refuse"}),
    "cancelled": frozenset({"cancel"}),
    "failed": frozenset({"fail"}),
}


class AgentRunControlStateV2Like(Protocol):
    """Structural input required by the shared monotonic-control guard."""

    execution_round: int
    superstep: int
    bounded_replans_used: int
    cancellation_requested: bool
    applied_patch_refs: tuple[AppliedPatchRef, ...]


def validate_agent_run_action_v2(lifecycle: str, action: str) -> None:
    if action not in AGENT_RUN_EXPECTED_ACTIONS_V2[lifecycle]:
        raise ValueError("lifecycle does not match next action")


def assert_agent_run_budget_not_expanded_v2(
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


def assert_agent_run_control_not_rewound_v2(
    current: AgentRunControlStateV2Like,
    proposed: AgentRunControlStateV2Like,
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


__all__ = [
    "AGENT_RUN_ALLOWED_TRANSITIONS_V2",
    "AGENT_RUN_EXPECTED_ACTIONS_V2",
    "AGENT_RUN_TERMINAL_LIFECYCLES_V2",
    "AgentRunControlStateV2Like",
    "assert_agent_run_budget_not_expanded_v2",
    "assert_agent_run_control_not_rewound_v2",
    "validate_agent_run_action_v2",
]
