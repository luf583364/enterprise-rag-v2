"""Analysis and Delivery contracts for cumulative knowledge Evidence revisions."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV2, GoalAnalysisBatchV3
from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV2
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV3
from app.domain.evidence.goal_supplement_evidence import GoalDocumentEvidenceViewV8
from app.domain.query_routing.hashing import canonical_sha256


class GoalAnalysisRequestV8(GoalAnalysisRequestV3):
    """Analysis may consume one cumulative Evidence revision only."""

    schema_version: Literal["goal-analysis-request.v8"] = "goal-analysis-request.v8"
    status_batch: GoalEvidenceStatusBatchV3
    evidence_view: GoalDocumentEvidenceViewV8

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV8":
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _supplement_revision_is_bound(self) -> "GoalAnalysisRequestV8":
        status, view = self.status_batch, self.evidence_view
        if (
            status.revision != view.revision
            or status.evidence_view_hash != view.content_hash
            or status.parent_view_ref != view.parent_ref
            or status.supplement_attempt_ref != view.attempt_ref
        ):
            raise ValueError("GOAL_SUPPLEMENT_ANALYSIS_REVISION_MISMATCH")
        return self


class GoalDeliveryRequestV7(GoalDeliveryRequestV2):
    """Delivery keeps the cumulative Analysis handoff verifiable."""

    schema_version: Literal["goal-delivery-request.v7"] = "goal-delivery-request.v7"
    analysis_request: GoalAnalysisRequestV8
    analysis_batch: GoalAnalysisBatchV2 | GoalAnalysisBatchV3 = Field(
        discriminator="schema_version"
    )

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryRequestV7":
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _supplement_analysis_is_current(self) -> "GoalDeliveryRequestV7":
        if (
            self.analysis_batch.analysis_request_hash != self.analysis_request.content_hash
            or self.analysis_request.status_batch.evidence_view_hash
            != self.analysis_request.evidence_view.content_hash
        ):
            raise ValueError("GOAL_SUPPLEMENT_DELIVERY_ANALYSIS_MISMATCH")
        return self
