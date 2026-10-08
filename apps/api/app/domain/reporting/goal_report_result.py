"""Report artifact effects, independent of the composite Delivery contract."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel

GOAL_REPORT_MAX_BYTES = 10 * 1024 * 1024


class GoalReportHtmlArtifactRefV1(ContractModel):
    schema_version: Literal["goal-report-html-artifact-ref.v1"] = "goal-report-html-artifact-ref.v1"
    report_snapshot_id: ContractId
    revision: Literal[1] = 1
    snapshot_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["html"] = "html"
    html_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_size: int = Field(ge=1, le=GOAL_REPORT_MAX_BYTES)
    media_type: Literal["text/html; charset=utf-8"] = "text/html; charset=utf-8"
    template_id: Literal["goal_report_sections_v1"] = "goal_report_sections_v1"
    template_version: Literal["1.0.0"] = "1.0.0"
    renderer_version: Literal["goal-report-html.v1"] = "goal-report-html.v1"


class GoalReportArtifactResultV1(ContractModel):
    schema_version: Literal["goal-report-artifact-result.v1"] = "goal-report-artifact-result.v1"
    request_id: ContractId
    trace_id: ContractId
    report_goal_id: ContractId
    outcome: Literal["ready", "blocked", "refused", "failed", "unavailable"]
    reason_code: ContractId
    artifact: GoalReportHtmlArtifactRefV1 | None = None

    @model_validator(mode="after")
    def _closed(self):
        if (self.outcome == "ready") != (self.artifact is not None):
            raise ValueError("only persisted Goal report HTML may be ready")
        return self
