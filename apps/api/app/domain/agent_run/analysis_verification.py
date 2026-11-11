"""Verified Analysis results and checkpoint-safe state projections."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator, model_serializer

from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimRejectionV2,
    ComparisonMatrixV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
    UnsupportedSummary,
)
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.analysis_verification_v3 import (
    ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION,
    AnalysisVerificationResultV3,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.attachment_request_coverage import AttachmentRequestCoverageV1
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

SEMANTIC_VERIFICATION_DECISION_SCHEMA_VERSION = "semantic-verification-decision.v1"
CALCULATION_VERIFICATION_DECISION_SCHEMA_VERSION = "calculation-verification-decision.v1"
ANALYSIS_VERIFICATION_RESULT_SCHEMA_VERSION = "analysis-verification-result.v2"
ANALYSIS_SNAPSHOT_BUILD_RESULT_SCHEMA_VERSION = "analysis-snapshot-build-result.v2"
ANALYSIS_NEXT_ACTION_SCHEMA_VERSION = "analysis-next-action.v1"
ANALYSIS_STATE_PROJECTION_SCHEMA_VERSION = "analysis-state-projection.v1"
ANALYSIS_SNAPSHOT_BUILD_RESULT_V3_SCHEMA_VERSION = "analysis-snapshot-build-result.v3"

__all__ = [
    "ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION",
    "AnalysisVerificationResultV3",
]


class SemanticVerificationDecisionV1(ContractModel):
    schema_version: Literal[SEMANTIC_VERIFICATION_DECISION_SCHEMA_VERSION] = (
        SEMANTIC_VERIFICATION_DECISION_SCHEMA_VERSION
    )
    outcome: Literal["supported", "unsupported"]
    evidence_ids: tuple[ContractId, ...]
    reason_code: NonEmptyStr
    verifier_id: NonEmptyStr
    verifier_version: NonEmptyStr
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop("unsupported_summary", None)
        return value

    @model_validator(mode="after")
    def _semantic_refs_are_unique(self) -> "SemanticVerificationDecisionV1":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Semantic verification Evidence IDs must be unique")
        if self.outcome == "supported" and not self.evidence_ids:
            raise ValueError("supported semantic verification requires Evidence")
        if self.outcome == "supported" and self.unsupported_summary is not None:
            raise ValueError("supported verification cannot carry an unsupported summary")
        return self


class CalculationVerificationDecisionV1(ContractModel):
    schema_version: Literal[CALCULATION_VERIFICATION_DECISION_SCHEMA_VERSION] = (
        CALCULATION_VERIFICATION_DECISION_SCHEMA_VERSION
    )
    outcome: Literal["supported", "unsupported"]
    calculation_id: ContractId
    reason_code: NonEmptyStr
    verifier_id: NonEmptyStr
    verifier_version: NonEmptyStr


AnalysisVerificationOutcome = Literal[
    "verified",
    "verified_with_limitations",
    "budget_exceeded",
    "refused",
]


class AnalysisVerificationResultV2(ContractModel):
    schema_version: Literal[ANALYSIS_VERIFICATION_RESULT_SCHEMA_VERSION] = (
        ANALYSIS_VERIFICATION_RESULT_SCHEMA_VERSION
    )
    verification_result_id: ContractId
    analysis_input_ref: ArtifactRef
    analysis_input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_set_ref: ArtifactRef
    candidate_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: AnalysisVerificationOutcome
    verified_claims: tuple[VerifiedClaimV2, ...] = ()
    rejected_claims: tuple[ClaimRejectionV2, ...] = ()
    comparison_matrices: tuple[ComparisonMatrixV2, ...] = ()
    calculations: tuple[CalculationLineageV2, ...] = ()
    evidence_refs: tuple[EvidenceReferenceV2, ...] = ()
    limitations: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    data_as_of: datetime | None = None
    request_coverage: AttachmentRequestCoverageV1 | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_coverage(self, handler):
        value = handler(self)
        if self.request_coverage is None:
            value.pop("request_coverage", None)
        return value

    @field_validator("data_as_of")
    @classmethod
    def _data_as_of_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Analysis verification data_as_of must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _verification_is_closed(self) -> "AnalysisVerificationResultV2":
        if self.request_coverage is not None:
            coverage = self.request_coverage
            if (
                coverage.analysis_input_hash != self.analysis_input_hash
                or coverage.candidate_set_hash != self.candidate_set_hash
            ):
                raise ValueError("request coverage Analysis lineage mismatch")
            known = {item.claim_id for item in (*self.verified_claims, *self.rejected_claims)}
            if any(not set(item.claim_ids) <= known for item in coverage.items):
                raise ValueError("request coverage references undeclared Analysis claims")
        groups = (
            tuple(item.claim_id for item in self.verified_claims),
            tuple(item.claim_id for item in self.rejected_claims),
            tuple(item.matrix_id for item in self.comparison_matrices),
            tuple(item.calculation_id for item in self.calculations),
            tuple(item.evidence_id for item in self.evidence_refs),
            self.limitations,
            self.reason_codes,
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Analysis verification IDs, limitations and reasons must be unique")
        if {item.claim_id for item in self.verified_claims} & {
            item.claim_id for item in self.rejected_claims
        }:
            raise ValueError("verified and rejected Analysis Claim IDs must be disjoint")
        declared_evidence = {item.evidence_id: item for item in self.evidence_refs}
        matrix_ids = {item.matrix_id for item in self.comparison_matrices}
        calculation_ids = {item.calculation_id for item in self.calculations}
        verified_ids = {item.claim_id for item in self.verified_claims}
        used_evidence: set[str] = set()
        for claim in self.verified_claims:
            for reference in claim.evidence_refs:
                if declared_evidence.get(reference.evidence_id) != reference:
                    raise ValueError("verified Analysis Claim references undeclared Evidence")
                used_evidence.add(reference.evidence_id)
            if (
                claim.comparison_matrix_ref is not None
                and claim.comparison_matrix_ref not in matrix_ids
            ):
                raise ValueError("verified Analysis Claim references undeclared matrix")
            if claim.calculation_ref is not None and claim.calculation_ref not in calculation_ids:
                raise ValueError("verified Analysis Claim references undeclared calculation")
            if not set(claim.premise_claim_ids) <= verified_ids:
                raise ValueError("verified Analysis Claim references undeclared premises")
        for matrix in self.comparison_matrices:
            used_evidence.update(
                evidence_id for cell in matrix.cells for evidence_id in cell.evidence_ids
            )
        for calculation in self.calculations:
            used_evidence.update(calculation.input_evidence_ids)
        if not used_evidence <= set(declared_evidence):
            raise ValueError("verified Analysis output references undeclared Evidence")
        has_verified_output = bool(self.verified_claims or self.comparison_matrices)
        if self.outcome in {"verified", "verified_with_limitations"} and not has_verified_output:
            raise ValueError("verified Analysis result requires verified output")
        if self.outcome in {"budget_exceeded", "refused"} and has_verified_output:
            raise ValueError("terminal Analysis result cannot carry partial verified output")
        if self.outcome == "verified_with_limitations" and not self.limitations:
            raise ValueError("limited Analysis verification requires limitations")
        if self.outcome == "verified" and self.limitations:
            raise ValueError("fully verified Analysis result cannot carry limitations")
        if self.data_as_of is None and self.outcome.startswith("verified"):
            if "ANALYSIS_DATA_AS_OF_UNKNOWN" not in self.limitations:
                raise ValueError("unknown Analysis data_as_of requires a limitation")
        return self

    @property
    def verification_result_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisSnapshotBuildResultV2(ContractModel):
    schema_version: Literal[ANALYSIS_SNAPSHOT_BUILD_RESULT_SCHEMA_VERSION] = (
        ANALYSIS_SNAPSHOT_BUILD_RESULT_SCHEMA_VERSION
    )
    build_result_id: ContractId
    verification_result_ref: ArtifactRef
    outcome: Literal["built", "not_ready", "refused"]
    snapshot: VerifiedAnalysisSnapshotV2 | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _build_result_is_closed(self) -> "AnalysisSnapshotBuildResultV2":
        if (self.outcome == "built") != (self.snapshot is not None):
            raise ValueError("only built Snapshot result may carry a Snapshot")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Snapshot build reason codes must be unique")
        return self

    @property
    def build_result_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisSnapshotBuildResultV3(ContractModel):
    schema_version: Literal[ANALYSIS_SNAPSHOT_BUILD_RESULT_V3_SCHEMA_VERSION] = (
        ANALYSIS_SNAPSHOT_BUILD_RESULT_V3_SCHEMA_VERSION
    )
    build_result_id: ContractId
    verification_result_ref: VersionedArtifactRefV1
    outcome: Literal["built", "not_ready", "refused"]
    snapshot: VerifiedAnalysisSnapshotV3 | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _v3_build_result_is_closed(self) -> "AnalysisSnapshotBuildResultV3":
        if (self.outcome == "built") != (self.snapshot is not None):
            raise ValueError("only built V3 result may carry a Snapshot")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("V3 Snapshot build reasons must be unique")
        return self

    @property
    def build_result_hash(self) -> str:
        return canonical_sha256(self)


class AnalysisNextActionV1(ContractModel):
    schema_version: Literal[ANALYSIS_NEXT_ACTION_SCHEMA_VERSION] = (
        ANALYSIS_NEXT_ACTION_SCHEMA_VERSION
    )
    action: Literal[
        "continue_to_delivery",
        "continue_to_delivery_limited",
        "return_to_analysis_input",
        "refuse",
    ]
    reason_code: NonEmptyStr
    target_ref: ContractId | None = None


class AnalysisStateProjectionV1(ContractModel):
    """Payload-free state update suitable for an ordinary graph checkpoint."""

    schema_version: Literal[ANALYSIS_STATE_PROJECTION_SCHEMA_VERSION] = (
        ANALYSIS_STATE_PROJECTION_SCHEMA_VERSION
    )
    idempotency_key: NonEmptyStr
    analysis_input_ref: ArtifactRef
    candidate_set_ref: ArtifactRef
    verification_result_ref: ArtifactRef
    snapshot_ref: ArtifactRef | None = None
    outcome: AnalysisVerificationOutcome
    next_action: AnalysisNextActionV1
    verified_claim_count: int = Field(ge=0)
    rejected_claim_count: int = Field(ge=0)
    comparison_matrix_count: int = Field(ge=0)
    limitation_count: int = Field(ge=0)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _state_projection_is_closed(self) -> "AnalysisStateProjectionV1":
        built = self.outcome in {"verified", "verified_with_limitations"}
        if built != (self.snapshot_ref is not None):
            raise ValueError("only verified Analysis state may reference a Snapshot")
        expected = {
            "verified": "continue_to_delivery",
            "verified_with_limitations": "continue_to_delivery_limited",
            "budget_exceeded": "return_to_analysis_input",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action.action != expected:
            raise ValueError("Analysis outcome does not match next action")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis state reason codes must be unique")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)
