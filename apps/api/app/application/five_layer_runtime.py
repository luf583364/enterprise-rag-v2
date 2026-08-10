"""Framework-neutral macro orchestration ports for one five-layer AgentRun."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import Field

from app.application.artifact_resolver import ArtifactResolver
from app.domain.agent_run.execution_result import RuntimeRef
from app.domain.agent_run.state_v2 import (
    AgentRunNodeIdV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class FiveLayerRunOptions(ContractModel):
    """Control-only invocation options; ``thread_id`` is always one AgentRun."""

    thread_id: ContractId
    max_transitions: int = Field(default=32, ge=1, le=128)


@runtime_checkable
class FiveLayerNode(Protocol):
    node_id: AgentRunNodeIdV2

    async def run(
        self,
        state: AgentRunStateV2,
        artifacts: ArtifactResolver,
    ) -> AgentRunStatePatchV2: ...


@runtime_checkable
class FiveLayerRuntime(Protocol):
    runtime_id: str

    async def run(
        self,
        state: AgentRunStateV2,
        options: FiveLayerRunOptions,
    ) -> AgentRunStateV2: ...

    def release(
        self,
        agent_run_id: str,
        *,
        runtime_ref: RuntimeRef,
    ) -> None:
        """Release request-scoped full artifacts after the run terminates."""
