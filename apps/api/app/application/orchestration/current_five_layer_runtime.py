"""Deterministic service implementation of the five-layer macro runtime."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Generic, Protocol, TypeVar

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactResolver,
    ArtifactResolverV3,
)
from app.application.orchestration.five_layer_runtime import (
    FiveLayerNode,
    FiveLayerNodeV3,
    FiveLayerNodeV4,
    FiveLayerRunControlV3,
    FiveLayerRunOptions,
    is_owner_run_cancellation_reason,
)
from app.application.execution.execution_progress import observe_phase
from app.domain.observability.sink import observe_stage
from app.domain.observability.operation_result_projection import stage_result, state_artifact_refs
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.agent_run.state_machine_v2 import AGENT_RUN_TERMINAL_LIFECYCLES_V2
from app.domain.agent_run.state_v2 import (
    AgentRunControlStateV2,
    AgentRunNextActionV2,
    AgentRunNodeIdV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
    apply_state_patch_v2,
)
from app.domain.agent_run.state_v3 import (
    AgentRunStatePatchV3,
    AgentRunStateV3,
    apply_state_patch_v3,
)
from app.domain.agent_run.state_v4 import (
    AgentRunStatePatchV4,
    AgentRunStateV4,
    apply_state_patch_v4,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1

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


class FiveLayerRuntimeV3NotConfigured(FiveLayerRuntimeError):
    pass


class FiveLayerRuntimeV3RoutingNotClosed(FiveLayerRuntimeError):
    pass


class FiveLayerRuntimeV4NotConfigured(FiveLayerRuntimeError):
    pass


class _DispatchState(Protocol):
    agent_run_id: str
    request_ref: RequestRef
    lifecycle: str
    control_state: AgentRunControlStateV2
    next_action: AgentRunNextActionV2
    scope_grant_ref: ScopeGrantRef | None


class _DispatchPatch(Protocol):
    source_node: AgentRunNodeIdV2
    lifecycle: str | None


StateT = TypeVar("StateT", bound=_DispatchState)
PatchT = TypeVar("PatchT", bound=_DispatchPatch)


class _DispatchMode(Protocol, Generic[StateT, PatchT]):
    cancellation: ExecutionCancellation | None

    def has_node(self, node_id: AgentRunNodeIdV2) -> bool: ...

    async def invoke(self, node_id: AgentRunNodeIdV2, state: StateT) -> PatchT: ...

    def apply(self, state: StateT, patch: PatchT) -> StateT: ...


@dataclass(frozen=True)
class _V2DispatchMode:
    nodes: Mapping[AgentRunNodeIdV2, FiveLayerNode]
    artifacts: ArtifactResolver
    cancellation: None = None

    def has_node(self, node_id: AgentRunNodeIdV2) -> bool:
        return node_id in self.nodes

    async def invoke(
        self,
        node_id: AgentRunNodeIdV2,
        state: AgentRunStateV2,
    ) -> AgentRunStatePatchV2:
        return await self.nodes[node_id].run(state, self.artifacts)

    @staticmethod
    def apply(
        state: AgentRunStateV2,
        patch: AgentRunStatePatchV2,
    ) -> AgentRunStateV2:
        return apply_state_patch_v2(state, patch)


@dataclass(frozen=True)
class _V3DispatchMode:
    nodes: Mapping[AgentRunNodeIdV2, FiveLayerNodeV3]
    artifacts: ArtifactResolverV3
    cancellation: ExecutionCancellation

    def has_node(self, node_id: AgentRunNodeIdV2) -> bool:
        return node_id in self.nodes

    async def invoke(
        self,
        node_id: AgentRunNodeIdV2,
        state: AgentRunStateV3,
    ) -> AgentRunStatePatchV3:
        if node_id == "query_routing":
            raise FiveLayerRuntimeV3RoutingNotClosed(
                "V3 Artifact access requires an authorized post-Routing state"
            )
        grant = state.scope_grant_ref
        if grant is None:
            raise FiveLayerScopeExpired("ScopeGrant is required before V3 Artifact access")
        bound = self.artifacts.bind_v3(
            ArtifactAccessContextV3(
                request_ref=state.request_ref,
                scope_grant_ref=grant,
                runtime_lineage_ref=state.runtime_lineage_ref,
                stage=node_id,
            )
        )
        return await self.nodes[node_id].run(
            state,
            bound,
            cancellation=self.cancellation,
        )

    @staticmethod
    def apply(
        state: AgentRunStateV3,
        patch: AgentRunStatePatchV3,
    ) -> AgentRunStateV3:
        return apply_state_patch_v3(state, patch)


@dataclass(frozen=True)
class _V4DispatchMode:
    nodes: Mapping[AgentRunNodeIdV2, FiveLayerNodeV4]
    artifacts: ArtifactResolverV3
    cancellation: ExecutionCancellation

    def has_node(self, node_id: AgentRunNodeIdV2) -> bool:
        return node_id in self.nodes

    async def invoke(
        self,
        node_id: AgentRunNodeIdV2,
        state: AgentRunStateV4,
    ) -> AgentRunStatePatchV4:
        if node_id == "query_routing":
            raise FiveLayerRuntimeV3RoutingNotClosed(
                "V4 Artifact access requires an authorized post-Routing state"
            )
        grant = state.scope_grant_ref
        if grant is None:
            raise FiveLayerScopeExpired("ScopeGrant is required before V4 Artifact access")
        bound = self.artifacts.bind_v3(
            ArtifactAccessContextV3(
                request_ref=state.request_ref,
                scope_grant_ref=grant,
                runtime_lineage_ref=state.runtime_lineage_ref,
                stage=node_id,
            )
        )
        return await self.nodes[node_id].run(
            state,
            bound,
            cancellation=self.cancellation,
        )

    @staticmethod
    def apply(
        state: AgentRunStateV4,
        patch: AgentRunStatePatchV4,
    ) -> AgentRunStateV4:
        return apply_state_patch_v4(state, patch)


class CurrentFiveLayerRuntime:
    """Dispatch explicit layer nodes from safe state without owning tool DAGs."""

    runtime_id = "current-five-layer-runtime.v1"

    def __init__(
        self,
        *,
        nodes: Iterable[FiveLayerNode],
        artifacts: ArtifactResolver,
        nodes_v3: Iterable[FiveLayerNodeV3] = (),
        artifacts_v3: ArtifactResolverV3 | None = None,
        nodes_v4: Iterable[FiveLayerNodeV4] = (),
        artifacts_v4: ArtifactResolverV3 | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        values = tuple(nodes)
        by_id = {node.node_id: node for node in values}
        if len(by_id) != len(values):
            raise ValueError("five-layer node ids must be unique")
        values_v3 = tuple(nodes_v3)
        by_id_v3 = {node.node_id: node for node in values_v3}
        if len(by_id_v3) != len(values_v3):
            raise ValueError("V3 five-layer node ids must be unique")
        if bool(values_v3) != (artifacts_v3 is not None):
            raise ValueError("V3 nodes and Artifact Resolver must be configured together")
        values_v4 = tuple(nodes_v4)
        by_id_v4 = {node.node_id: node for node in values_v4}
        if len(by_id_v4) != len(values_v4):
            raise ValueError("V4 five-layer node ids must be unique")
        if bool(values_v4) != (artifacts_v4 is not None):
            raise ValueError("V4 nodes and Artifact Resolver must be configured together")
        self._nodes = by_id
        self._artifacts = artifacts
        self._nodes_v3 = by_id_v3
        self._artifacts_v3 = artifacts_v3
        self._nodes_v4 = by_id_v4
        self._artifacts_v4 = artifacts_v4
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run(
        self,
        state: AgentRunStateV2,
        options: FiveLayerRunOptions,
    ) -> AgentRunStateV2:
        return await self._dispatch(
            state,
            options,
            _V2DispatchMode(nodes=self._nodes, artifacts=self._artifacts),
        )

    async def run_v3(
        self,
        state: AgentRunStateV3,
        options: FiveLayerRunOptions,
        *,
        control: FiveLayerRunControlV3,
    ) -> AgentRunStateV3:
        artifacts = self._artifacts_v3
        if artifacts is None or not self._nodes_v3:
            raise FiveLayerRuntimeV3NotConfigured("V3 five-layer runtime is not configured")
        if control.agent_run_id != state.agent_run_id:
            raise FiveLayerRuntimeError("V3 run control must match agent_run_id")
        return await self._dispatch(
            state,
            options,
            _V3DispatchMode(
                nodes=self._nodes_v3,
                artifacts=artifacts,
                cancellation=control.cancellation,
            ),
        )

    async def run_v4(
        self,
        state: AgentRunStateV4,
        options: FiveLayerRunOptions,
        *,
        control: FiveLayerRunControlV3,
    ) -> AgentRunStateV4:
        artifacts = self._artifacts_v4
        if artifacts is None or not self._nodes_v4:
            raise FiveLayerRuntimeV4NotConfigured("V4 five-layer runtime is not configured")
        if control.agent_run_id != state.agent_run_id:
            raise FiveLayerRuntimeError("V4 run control must match agent_run_id")
        return await self._dispatch(
            state,
            options,
            _V4DispatchMode(
                nodes=self._nodes_v4,
                artifacts=artifacts,
                cancellation=control.cancellation,
            ),
        )

    def release(
        self,
        agent_run_id: str,
        *,
        runtime_ref: RuntimeRef,
    ) -> None:
        self._artifacts.release(agent_run_id, runtime_ref=runtime_ref)

    def release_v3(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        artifacts = self._artifacts_v3
        if artifacts is None or not self._nodes_v3:
            raise FiveLayerRuntimeV3NotConfigured("V3 five-layer runtime is not configured")
        artifacts.release_v3(
            agent_run_id,
            runtime_lineage_ref=runtime_lineage_ref,
        )

    def release_v4(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        artifacts = self._artifacts_v4
        if artifacts is None or not self._nodes_v4:
            raise FiveLayerRuntimeV4NotConfigured("V4 five-layer runtime is not configured")
        artifacts.release_v3(
            agent_run_id,
            runtime_lineage_ref=runtime_lineage_ref,
        )

    async def _dispatch(
        self,
        state: StateT,
        options: FiveLayerRunOptions,
        mode: _DispatchMode[StateT, PatchT],
    ) -> StateT:
        if options.thread_id != state.agent_run_id:
            raise FiveLayerRuntimeError("thread_id must equal agent_run_id")
        current = state
        for _ in range(options.max_transitions):
            node_id = self._next_node(current, options, mode)
            if node_id is None:
                return current
            current = await self._step(current, node_id, mode)
        if current.lifecycle in AGENT_RUN_TERMINAL_LIFECYCLES_V2:
            return current
        if current.next_action.action == options.stop_before_action:
            return current
        raise FiveLayerTransitionLimitExceeded(
            f"five-layer run exceeded {options.max_transitions} transitions"
        )

    def _next_node(
        self,
        state: StateT,
        options: FiveLayerRunOptions,
        mode: _DispatchMode[StateT, PatchT],
    ) -> AgentRunNodeIdV2 | None:
        """Shared transition gate for macro adapters; it performs no layer work."""
        if state.lifecycle in AGENT_RUN_TERMINAL_LIFECYCLES_V2:
            return None
        if state.next_action.action == options.stop_before_action:
            return None
        self._raise_if_cancelled(state, mode.cancellation)
        node_id = _ACTION_TO_NODE.get(state.next_action.action)
        if node_id is None:
            raise FiveLayerRuntimeError(f"no node owns action {state.next_action.action}")
        if not mode.has_node(node_id):
            raise FiveLayerRuntimeError(f"required node is not registered: {node_id}")
        if node_id != "query_routing":
            self._require_active_scope(state)
        return node_id

    async def _step(
        self,
        state: StateT,
        node_id: AgentRunNodeIdV2,
        mode: _DispatchMode[StateT, PatchT],
    ) -> StateT:
        """Invoke one owning layer and apply the existing versioned patch validator."""
        self._raise_if_cancelled(state, mode.cancellation)
        if node_id != "query_routing":
            self._require_active_scope(state)
        if node_id in {"execution", "evidence", "analysis", "delivery"}:
            observe_phase(state.request_ref.request_id, node_id)
        layer = "delivery" if node_id in {"persist_delivery", "emit_delivery"} else node_id
        with observe_stage(f"operation.{layer}") as attributes:
            patch = await mode.invoke(node_id, state)
            if mode.cancellation is not None and is_owner_run_cancellation_reason(
                mode.cancellation.reason_code
            ):
                if patch.lifecycle != "cancelled":
                    raise FiveLayerCancellationRequested(
                        "AgentRun was cancelled during layer execution"
                    )
            if patch.source_node != node_id:
                raise FiveLayerRuntimeError("node returned a patch owned by another layer")
            updated = mode.apply(state, patch)
            lifecycle = updated.lifecycle
            attributes["run_lifecycle"] = lifecycle
            outcome = {
                "route_ready": "ready",
                "execution_ready": "ready",
                "evidence_ready": "ready",
                "analysis_ready": "ready",
                "delivery_ready": "ready",
                "persisted": "ready",
                "completed": "ready",
                "refused": "refused",
                "failed": "failed",
                "cancelled": "cancelled",
                "evidence_ready_limited": "partial",
                "analysis_ready_limited": "partial",
                "delivery_ready_degraded": "partial",
                "delta_required": "partial",
                "clarification_required": "partial",
            }.get(lifecycle)
            if outcome is not None:
                stage = stage_result(layer, outcome)
                stage = stage.model_copy(
                    update={
                        "artifact_refs": state_artifact_refs(updated, layer),
                        "reason_codes": tuple(
                            dict.fromkeys((*stage.reason_codes, *updated.reason_codes))
                        )[:64],
                    }
                )
                if lifecycle == "clarification_required":
                    stage = stage.model_copy(update={"status": "clarification_required"})
                attributes["operation_stage"] = stage.model_dump_json()
            return updated

    @staticmethod
    def _raise_if_cancelled(
        state: _DispatchState,
        cancellation: ExecutionCancellation | None,
    ) -> None:
        if state.control_state.cancellation_requested and is_owner_run_cancellation_reason(
            state.control_state.cancellation_reason_code
        ):
            if cancellation is not None:
                cancellation.cancel(
                    state.control_state.cancellation_reason_code or "EXECUTION_CANCELLED"
                )
            raise FiveLayerCancellationRequested(
                "AgentRun cancellation was requested before layer execution"
            )
        if cancellation is not None and is_owner_run_cancellation_reason(cancellation.reason_code):
            raise FiveLayerCancellationRequested(
                "AgentRun cancellation was requested before layer execution"
            )

    def _require_active_scope(self, state: _DispatchState) -> None:
        grant = state.scope_grant_ref
        now = self._now()
        if grant is None or not grant.issued_at <= now < grant.expires_at:
            raise FiveLayerScopeExpired("ScopeGrant expired before layer execution")

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("five-layer runtime clock must be timezone-aware")
        return value
