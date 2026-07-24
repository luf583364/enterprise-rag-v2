"""Framework-neutral orchestration boundary for one scope-bound AgentRun."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import Field

from app.application.agent_tools import ToolExecutionContext
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr


class ExecutionRunOptions(ContractModel):
    """Control-only options; no customer payload or provider-specific state."""

    idempotency_key: NonEmptyStr
    expected_plan_revision: int = Field(ge=1)
    execution_round: int = Field(default=1, ge=1)
    superstep: int = Field(default=0, ge=0)


@runtime_checkable
class OrchestrationRuntime(Protocol):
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
