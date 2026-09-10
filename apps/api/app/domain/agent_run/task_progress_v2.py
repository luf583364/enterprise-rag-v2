"""Payload-free request progress; execution facts never become business evidence."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel

ProgressPhase = Literal["planning", "execution", "evidence", "analysis", "delivery"]
ProgressStatus = Literal["running", "completed", "limited", "refused", "failed", "cancelled"]
NodeProgressStatus = Literal["pending", "running", "completed", "failed", "cancelled", "blocked"]


class ExecutionNodeProgressV2(ContractModel):
    node_id: str = Field(pattern=r"^step-[0-9a-f]{16}$")
    ordinal: int = Field(ge=1, le=128)
    status: NodeProgressStatus = "pending"


class ExecutionTaskProgressV2(ContractModel):
    schema_version: Literal["execution-task-progress.v2"] = "execution-task-progress.v2"
    request_id: ContractId
    agent_run_id: ContractId | None = None
    sequence: int = Field(ge=1)
    plan_revision: int = Field(ge=0)
    phase: ProgressPhase
    status: ProgressStatus = "running"
    nodes: tuple[ExecutionNodeProgressV2, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def _unique_nodes(self) -> "ExecutionTaskProgressV2":
        if len({node.node_id for node in self.nodes}) != len(self.nodes):
            raise ValueError("progress node ids must be unique")
        if tuple(node.ordinal for node in self.nodes) != tuple(range(1, len(self.nodes) + 1)):
            raise ValueError("progress ordinals must be consecutive")
        if self.nodes and (self.plan_revision == 0 or self.agent_run_id is None):
            raise ValueError("node progress requires a validated plan and run")
        return self
