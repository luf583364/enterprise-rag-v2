"""HTTP-only response shapes for the EE-11 comparison management API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.observability.replay import ExecutionEvidenceReplayControl


class ComparisonRestrictedViewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    comparison_id: str = Field(min_length=1, max_length=80)
    control: ExecutionEvidenceReplayControl


class ComparisonPurgeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    deleted: int = Field(ge=0)


class ComparisonCoverageStage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal[
        "received",
        "routed",
        "authorized",
        "executed",
        "retrieved",
        "compared",
    ]
    count: int = Field(ge=0)


class ComparisonCoverageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["execution-evidence-coverage.v1"] = (
        "execution-evidence-coverage.v1"
    )
    query_log_window: int = Field(ge=0)
    comparison_records_total: int = Field(ge=0)
    stages: tuple[ComparisonCoverageStage, ...]
    terminal_dispositions: dict[str, int]
