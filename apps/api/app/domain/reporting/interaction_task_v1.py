"""Payload-free report state stored in the existing versioned job payload."""

from datetime import datetime
from typing import Literal

from app.domain.query_routing.query_envelope import ContractModel, ContractId
from pydantic import field_validator, Field
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2


class ReportInteractionStateV1(ContractModel):
    schema_version: Literal["report-interaction-state.v1"] = "report-interaction-state.v1"
    request_id: ContractId
    state: Literal["running", "rendering", "ready", "failed", "cancelled", "interrupted"]
    analysis_ready: bool = False
    updated_at: datetime
    summary_view: AnswerViewModelV2 | None = None

    @field_validator("updated_at")
    @classmethod
    def _aware_timestamp(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report task timestamp must be aware")
        return value


class ReportInteractionTaskV1(ReportInteractionStateV1):
    schema_version: Literal["report-interaction-task.v1"] = "report-interaction-task.v1"
    actor_id: ContractId
    session_id: ContractId
    created_at: datetime
    attempt: int = Field(default=1, ge=1, le=3)
    summary_view: None = None

    @property
    def terminal(self) -> bool:
        return self.state not in {"running", "rendering"}
