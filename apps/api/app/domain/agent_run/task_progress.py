"""Safe, read-only TaskProgress projection contracts for P3 AgentRun facts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.state_v2 import AgentRunStateV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

TASK_PROGRESS_VIEW_V1 = "task-progress-view.v1"
ProgressStatus = Literal["pending", "running", "completed", "limited", "blocked", "refused"]


class TaskProgressPhaseV1(ContractModel):
    phase_id: Literal["execution", "evidence", "analysis", "delivery"]
    status: ProgressStatus
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _reasons_are_unique(self) -> "TaskProgressPhaseV1":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("TaskProgress reason codes must be unique")
        return self


class _TaskProgressViewPayloadV1(ContractModel):
    agent_run_id: ContractId
    execution_plan_id: ContractId
    execution_plan_revision: int = Field(ge=1)
    execution_batch_count: int = Field(ge=0)
    lifecycle: NonEmptyStr
    phases: tuple[TaskProgressPhaseV1, ...] = Field(min_length=4, max_length=4)
    generated_at: datetime

    @field_validator("generated_at")
    @classmethod
    def _time_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("TaskProgress generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _phases_are_complete_and_ordered(self) -> "_TaskProgressViewPayloadV1":
        if tuple(item.phase_id for item in self.phases) != (
            "execution",
            "evidence",
            "analysis",
            "delivery",
        ):
            raise ValueError("TaskProgress phases must use the fixed layer order")
        return self


class TaskProgressViewV1(_TaskProgressViewPayloadV1):
    schema_version: Literal[TASK_PROGRESS_VIEW_V1] = TASK_PROGRESS_VIEW_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "TaskProgressViewV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _TaskProgressViewPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_exact(self) -> "TaskProgressViewV1":
        payload = _TaskProgressViewPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("TaskProgress content hash mismatch")
        return self


class TaskProgressProjectorV1:
    """Projects facts only; it never schedules, resumes, or changes AgentRun state."""

    def project(
        self,
        *,
        state: AgentRunStateV2,
        plan: ExecutionPlan,
        batches: tuple[ExecutionResultBatch, ...],
        generated_at: datetime,
    ) -> TaskProgressViewV1:
        if state.execution_plan_ref is None:
            raise ValueError("TaskProgress requires an ExecutionPlan ref")
        if (
            state.execution_plan_ref.artifact_id != plan.execution_id
            or state.execution_plan_ref.revision != plan.revision
            or state.execution_plan_ref.artifact_hash != canonical_sha256(plan)
        ):
            raise ValueError("TaskProgress ExecutionPlan ref mismatch")
        refs = {(item.batch_id, item.revision, item.batch_hash) for item in batches}
        expected = {
            (item.artifact_id, item.revision, item.artifact_hash)
            for item in state.execution_batch_refs
        }
        if refs != expected:
            raise ValueError("TaskProgress ExecutionResultBatch facts mismatch")
        return TaskProgressViewV1.create(
            agent_run_id=state.agent_run_id,
            execution_plan_id=plan.execution_id,
            execution_plan_revision=plan.revision,
            execution_batch_count=len(batches),
            lifecycle=state.lifecycle,
            phases=_phases(state),
            generated_at=generated_at,
        )


def build_task_progress_projector_v1(*, enabled: bool) -> TaskProgressProjectorV1 | None:
    """Default-off construction boundary; no HTTP/SSE surface is enabled here."""
    return TaskProgressProjectorV1() if enabled else None


def _phases(state: AgentRunStateV2) -> tuple[TaskProgressPhaseV1, ...]:
    lifecycle = state.lifecycle
    order = ("execution", "evidence", "analysis", "delivery")
    if lifecycle == "refused":
        failed_node = state.safe_errors[-1].source_node if state.safe_errors else "execution"
        failed_phase = failed_node if failed_node in order else "execution"
        failed_index = order.index(failed_phase)
        return tuple(
            TaskProgressPhaseV1(
                phase_id=item,
                status=(
                    "completed"
                    if index < failed_index
                    else "refused"
                    if index == failed_index
                    else "blocked"
                ),
                reason_codes=state.reason_codes[-1:],
            )
            for index, item in enumerate(order)
        )  # type: ignore[return-value]
    completed_until = {
        "route_ready": -1,
        "executing": -1,
        "execution_ready": 0,
        "evidence_processing": 0,
        "evidence_ready": 1,
        "evidence_ready_limited": 1,
        "analyzing": 1,
        "analysis_ready": 2,
        "analysis_ready_limited": 2,
        "delivery_planning": 2,
        "delivery_ready": 3,
        "delivery_ready_degraded": 3,
        "persisting": 3,
        "persisted": 3,
        "emitting": 3,
        "completed": 3,
    }.get(lifecycle, -1)
    limited = lifecycle in {
        "evidence_ready_limited",
        "analysis_ready_limited",
        "delivery_ready_degraded",
    }
    return tuple(
        TaskProgressPhaseV1(
            phase_id=phase,
            status=(
                "limited"
                if limited and index <= completed_until
                else "completed"
                if index <= completed_until
                else "running"
                if index == completed_until + 1
                else "pending"
            ),
            reason_codes=(state.reason_codes[-1],),
        )
        for index, phase in enumerate(order)
    )  # type: ignore[return-value]
