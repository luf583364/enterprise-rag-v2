"""Closed Analysis artifact for temporary attachment full-text runs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator, model_serializer

from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.attachment_request_coverage import AttachmentRequestCoverageV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

ATTACHMENT_FULL_TEXT_VERIFIED_ANALYSIS_V1 = "attachment-full-text-verified-analysis.v1"


class AttachmentFullTextVerifiedAnalysisV1(ContractModel):
    """Evidence-free closure over the standard verified Analysis artifacts."""

    schema_version: Literal[ATTACHMENT_FULL_TEXT_VERIFIED_ANALYSIS_V1] = (
        ATTACHMENT_FULL_TEXT_VERIFIED_ANALYSIS_V1
    )
    analysis_artifact_id: ContractId
    analysis_input_ref: ArtifactRef
    candidate_set_ref: ArtifactRef
    verification_result_ref: ArtifactRef
    snapshot_result: AnalysisSnapshotBuildResultV2
    analysis_output: AnalysisOutputEnvelopeV1
    attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    created_at: datetime
    request_coverage: AttachmentRequestCoverageV1 | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_coverage(self, handler):
        value = handler(self)
        if self.request_coverage is None:
            value.pop("request_coverage", None)
        return value

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("attachment Analysis artifact time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _artifact_is_closed(self) -> "AttachmentFullTextVerifiedAnalysisV1":
        if len(self.attachment_refs) != len(set(self.attachment_refs)):
            raise ValueError("attachment Analysis refs must be unique")
        if self.snapshot_result.outcome != "built" or self.snapshot_result.snapshot is None:
            raise ValueError("verified attachment Analysis requires a built Snapshot")
        if self.snapshot_result.verification_result_ref != self.verification_result_ref:
            raise ValueError("attachment Analysis Verification ref mismatch")

        snapshot = self.snapshot_result.snapshot
        if self.request_coverage is not None:
            coverage = self.request_coverage
            if (
                coverage.analysis_input_hash != self.analysis_input_ref.artifact_hash
                or coverage.candidate_set_hash != self.candidate_set_ref.artifact_hash
            ):
                raise ValueError("attachment request coverage lineage mismatch")
            known = {
                item.claim_id for item in (*snapshot.verified_claims, *snapshot.rejected_claims)
            }
            if any(not set(item.claim_ids) <= known for item in coverage.items):
                raise ValueError(
                    "attachment request coverage references undeclared snapshot claims"
                )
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
            raise ValueError("attachment Analysis output must bind the built Snapshot")
        if (
            self.analysis_output.request_ref != snapshot.request_ref
            or self.analysis_output.plan_ref != snapshot.plan_ref
        ):
            raise ValueError("attachment Analysis output authority mismatch")
        if self.analysis_output.produced_at != self.created_at:
            raise ValueError("attachment Analysis artifact time must match its output")

        authorized_subjects = set(self.attachment_refs)
        if any(
            not set(claim.scope.subject_refs) <= authorized_subjects
            for claim in snapshot.verified_claims
        ):
            raise ValueError("attachment Analysis Claim exceeds attachment scope")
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
