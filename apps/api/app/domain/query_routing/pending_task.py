"""Safe session-owned pending metadata; continuation credentials remain ephemeral."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


class PendingTaskGoalV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_type: str = Field(min_length=1, max_length=128)
    missing_requirements: tuple[str, ...] = Field(max_length=32)


class PendingTaskSummaryV1(ContractModel):
    pending_route_state_id: ContractId
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    goals: tuple[PendingTaskGoalV1, ...] = Field(min_length=1, max_length=32)
    question: str = Field(min_length=1, max_length=2000)
    expires_at: datetime
    attempt: int = Field(ge=1, le=16)
    max_attempts: int = Field(ge=1, le=16)


class PendingTaskViewV1(ContractModel):
    schema_version: Literal["pending-task-view.v1"] = "pending-task-view.v1"
    enabled: bool = True
    status: Literal["none", "awaiting_input", "unavailable"]
    task: PendingTaskSummaryV1 | None = None

    @model_validator(mode="after")
    def consistent(self):
        if (self.status == "awaiting_input") != (self.task is not None):
            raise ValueError("only an awaiting task has metadata")
        return self


class RecoverPendingTaskRequestV1(ContractModel):
    pending_route_state_id: ContractId
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
