"""Public Supervisor plan metadata carried by the existing progress contract."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class SupervisorGoalProjectionV1(ContractModel):
    schema_version: Literal["supervisor-goal-projection.v1"] = (
        "supervisor-goal-projection.v1"
    )
    ordinal: int = Field(ge=1, le=128)
    goal_id: ContractId
    requirement_id: ContractId
    goal_type: NonEmptyStr
    depends_on_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=128)


class SupervisorTaskPlanProjectionV1(ContractModel):
    schema_version: Literal["supervisor-task-plan-projection.v1"] = (
        "supervisor-task-plan-projection.v1"
    )
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan_revision: Literal[1] = 1
    goals: tuple[SupervisorGoalProjectionV1, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def _goals_are_ordered_and_bound(self) -> "SupervisorTaskPlanProjectionV1":
        if tuple(goal.ordinal for goal in self.goals) != tuple(
            range(1, len(self.goals) + 1)
        ):
            raise ValueError("supervisor goal ordinals must be consecutive")
        goal_ids = {goal.goal_id for goal in self.goals}
        if len(goal_ids) != len(self.goals):
            raise ValueError("supervisor goal ids must be unique")
        if any(
            dependency not in goal_ids
            for goal in self.goals
            for dependency in goal.depends_on_goal_ids
        ):
            raise ValueError("supervisor goal dependency is outside the plan")
        return self


class SupervisorGoalStateProjectionV1(ContractModel):
    """Runtime Todo state without query text or raw tool payload."""

    schema_version: Literal["supervisor-goal-state-projection.v1"] = (
        "supervisor-goal-state-projection.v1"
    )
    ordinal: int = Field(ge=1, le=128)
    goal_id: ContractId
    requirement_id: ContractId
    goal_type: NonEmptyStr
    depends_on_goal_ids: tuple[ContractId, ...] = Field(default=(), max_length=128)
    status: Literal[
        "pending",
        "ready",
        "running",
        "completed",
        "empty",
        "refused",
        "failed",
        "cancelled",
        "blocked",
    ] = "pending"
    result_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reason_code: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def _state_is_bound(self) -> "SupervisorGoalStateProjectionV1":
        if len(set(self.depends_on_goal_ids)) != len(self.depends_on_goal_ids):
            raise ValueError("supervisor goal dependencies must be unique")
        if self.status in {"completed", "empty"} and self.result_hash is None:
            raise ValueError("completed Supervisor Goal requires a result hash")
        if self.status in {"pending", "ready", "running", "blocked"} and self.result_hash is not None:
            raise ValueError("unresolved Supervisor Goal cannot expose a result hash")
        return self


class SupervisorTaskStateProjectionV1(ContractModel):
    """One state projection shared by Run, Progress, SSE and history."""

    schema_version: Literal["supervisor-task-state-projection.v1"] = (
        "supervisor-task-state-projection.v1"
    )
    request_id: ContractId
    agent_run_id: ContractId
    attempt: int = Field(ge=0)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan_revision: Literal[1] = 1
    goals: tuple[SupervisorGoalStateProjectionV1, ...] = Field(min_length=1, max_length=128)
    evidence_status: Literal[
        "pending", "running", "completed", "limited", "refused", "failed", "cancelled"
    ] = "pending"
    analysis_status: Literal[
        "pending", "running", "completed", "limited", "refused", "failed", "cancelled"
    ] = "pending"
    delivery_status: Literal[
        "pending", "running", "completed", "limited", "refused", "failed", "cancelled"
    ] = "pending"
    answer_view_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "SupervisorTaskStateProjectionV1":
        payload = {
            "schema_version": cls.model_fields["schema_version"].default,
            **values,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _state_is_closed(self) -> "SupervisorTaskStateProjectionV1":
        if tuple(item.ordinal for item in self.goals) != tuple(
            range(1, len(self.goals) + 1)
        ):
            raise ValueError("supervisor goal state ordinals must be consecutive")
        if len({item.goal_id for item in self.goals}) != len(self.goals):
            raise ValueError("supervisor goal state ids must be unique")
        known = {item.goal_id for item in self.goals}
        if any(
            dependency not in known
            for item in self.goals
            for dependency in item.depends_on_goal_ids
        ):
            raise ValueError("supervisor goal state dependency is outside the plan")
        if self.answer_view_hash is not None and self.delivery_status == "pending":
            raise ValueError("AnswerView requires a non-pending Delivery status")
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("supervisor task state projection hash mismatch")
        return self
