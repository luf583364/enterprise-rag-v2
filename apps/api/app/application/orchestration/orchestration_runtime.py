"""Framework-neutral orchestration boundary for one scope-bound AgentRun."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from pydantic import Field

from app.application.execution.agent_tools import ToolExecutionContext, ToolExecutionContextV2
from app.application.execution.goal_execution_control import GoalExecutionControl
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_loop import ExecutionLoopBudgetPortV1
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.knowledge_supplement import (
    GoalKnowledgeSupplementBatchV1,
    KnowledgeSupplementRequestV1,
)
from app.domain.agent_run.goal_selection import (
    GoalExecutionSelectionBatchV1,
    GoalSelectionRequestV1,
    GoalSelectionResultV1,
    SelectionCoverageContextV1,
)
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
    GoalExecutionBatchV2,
)
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.domain.agent_run.knowledge_revision_full_text import GoalRevisionReadReceiptV1
from app.domain.evidence.subject_clarification import SubjectNameProposalV1
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)


@dataclass(frozen=True, slots=True)
class GoalExecutionOutcomeV1:
    """Execution output for the Evidence boundary, not an answer-facing DTO."""

    compilation: GoalExecutionPlanCompilationV1
    batch: (
        GoalExecutionBatchV1
        | GoalExecutionBatchV2
        | GoalExecutionSelectionBatchV1
        | GoalKnowledgeSupplementBatchV1
        | None
    )
    checkpoint_ref: str | None = None
    knowledge_scopes: tuple[GoalKnowledgeScopeV1, ...] = ()
    # Audited original proof for this request only; never serialize to Routing/SSE.
    continuation_checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2 | None = (
        None
    )
    admission_context: (
        GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6
        | None
    ) = None
    revision_read_receipts: tuple[GoalRevisionReadReceiptV1, ...] = ()
    subject_name_proposals: tuple[SubjectNameProposalV1, ...] = ()
    selection_context: SelectionCoverageContextV1 | None = None
    selection: GoalSelectionResultV1 | None = None


class GoalOrchestrationRuntime(Protocol):
    def release(self, agent_run_id: str) -> None: ...

    def compile_goal_handoff(
        self, handoff: MultiGoalRouteHandoffV1, *, max_calls: int, max_elapsed_ms: int
    ) -> GoalExecutionPlanCompilationV1: ...

    async def execute_goal_handoff(
        self,
        handoff: MultiGoalRouteHandoffV1,
        *,
        max_calls: int,
        max_elapsed_ms: int,
        cancellation: ExecutionCancellation | None = None,
        selection: GoalSelectionRequestV1 | None = None,
        dependency_results: tuple[GoalToolResultV1, ...] = (),
        selection_remaining_calls: int | None = None,
        selection_deadline: datetime | None = None,
        goal_control: GoalExecutionControl | None = None,
        supplement: KnowledgeSupplementRequestV1 | None = None,
    ) -> GoalExecutionOutcomeV1: ...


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
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        node_contexts: Mapping[str, ToolExecutionContextV2] | None = None,
    ) -> ExecutionResultBatchV2: ...
