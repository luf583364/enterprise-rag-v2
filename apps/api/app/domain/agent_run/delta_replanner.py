"""Minimal deterministic replans over missing requirements only."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.sufficiency import SufficiencyDecision


class DeltaReplan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready", "stopped"]
    nodes: list[ExecutionNode] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class DeltaReplanner:
    def __init__(self, *, max_replans: int = 1) -> None:
        self._max_replans = max(0, max_replans)

    def replan(
        self,
        plan: ExecutionPlan,
        decision: SufficiencyDecision,
        *,
        approved_capabilities: set[str],
        replan_count: int,
    ) -> DeltaReplan:
        if decision.outcome != "requery":
            return DeltaReplan(status="stopped", reason_codes=["REPLAN_NOT_PERMITTED"])
        if replan_count >= self._max_replans:
            return DeltaReplan(status="stopped", reason_codes=["REPLAN_BUDGET_EXHAUSTED"])
        missing = set(decision.missing_requirement_ids)
        selected: list[ExecutionNode] = []
        for node in plan.nodes:
            requirement_ids = [item for item in node.requirement_ids if item in missing]
            capability = (
                "report_generation" if node.tool_name == "report_generate" else node.tool_name
            )
            if requirement_ids and capability in approved_capabilities:
                selected.append(
                    node.model_copy(
                        update={
                            "node_id": f"delta-{replan_count + 1}-{node.node_id}",
                            "requirement_ids": requirement_ids,
                            "depends_on": [],
                        }
                    )
                )
        if not selected:
            return DeltaReplan(status="stopped", reason_codes=["NO_APPROVED_MINIMAL_DELTA"])
        return DeltaReplan(status="ready", nodes=selected, reason_codes=["MINIMAL_DELTA_PLAN"])
