"""Framework-neutral orchestration boundary for one scope-bound AgentRun."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from pydantic import Field

from app.application.agent_tools import ToolExecutionContext, ToolExecutionContextV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr


class ExecutionRunOptions(ContractModel):
    """Control-only options; no customer payload or provider-specific state."""

    idempotency_key: NonEmptyStr
    expected_plan_revision: int = Field(ge=1)
    execution_round: int = Field(default=1, ge=1)
    superstep: int = Field(default=0, ge=0)


@runtime_checkable
class OrchestrationRuntime(Protocol):
    """V1 runtime protocol retained unchanged for structural compatibility."""

    runtime_id: str

    async def execute(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContext,
        options: ExecutionRunOptions,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatch: ...

    def release(self, agent_run_id: str) -> None:
        """Release request-scoped replay material after the AgentRun terminates."""


@runtime_checkable
class OrchestrationRuntimeV2(OrchestrationRuntime, Protocol):
    """Additive native-V2 protocol implemented by the current runtime."""

    async def execute_v2(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContextV2,
        options: ExecutionRunOptions,
        node_inputs: Mapping[str, ContractModel],
        runtime_lineage_ref: RuntimeLineageRefV1,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatchV2: ...
