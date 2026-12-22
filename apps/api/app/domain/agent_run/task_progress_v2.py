"""Payload-free request progress; execution facts never become business evidence."""

from __future__ import annotations

from typing import Annotated, Literal
from datetime import datetime, timedelta

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.supervisor_progress import (
    SupervisorTaskPlanProjectionV1,
    SupervisorTaskStateProjectionV1,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel

ProgressPhase = Literal["planning", "execution", "evidence", "analysis", "delivery"]
ProgressStatus = Literal["running", "completed", "limited", "refused", "failed", "cancelled"]
NodeProgressStatus = Literal["pending", "running", "completed", "failed", "cancelled", "blocked"]
OperationId = Annotated[str, Field(pattern=r"^op-[0-9a-f]{16}$")]
MAX_OPERATION_SNAPSHOT = 128


def _utc_timestamp(value):
    if value is not None and value.utcoffset() != timedelta(0):
        raise ValueError("progress timestamps must be UTC")
    return value


class ExecutionNodeProgressV2(ContractModel):
    node_id: str = Field(pattern=r"^step-[0-9a-f]{16}$")
    ordinal: int = Field(ge=1, le=128)
    status: NodeProgressStatus = "pending"


class BusinessObservationV1(ContractModel):
    """Counts from authorized receipts or approved links. No customer or record identifiers."""

    kind: Literal["orders", "shipments", "matches", "excerpts", "metrics", "monthly_rows"]
    count: int = Field(strict=True, ge=0, le=9007199254740991)
    unmatched: int | None = Field(default=None, strict=True, ge=0, le=9007199254740991)

    @model_validator(mode="after")
    def _check_match(self) -> "BusinessObservationV1":
        if (self.kind == "matches") != (self.unmatched is not None):
            raise ValueError("only a relation proof carries an unmatched count")
        if self.count + (self.unmatched or 0) > 9007199254740991:
            raise ValueError("invalid order count")
        return self


class ExecutionOperationProgressV2(ContractModel):
    operation_id: OperationId
    ordinal: int = Field(ge=1, le=MAX_OPERATION_SNAPSHOT)
    kind: Literal["read", "query", "analyze", "verify", "write"]
    status: NodeProgressStatus
    label: str = Field(min_length=1, max_length=160)
    detail: str | None = Field(default=None, min_length=1, max_length=500)
    source_ref: ContractId | None = None
    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    elapsed_ms: int | None = Field(default=None, ge=0)
    reason_code: str | None = Field(default=None, min_length=1, max_length=100)
    actor: Literal["supervisor", "sales", "logistics", "rag"] | None = None
    parent_operation_id: OperationId | None = None
    tool_name: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$")

    observation: BusinessObservationV1 | None = None
    record_only: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def _completed_observation(self) -> "ExecutionOperationProgressV2":
        if self.observation and self.status != "completed":
            raise ValueError("business observation requires completed operation")
        return self

    _timestamps = field_validator("started_at", "finished_at")(_utc_timestamp)


class ExecutionTaskProgressV2(ContractModel):
    schema_version: Literal["execution-task-progress.v2"] = "execution-task-progress.v2"
    request_id: ContractId
    agent_run_id: ContractId | None = None
    sequence: int = Field(ge=1)
    plan_revision: int = Field(ge=0)
    phase: ProgressPhase
    status: ProgressStatus = "running"
    nodes: tuple[ExecutionNodeProgressV2, ...] = Field(default=(), max_length=128)
    started_at: datetime | None = None
    elapsed_ms: int | None = Field(default=None, ge=0)
    operations: tuple[ExecutionOperationProgressV2, ...] = Field(
        default=(), max_length=MAX_OPERATION_SNAPSHOT
    )
    omitted_operation_count: int = Field(default=0, ge=0)
    supervisor_plan: SupervisorTaskPlanProjectionV1 | None = None
    supervisor_state: SupervisorTaskStateProjectionV1 | None = None

    _timestamp = field_validator("started_at")(_utc_timestamp)

    @model_validator(mode="after")
    def _unique_nodes(self) -> "ExecutionTaskProgressV2":
        if len({node.node_id for node in self.nodes}) != len(self.nodes):
            raise ValueError("progress node ids must be unique")
        if tuple(node.ordinal for node in self.nodes) != tuple(range(1, len(self.nodes) + 1)):
            raise ValueError("progress ordinals must be consecutive")
        if self.nodes and (self.plan_revision == 0 or self.agent_run_id is None):
            raise ValueError("node progress requires a validated plan and run")
        if len({item.operation_id for item in self.operations}) != len(self.operations):
            raise ValueError("operation progress ids must be unique")
        if tuple(item.ordinal for item in self.operations) != tuple(
            range(1, len(self.operations) + 1)
        ):
            raise ValueError("operation ordinals must be consecutive")
        if self.operations and self.agent_run_id is None:
            raise ValueError("operation progress requires a run")
        return self
