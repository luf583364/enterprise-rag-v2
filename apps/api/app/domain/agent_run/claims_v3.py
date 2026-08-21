"""Verified Analysis snapshot v3 with version-closed upstream artifacts.

V3 deliberately reuses the v2 Claim, calculation, comparison, rejection and
Evidence-reference value objects.  It changes only the upstream artifact
closure and snapshot identity.  In particular, formal CalculationLineageV2
remains Analysis-owned and is never projected from an Execution payload.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import SufficiencyDecisionRef
from app.domain.agent_run.analysis_input_v2 import (
    ANALYSIS_INPUT_V2_SCHEMA_VERSION,
    AnalysisInputV2,
)
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV2
from app.domain.agent_run.analysis_verification_v3 import (
    ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION,
    verify_analysis_facts_v3,
)
from app.domain.agent_run.claims import (
    CalculationLineageV2,
    ClaimRejectionV2,
    ComparisonMatrixV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotPayloadV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    ScopeGrantRef,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION = "governed-evidence-bundle.v2"
EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION = "evidence-sufficiency-decision.v2"
ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION = "analysis-directive.v2"
VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION = "verified-analysis-snapshot.v3"
CALCULATION_LINEAGE_V3_SCHEMA_VERSION = "calculation-lineage.v3"
COMPARISON_CELL_V3_SCHEMA_VERSION = "comparison-cell.v3"
COMPARISON_MATRIX_V3_SCHEMA_VERSION = "comparison-matrix.v3"

__all__ = [
    "ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION",
    "ANALYSIS_INPUT_V2_SCHEMA_VERSION",
    "CALCULATION_LINEAGE_V3_SCHEMA_VERSION",
    "COMPARISON_CELL_V3_SCHEMA_VERSION",
    "COMPARISON_MATRIX_V3_SCHEMA_VERSION",
    "EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION",
    "GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION",
    "VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION",
    "CalculationLineageV2",
    "CalculationLineageV3",
    "ClaimRejectionV2",
    "ComparisonMatrixV2",
    "ComparisonCellV3",
    "ComparisonMatrixV3",
    "EvidenceReferenceV2",
    "VerifiedAnalysisSnapshotPayloadV3",
    "VerifiedAnalysisSnapshotV3",
    "VerifiedClaimV2",
]


class CalculationLineageV3(ContractModel):
    """Analysis-owned calculation whose numeric result never passes through float."""

    schema_version: Literal[CALCULATION_LINEAGE_V3_SCHEMA_VERSION] = (
        CALCULATION_LINEAGE_V3_SCHEMA_VERSION
    )
    calculation_id: ContractId
    formula_id: NonEmptyStr
    input_evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    result_decimal: Decimal
    unit: NonEmptyStr | None = None

    @field_validator("result_decimal", mode="before")
    @classmethod
    def _result_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("calculation results must use Decimal, not float")
        return value

    @field_validator("result_decimal")
    @classmethod
    def _result_is_finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("calculation Decimal result must be finite")
        return value

    @model_validator(mode="after")
    def _inputs_are_unique(self) -> "CalculationLineageV3":
        if len(self.input_evidence_ids) != len(set(self.input_evidence_ids)):
            raise ValueError("Calculation input Evidence IDs must be unique")
        return self


class ComparisonCellV3(ContractModel):
    """Numeric comparison cell with exact Decimal preservation."""

    schema_version: Literal[COMPARISON_CELL_V3_SCHEMA_VERSION] = COMPARISON_CELL_V3_SCHEMA_VERSION
    subject_ref: ContractId
    dimension_id: NonEmptyStr
    value_decimal: Decimal | None = None
    unit: NonEmptyStr | None = None
    status: Literal["supported", "missing", "conflicted"]
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    reason_code: NonEmptyStr | None = None

    @field_validator("value_decimal", mode="before")
    @classmethod
    def _value_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("comparison values must use Decimal, not float")
        return value

    @field_validator("value_decimal")
    @classmethod
    def _value_is_finite(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("comparison Decimal value must be finite")
        return value

    @model_validator(mode="after")
    def _status_matches_support(self) -> "ComparisonCellV3":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Comparison cell Evidence IDs must be unique")
        if self.status == "supported" and (self.value_decimal is None or not self.evidence_ids):
            raise ValueError("supported comparison cell requires value and Evidence")
        if self.status == "missing" and self.value_decimal is not None:
            raise ValueError("missing comparison cell cannot carry a value")
        if self.status == "conflicted" and (
            self.value_decimal is not None or len(self.evidence_ids) < 2
        ):
            raise ValueError("conflicted comparison cell requires two Evidence refs and no value")
        if self.status != "supported" and self.reason_code is None:
            raise ValueError("non-supported comparison cell requires a reason code")
        return self


class ComparisonMatrixV3(ContractModel):
    schema_version: Literal[COMPARISON_MATRIX_V3_SCHEMA_VERSION] = (
        COMPARISON_MATRIX_V3_SCHEMA_VERSION
    )
    matrix_id: ContractId
    subject_refs: tuple[ContractId, ...] = Field(min_length=2, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    cells: tuple[ComparisonCellV3, ...] = Field(min_length=1, max_length=16_384)

    @model_validator(mode="after")
    def _matrix_is_complete(self) -> "ComparisonMatrixV3":
        if len(self.subject_refs) != len(set(self.subject_refs)):
            raise ValueError("Comparison matrix subjects must be unique")
        if len(self.dimension_ids) != len(set(self.dimension_ids)):
            raise ValueError("Comparison matrix dimensions must be unique")
        actual = {(cell.subject_ref, cell.dimension_id) for cell in self.cells}
        if len(actual) != len(self.cells):
            raise ValueError("Comparison matrix cells must be unique")
        expected = {
            (subject_ref, dimension_id)
            for subject_ref in self.subject_refs
            for dimension_id in self.dimension_ids
        }
        if actual != expected:
            raise ValueError("Comparison matrix requires a complete subject/dimension grid")
        return self


class VerifiedAnalysisSnapshotPayloadV3(ContractModel):
    """Hashable v3 payload validated through the complete v2 Claim closure."""

    verified_snapshot_id: ContractId
    revision: int = Field(default=1, ge=1)
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    analysis_input_ref: VersionedArtifactRefV1
    analysis_input: AnalysisInputV2
    candidate_set: AnalysisCandidateSetV2
    verification_result_ref: VersionedArtifactRefV1
    evidence_bundle_ref: VersionedArtifactRefV1
    sufficiency_decision_ref: VersionedArtifactRefV1
    analysis_directive_ref: VersionedArtifactRefV1
    verified_claims: tuple[VerifiedClaimV2, ...] = ()
    rejected_claims: tuple[ClaimRejectionV2, ...] = ()
    comparison_matrices: tuple[ComparisonMatrixV3, ...] = ()
    calculations: tuple[CalculationLineageV3, ...] = ()
    evidence_refs: tuple[EvidenceReferenceV2, ...] = ()
    limitations: tuple[NonEmptyStr, ...] = ()
    data_as_of: datetime | None = None

    @field_validator("analysis_input", mode="before")
    @classmethod
    def _revalidate_analysis_input_instance(cls, value: object) -> object:
        if isinstance(value, AnalysisInputV2):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @field_validator("candidate_set", mode="before")
    @classmethod
    def _revalidate_candidate_set_instance(cls, value: object) -> object:
        if isinstance(value, AnalysisCandidateSetV2):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @field_validator(
        "analysis_input_ref",
        "verification_result_ref",
        "evidence_bundle_ref",
        "sufficiency_decision_ref",
        "analysis_directive_ref",
        mode="before",
    )
    @classmethod
    def _normalize_versioned_ref_instances(cls, value: object) -> object:
        if isinstance(value, VersionedArtifactRefV1):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @model_validator(mode="after")
    def _versioned_artifacts_and_v2_semantics_are_closed(
        self,
    ) -> "VerifiedAnalysisSnapshotPayloadV3":
        expected_versions = (
            (
                self.analysis_input_ref,
                ANALYSIS_INPUT_V2_SCHEMA_VERSION,
                "Analysis Input",
            ),
            (
                self.evidence_bundle_ref,
                GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
                "Evidence Bundle",
            ),
            (
                self.sufficiency_decision_ref,
                EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION,
                "Evidence Sufficiency Decision",
            ),
            (
                self.analysis_directive_ref,
                ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
                "Analysis Directive",
            ),
            (
                self.verification_result_ref,
                ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION,
                "Analysis Verification",
            ),
        )
        for reference, expected_schema, label in expected_versions:
            if reference.artifact_schema_version != expected_schema:
                raise ValueError(f"{label} ref schema version must be {expected_schema}")

        if self.analysis_input_ref != self.analysis_input.to_ref():
            raise ValueError("Analysis Input ref must match the embedded artifact")
        recomputed = verify_analysis_facts_v3(
            self.analysis_input,
            self.candidate_set,
            revalidate=False,
        )
        if recomputed.outcome not in {"verified", "verified_with_limitations"}:
            raise ValueError("Verified Analysis requires a verified deterministic result")
        if self.verification_result_ref != recomputed.to_ref():
            raise ValueError("Verified Analysis Verification ref mismatch")
        if self.verified_claims != recomputed.verified_claims:
            raise ValueError("Verified Analysis Claims must equal deterministic verification")
        if self.rejected_claims != recomputed.rejected_claims:
            raise ValueError("Verified Analysis rejections must equal deterministic verification")
        if self.evidence_refs != recomputed.evidence_refs:
            raise ValueError("Verified Analysis Evidence must equal deterministic verification")
        if self.limitations != recomputed.limitations:
            raise ValueError("Verified Analysis limitations must equal deterministic verification")
        if self.data_as_of != recomputed.data_as_of:
            raise ValueError("Verified Analysis data_as_of must equal deterministic verification")
        if self.calculations or self.comparison_matrices:
            raise ValueError("fact-only Verified Analysis cannot carry calculations or matrices")
        input_ref_pairs = (
            (self.request_ref, self.analysis_input.request_ref, "request"),
            (self.plan_ref, self.analysis_input.plan_ref, "plan"),
            (self.scope_grant_ref, self.analysis_input.scope_grant_ref, "ScopeGrant"),
            (
                self.runtime_lineage_ref,
                self.analysis_input.runtime_lineage_ref,
                "runtime lineage",
            ),
            (
                self.evidence_bundle_ref,
                self.analysis_input.evidence_bundle_ref,
                "Evidence Bundle",
            ),
            (
                self.sufficiency_decision_ref,
                self.analysis_input.sufficiency_decision_ref,
                "Sufficiency Decision",
            ),
            (
                self.analysis_directive_ref,
                self.analysis_input.directive_ref,
                "Analysis Directive",
            ),
        )
        for actual, expected, label in input_ref_pairs:
            if isinstance(actual, VersionedArtifactRefV1) and isinstance(
                expected, VersionedArtifactRefV1
            ):
                matches = actual.model_dump() == expected.model_dump()
            else:
                matches = actual == expected
            if not matches:
                raise ValueError(f"Verified Analysis {label} closure mismatch")
        expected_data_as_of = self.analysis_input.evidence_data_as_of()
        if self.data_as_of != expected_data_as_of:
            raise ValueError("Verified Analysis data_as_of must equal governed Evidence")
        if not set(self.analysis_input.limitations) <= set(self.limitations):
            raise ValueError("Verified Analysis cannot drop Analysis Input limitations")
        self._validate_evidence_and_semantics()

        # Reuse, rather than fork, all v2 Claim/calculation/comparison closure
        # validation.  Only the three upstream refs are projected to their v2
        # compatibility shapes for this pure in-memory validation step.
        v2_calculations = tuple(
            CalculationLineageV2(
                calculation_id=item.calculation_id,
                formula_id=item.formula_id,
                input_evidence_ids=item.input_evidence_ids,
                result=str(item.result_decimal),
                unit=item.unit,
            )
            for item in self.calculations
        )
        v2_matrices = tuple(
            ComparisonMatrixV2(
                matrix_id=matrix.matrix_id,
                subject_refs=matrix.subject_refs,
                dimension_ids=matrix.dimension_ids,
                cells=tuple(
                    {
                        "subject_ref": cell.subject_ref,
                        "dimension_id": cell.dimension_id,
                        "value": (
                            str(cell.value_decimal) if cell.value_decimal is not None else None
                        ),
                        "unit": cell.unit,
                        "status": cell.status,
                        "evidence_ids": cell.evidence_ids,
                        "reason_code": cell.reason_code,
                    }
                    for cell in matrix.cells
                ),
            )
            for matrix in self.comparison_matrices
        )
        VerifiedAnalysisSnapshotPayloadV2(
            verified_snapshot_id=self.verified_snapshot_id,
            request_ref=self.request_ref,
            plan_ref=self.plan_ref,
            evidence_bundle_ref=ArtifactRef(
                artifact_id=self.evidence_bundle_ref.artifact_id,
                revision=self.evidence_bundle_ref.revision,
                artifact_hash=self.evidence_bundle_ref.artifact_hash,
            ),
            sufficiency_decision_ref=SufficiencyDecisionRef(
                decision_id=self.sufficiency_decision_ref.artifact_id,
                decision_hash=self.sufficiency_decision_ref.artifact_hash,
            ),
            directive_id=self.analysis_directive_ref.artifact_id,
            verified_claims=self.verified_claims,
            rejected_claims=self.rejected_claims,
            comparison_matrices=v2_matrices,
            calculations=v2_calculations,
            evidence_refs=self.evidence_refs,
            limitations=self.limitations,
            data_as_of=self.data_as_of,
        )
        return self

    def _validate_evidence_and_semantics(self) -> None:
        expected_evidence = {
            item.evidence_id: EvidenceReferenceV2(
                evidence_id=item.evidence_id,
                evidence_hash=item.evidence_hash,
                requirement_id=item.candidate.requirement_id,
            )
            for item in self.analysis_input.evidence.items
        }
        actual_evidence = {item.evidence_id: item for item in self.evidence_refs}
        if actual_evidence != expected_evidence:
            raise ValueError("Verified Analysis Evidence refs/hash must exactly match Bundle items")

        metric_definitions = {}
        dimension_definitions = {}
        for item in self.analysis_input.evidence.items:
            closure = item.candidate.content.semantic_closure
            metric_definitions.update(
                {
                    (definition.metric_id, definition.definition_version): definition
                    for definition in closure.metric_definitions
                }
            )
            dimension_definitions.update(
                {
                    (definition.dimension_id, definition.definition_version): definition
                    for definition in closure.dimension_definitions
                }
            )
        calculated_metric_ids = {
            definition.metric_id
            for definition in metric_definitions.values()
            if definition.availability not in {"disabled", "pending_owner_confirmation"}
        }
        for calculation in self.calculations:
            if calculation.formula_id not in calculated_metric_ids:
                raise ValueError(
                    "Calculation formula must resolve to an enabled Analysis Input metric definition"
                )
        allowed_dimension_ids = {
            definition.dimension_id
            for definition in dimension_definitions.values()
            if definition.availability not in {"disabled", "pending_owner_confirmation"}
        }
        for matrix in self.comparison_matrices:
            if not set(matrix.dimension_ids) <= allowed_dimension_ids:
                raise ValueError(
                    "Comparison dimensions must resolve to enabled Analysis Input definitions"
                )


class VerifiedAnalysisSnapshotV3(VerifiedAnalysisSnapshotPayloadV3):
    """Self-verifying immutable delivery source for the V2 analytics chain."""

    schema_version: Literal[VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION] = (
        VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "VerifiedAnalysisSnapshotV3":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = VerifiedAnalysisSnapshotPayloadV3(**values)
        return cls.model_construct(
            **payload.__dict__,
            schema_version=VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
            content_hash=canonical_sha256(payload),
        )

    @classmethod
    def create_from_analysis_input(
        cls,
        *,
        analysis_input: AnalysisInputV2,
        candidates: AnalysisCandidateSetV2,
        verification_result_ref: VersionedArtifactRefV1,
        **values: object,
    ) -> "VerifiedAnalysisSnapshotV3":
        """Create only from one resolved Evidence -> Analysis handoff."""

        resolved_input = AnalysisInputV2.model_validate(analysis_input.model_dump())
        resolved_candidates = AnalysisCandidateSetV2.model_validate(candidates.model_dump())
        verification = verify_analysis_facts_v3(
            resolved_input,
            resolved_candidates,
            revalidate=False,
        )
        resolved_verification_ref = VersionedArtifactRefV1.model_validate(
            verification_result_ref.model_dump(mode="python", round_trip=True)
        )
        if resolved_verification_ref != verification.to_ref():
            raise ValueError("Verified Analysis Verification ref mismatch")
        governed_fields = {
            "verified_claims",
            "rejected_claims",
            "comparison_matrices",
            "calculations",
            "evidence_refs",
            "limitations",
            "data_as_of",
            "verification_result_ref",
        }
        if governed_fields & values.keys():
            raise ValueError("Verified Analysis governed output fields are derived")
        values.update(
            request_ref=resolved_input.request_ref,
            plan_ref=resolved_input.plan_ref,
            scope_grant_ref=resolved_input.scope_grant_ref,
            runtime_lineage_ref=resolved_input.runtime_lineage_ref,
            analysis_input_ref=resolved_input.to_ref(),
            analysis_input=resolved_input,
            candidate_set=resolved_candidates,
            verification_result_ref=resolved_verification_ref,
            evidence_bundle_ref=resolved_input.evidence_bundle_ref,
            sufficiency_decision_ref=resolved_input.sufficiency_decision_ref,
            analysis_directive_ref=resolved_input.directive_ref,
            verified_claims=verification.verified_claims,
            rejected_claims=verification.rejected_claims,
            comparison_matrices=(),
            calculations=(),
            evidence_refs=verification.evidence_refs,
            limitations=verification.limitations,
            data_as_of=verification.data_as_of,
        )
        return cls.create(**values)

    @model_validator(mode="after")
    def _content_hash_matches_payload(self) -> "VerifiedAnalysisSnapshotV3":
        payload = VerifiedAnalysisSnapshotPayloadV3.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("verified Analysis snapshot v3 content hash mismatch")
        return self

    @property
    def snapshot_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.verified_snapshot_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )
