"""Compilation of signed analysis templates into a bounded tool DAG."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.planning import AnalysisPlan, ToolName


class ExecutionNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str
    tool_name: ToolName
    inputs: dict[str, str] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    requirement_ids: list[str]


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str = Field(default_factory=lambda: str(uuid4()))
    shape: Literal["single", "composite"]
    nodes: list[ExecutionNode]
    dependencies: dict[str, list[str]]
    approved_capabilities: list[str]
    source_binding_id: str | None = None
    required_evidence_ids: list[str]
    requirement_types: dict[str, str] = Field(default_factory=dict)
    max_calls: int
    max_elapsed_ms: int


class ExecutionPlanCompiler:
    def compile(self, analysis_plan: AnalysisPlan) -> ExecutionPlan:
        if analysis_plan.status != "ready" or analysis_plan.budget is None:
            raise ValueError("only ready analysis plans with a budget may compile")
        nodes = [
            ExecutionNode(
                node_id=step.step_id,
                tool_name=step.tool_name,
                requirement_ids=step.requirement_ids,
                depends_on=step.depends_on,
            )
            for step in analysis_plan.steps
        ]
        dependencies = {node.node_id: list(node.depends_on) for node in nodes}
        capabilities = sorted({_capability(node.tool_name) for node in nodes})
        return ExecutionPlan(
            shape="single" if len(nodes) == 1 else "composite",
            nodes=nodes,
            dependencies=dependencies,
            approved_capabilities=capabilities,
            source_binding_id=(
                analysis_plan.goal.source_binding_id if analysis_plan.goal is not None else None
            ),
            required_evidence_ids=[
                item.requirement_id for item in analysis_plan.evidence_requirements
            ],
            requirement_types={
                item.requirement_id: item.requirement_type
                for item in analysis_plan.evidence_requirements
            },
            max_calls=analysis_plan.budget.max_calls,
            max_elapsed_ms=analysis_plan.budget.max_elapsed_ms,
        )


def _capability(tool_name: ToolName) -> str:
    return "report_generation" if tool_name == "report_generate" else tool_name
