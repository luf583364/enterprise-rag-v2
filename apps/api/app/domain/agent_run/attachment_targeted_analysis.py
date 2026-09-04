"""Closed Analysis artifact for query-specific temporary-attachment retrieval."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.context.temporary_attachment_scope import TEMPORARY_ATTACHMENT_TARGETED_GOAL
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

ATTACHMENT_TARGETED_VERIFIED_ANALYSIS_V1 = "attachment-targeted-verified-analysis.v1"


class AttachmentTargetedVerifiedAnalysisV1(ContractModel):
    """A closure over only the requested universe and actually cited hits.

    ``requested_attachment_refs`` records the complete authorized retrieval
    universe.  ``hit_attachment_refs`` deliberately remains a subset: a
    targeted answer is never evidence of a whole-document review.
    """

    schema_version: Literal[ATTACHMENT_TARGETED_VERIFIED_ANALYSIS_V1] = (
        ATTACHMENT_TARGETED_VERIFIED_ANALYSIS_V1
    )
    analysis_artifact_id: ContractId
    goal_id: Literal[TEMPORARY_ATTACHMENT_TARGETED_GOAL] = TEMPORARY_ATTACHMENT_TARGETED_GOAL
    analysis_input_ref: ArtifactRef
    candidate_set_ref: ArtifactRef
    verification_result_ref: ArtifactRef
    snapshot_result: AnalysisSnapshotBuildResultV2
    analysis_output: AnalysisOutputEnvelopeV1
    requested_attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    hit_attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    retrieval_universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    selected_evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("targeted attachment Analysis artifact time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _artifact_is_query_specific_and_closed(self) -> "AttachmentTargetedVerifiedAnalysisV1":
        if self.requested_attachment_refs != tuple(sorted(set(self.requested_attachment_refs))):
            raise ValueError("targeted attachment requested refs must be sorted and unique")
        if self.hit_attachment_refs != tuple(sorted(set(self.hit_attachment_refs))):
            raise ValueError("targeted attachment hit refs must be sorted and unique")
        if not set(self.hit_attachment_refs) <= set(self.requested_attachment_refs):
            raise ValueError("targeted attachment hit refs exceed the requested universe")
        if len(self.selected_evidence_ids) != len(set(self.selected_evidence_ids)):
            raise ValueError("targeted attachment selected Evidence IDs must be unique")
        if self.snapshot_result.outcome != "built" or self.snapshot_result.snapshot is None:
            raise ValueError("targeted attachment Analysis requires a built Snapshot")
        if self.snapshot_result.verification_result_ref != self.verification_result_ref:
            raise ValueError("targeted attachment Analysis Verification ref mismatch")

        snapshot = self.snapshot_result.snapshot
        expected_snapshot_ref = ArtifactRef(
            artifact_id=snapshot.verified_snapshot_id,
            revision=1,
            artifact_hash=snapshot.snapshot_hash,
        )
        if (
            self.analysis_output.outcome not in {"deliverable", "deliverable_with_limitations"}
            or self.analysis_output.verified_snapshot_ref != expected_snapshot_ref
            or self.analysis_output.verified_snapshot_hash != snapshot.snapshot_hash
        ):
            raise ValueError("targeted attachment Analysis output must bind the built Snapshot")
        if (
            self.analysis_output.request_ref != snapshot.request_ref
            or self.analysis_output.plan_ref != snapshot.plan_ref
            or self.analysis_output.produced_at != self.created_at
        ):
            raise ValueError("targeted attachment Analysis output authority mismatch")
        snapshot_evidence_ids = tuple(reference.evidence_id for reference in snapshot.evidence_refs)
        if snapshot_evidence_ids != self.selected_evidence_ids:
            raise ValueError("targeted attachment selected Evidence closure mismatch")
        if any(
            not claim.evidence_refs
            or not set(claim.scope.subject_refs) <= set(self.hit_attachment_refs)
            or not {reference.evidence_id for reference in claim.evidence_refs}
            <= set(self.selected_evidence_ids)
            for claim in snapshot.verified_claims
        ):
            raise ValueError("targeted attachment Claim exceeds cited-hit scope")
        return self

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.analysis_artifact_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


__all__ = [
    "ATTACHMENT_TARGETED_VERIFIED_ANALYSIS_V1",
    "AttachmentTargetedVerifiedAnalysisV1",
]
