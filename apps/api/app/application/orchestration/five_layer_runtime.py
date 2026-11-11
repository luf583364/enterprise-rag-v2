"""Framework-neutral macro orchestration ports for one five-layer AgentRun."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal, Protocol, runtime_checkable

from pydantic import Field, TypeAdapter

from app.application.orchestration.artifact_resolver import (
    ArtifactResolver,
    BoundArtifactResolverV3,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_result import RuntimeRef
from app.domain.agent_run.state_v2 import (
    AgentRunNodeIdV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
)
from app.domain.agent_run.state_v3 import AgentRunStatePatchV3, AgentRunStateV3
from app.domain.agent_run.state_v4 import AgentRunStatePatchV4, AgentRunStateV4
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel

_CONTRACT_ID_ADAPTER = TypeAdapter(ContractId)
OWNER_RUN_CANCELLATION_REASON_CODES: Final[frozenset[str]] = frozenset(
    {
        "EXECUTION_CANCELLED",
        "OWNER_CANCELLED",
        "USER_CANCELLED",
    }
)


def is_owner_run_cancellation_reason(reason_code: str | None) -> bool:
    """Distinguish macro-run cancellation from tool-local terminal signals."""

    return reason_code in OWNER_RUN_CANCELLATION_REASON_CODES


class FiveLayerRunOptions(ContractModel):
    """Control-only invocation options; ``thread_id`` is always one AgentRun."""

    thread_id: ContractId
    max_transitions: int = Field(default=32, ge=1, le=128)
    stop_before_action: Literal["persist_delivery"] | None = None


@dataclass(frozen=True, slots=True)
class FiveLayerRunControlV3:
    """Request-local cooperative control that never enters a checkpoint."""

    agent_run_id: str
    cancellation: ExecutionCancellation

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "agent_run_id",
            _CONTRACT_ID_ADAPTER.validate_python(self.agent_run_id),
        )


@runtime_checkable
class FiveLayerNode(Protocol):
    node_id: AgentRunNodeIdV2

    async def run(
        self,
        state: AgentRunStateV2,
        artifacts: ArtifactResolver,
    ) -> AgentRunStatePatchV2: ...


@runtime_checkable
class FiveLayerNodeV3(Protocol):
    node_id: AgentRunNodeIdV2

    async def run(
        self,
        state: AgentRunStateV3,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV3: ...


@runtime_checkable
class FiveLayerNodeV4(Protocol):
    node_id: AgentRunNodeIdV2

    async def run(
        self,
        state: AgentRunStateV4,
        artifacts: BoundArtifactResolverV3,
        *,
        cancellation: ExecutionCancellation,
    ) -> AgentRunStatePatchV4: ...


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


@runtime_checkable
class FiveLayerRuntimeV3(FiveLayerRuntime, Protocol):
    async def run_v3(
        self,
        state: AgentRunStateV3,
        options: FiveLayerRunOptions,
        *,
        control: FiveLayerRunControlV3,
    ) -> AgentRunStateV3: ...

    def release_v3(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        """Release only the exact V3 runtime-lineage closure."""


@runtime_checkable
class FiveLayerRuntimeV4(FiveLayerRuntimeV3, Protocol):
    async def run_v4(
        self,
        state: AgentRunStateV4,
        options: FiveLayerRunOptions,
        *,
        control: FiveLayerRunControlV3,
    ) -> AgentRunStateV4: ...

    def release_v4(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        """Release only the exact V4 runtime-lineage closure."""
