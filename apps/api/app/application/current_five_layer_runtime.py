"""Deterministic service implementation of the five-layer macro runtime."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from app.application.artifact_resolver import ArtifactResolver
from app.application.five_layer_runtime import FiveLayerNode, FiveLayerRunOptions
from app.domain.agent_run.execution_result import RuntimeRef
from app.domain.agent_run.state_v2 import (
    AgentRunNodeIdV2,
    AgentRunStateV2,
    apply_state_patch_v2,
)

_TERMINAL_LIFECYCLES = {
    "completed",
    "clarification_required",
    "refused",
    "cancelled",
    "failed",
}
_ACTION_TO_NODE: dict[str, AgentRunNodeIdV2] = {
    "route_request": "query_routing",
    "execute_plan": "execution",
    "request_bounded_delta": "execution",
    "process_evidence": "evidence",
    "run_analysis": "analysis",
    "run_analysis_limited": "analysis",
    "plan_delivery": "delivery",
    "plan_delivery_limited": "delivery",
    "persist_delivery": "persist_delivery",
    "emit_delivery": "emit_delivery",
}


class FiveLayerRuntimeError(RuntimeError):
    pass


class FiveLayerTransitionLimitExceeded(FiveLayerRuntimeError):
    pass


class FiveLayerScopeExpired(FiveLayerRuntimeError):
    pass


class FiveLayerCancellationRequested(FiveLayerRuntimeError):
    pass


class CurrentFiveLayerRuntime:
    """Dispatch explicit layer nodes from safe state without owning tool DAGs."""

    runtime_id = "current-five-layer-runtime.v1"

    def __init__(
        self,
        *,
        nodes: Iterable[FiveLayerNode],
        artifacts: ArtifactResolver,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        values = tuple(nodes)
        by_id = {node.node_id: node for node in values}
        if len(by_id) != len(values):
            raise ValueError("five-layer node ids must be unique")
        self._nodes = by_id
        self._artifacts = artifacts
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run(
        self,
        state: AgentRunStateV2,
        options: FiveLayerRunOptions,
    ) -> AgentRunStateV2:
        if options.thread_id != state.agent_run_id:
            raise FiveLayerRuntimeError("thread_id must equal agent_run_id")
        current = state
        for _ in range(options.max_transitions):
            if current.lifecycle in _TERMINAL_LIFECYCLES:
                return current
            if current.control_state.cancellation_requested:
                raise FiveLayerCancellationRequested(
                    "AgentRun cancellation was requested before layer execution"
                )
            node_id = _ACTION_TO_NODE.get(current.next_action.action)
            if node_id is None:
                raise FiveLayerRuntimeError(f"no node owns action {current.next_action.action}")
            node = self._nodes.get(node_id)
            if node is None:
                raise FiveLayerRuntimeError(f"required node is not registered: {node_id}")
            if node_id != "query_routing":
                self._require_active_scope(current)
            patch = await node.run(current, self._artifacts)
            if patch.source_node != node_id:
                raise FiveLayerRuntimeError("node returned a patch owned by another layer")
            current = apply_state_patch_v2(current, patch)
        if current.lifecycle in _TERMINAL_LIFECYCLES:
            return current
        raise FiveLayerTransitionLimitExceeded(
            f"five-layer run exceeded {options.max_transitions} transitions"
        )

    def release(
        self,
        agent_run_id: str,
        *,
        runtime_ref: RuntimeRef,
    ) -> None:
        self._artifacts.release(agent_run_id, runtime_ref=runtime_ref)

    def _require_active_scope(self, state: AgentRunStateV2) -> None:
        grant = state.scope_grant_ref
        now = self._now()
        if grant is None or not grant.issued_at <= now < grant.expires_at:
            raise FiveLayerScopeExpired("ScopeGrant expired before layer execution")

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("five-layer runtime clock must be timezone-aware")
        return value
