"""Execution-local selection and receipts around the existing DAG scheduler."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.agent_run.budget import ExecutionBudgetSnapshot
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.goal_execution_result import GoalToolResultV1
from app.domain.agent_run.goal_membership import GoalMembershipReceiptV1
from app.domain.agent_run.planning import ToolName


GOAL_EXECUTION_REFUSED_REASON = "MULTI_GOAL_EXECUTION_REFUSED"


@dataclass(frozen=True)
class GoalExecutionResume:
    results: tuple[GoalToolResultV1, ...]
    calls_by_tool: Mapping[ToolName, int]
    started_at: datetime
    membership_receipts: Mapping[str, GoalMembershipReceiptV1] = field(default_factory=dict)
    supplement_result: GoalToolResultV1 | None = None
    supplement_membership_receipt: GoalMembershipReceiptV1 | None = None


class GoalExecutionControl(Protocol):
    def restore(
        self,
        context: GoalToolExecutionContext,
        source_versions: Mapping[str, Mapping[str, str]],
        *,
        at: datetime,
    ) -> GoalExecutionResume | None: ...

    async def select_ready(
        self,
        context: GoalToolExecutionContext,
        ready: tuple[ExecutionNode, ...],
        completed: tuple[GoalToolResultV1, ...],
    ) -> tuple[str, ...]: ...

    def dispatching(
        self,
        context: GoalToolExecutionContext,
        nodes: tuple[ExecutionNode, ...],
    ) -> None: ...

    def record_results(
        self,
        context: GoalToolExecutionContext,
        results: tuple[GoalToolResultV1, ...],
        *,
        budget: ExecutionBudgetSnapshot,
        membership_receipts: Mapping[str, GoalMembershipReceiptV1],
    ) -> None: ...
