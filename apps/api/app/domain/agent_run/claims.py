"""Claim contracts; every numerical assertion must be traceable to evidence."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from app.domain.agent_run.analysis import SufficiencyDecisionRef
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    ScalarValue,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class AnalysisClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str = Field(default_factory=lambda: str(uuid4()))
    claim_type: Literal["numeric_fact", "comparison", "interpretation"]
    text: str
    metric_id: str | None = None
    numeric_value: float | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    data_as_of: datetime | None = None
    status: Literal["proposed", "verified", "rejected", "hypothesis", "limitation"] = "proposed"
    reason_code: str | None = None


class VerifiedAnalysisSnapshot(BaseModel):
    """Immutable delivery source; later presentation/report layers only read it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verified_snapshot_id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    verified_claims: list[AnalysisClaim]
    evidence_item_ids: list[str]
    kpis: list[dict] = Field(default_factory=list)
    chart_specs: list[dict] = Field(default_factory=list)
    table_previews: list[dict] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    data_as_of: datetime
    version: str = "vas-v1"
    content_hash: str


CLAIM_SCOPE_V2_SCHEMA_VERSION = "claim-scope.v2"
EVIDENCE_REFERENCE_V2_SCHEMA_VERSION = "analysis-evidence-reference.v2"
CALCULATION_LINEAGE_V2_SCHEMA_VERSION = "calculation-lineage.v2"
COMPARISON_CELL_V2_SCHEMA_VERSION = "comparison-cell.v2"
COMPARISON_MATRIX_V2_SCHEMA_VERSION = "comparison-matrix.v2"
VERIFIED_CLAIM_V2_SCHEMA_VERSION = "verified-claim.v2"
CLAIM_REJECTION_V2_SCHEMA_VERSION = "claim-rejection.v2"
VERIFIED_ANALYSIS_SNAPSHOT_V2_SCHEMA_VERSION = "verified-analysis-snapshot.v2"

StatementKindV2 = Literal[
    "fact",
    "calculation",
    "comparison",
    "inference",
    "recommendation",
]


class ClaimScopeV2(ContractModel):
    schema_version: Literal[CLAIM_SCOPE_V2_SCHEMA_VERSION] = CLAIM_SCOPE_V2_SCHEMA_VERSION
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    entity_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    period_start: date | None = None
    period_end: date | None = None
    data_as_of: datetime | None = None

    @field_validator("data_as_of")
    @classmethod
    def _data_as_of_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Claim data_as_of must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _scope_is_ordered_and_unique(self) -> "ClaimScopeV2":
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("Claim period_end must not precede period_start")
        if len(self.subject_refs) != len(set(self.subject_refs)):
            raise ValueError("Claim subject refs must be unique")
        if len(self.entity_refs) != len(set(self.entity_refs)):
            raise ValueError("Claim entity refs must be unique")
        return self


class EvidenceReferenceV2(ContractModel):
    """Claim-facing pointer; citation locators remain owned by Evidence."""

    schema_version: Literal[EVIDENCE_REFERENCE_V2_SCHEMA_VERSION] = (
        EVIDENCE_REFERENCE_V2_SCHEMA_VERSION
    )
    evidence_id: ContractId
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    requirement_id: ContractId


class CalculationLineageV2(ContractModel):
    schema_version: Literal[CALCULATION_LINEAGE_V2_SCHEMA_VERSION] = (
        CALCULATION_LINEAGE_V2_SCHEMA_VERSION
    )
    calculation_id: ContractId
    formula_id: NonEmptyStr
    input_evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    result: ScalarValue
    unit: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _inputs_are_unique(self) -> "CalculationLineageV2":
        if len(self.input_evidence_ids) != len(set(self.input_evidence_ids)):
            raise ValueError("Calculation input Evidence IDs must be unique")
        return self


class ComparisonCellV2(ContractModel):
    schema_version: Literal[COMPARISON_CELL_V2_SCHEMA_VERSION] = COMPARISON_CELL_V2_SCHEMA_VERSION
    subject_ref: ContractId
    dimension_id: NonEmptyStr
    value: ScalarValue = None
    unit: NonEmptyStr | None = None
    status: Literal["supported", "missing", "conflicted"]
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _status_matches_support(self) -> "ComparisonCellV2":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Comparison cell Evidence IDs must be unique")
        if self.status == "supported" and (self.value is None or not self.evidence_ids):
            raise ValueError("supported comparison cell requires value and Evidence")
        if self.status == "missing" and self.value is not None:
            raise ValueError("missing comparison cell cannot carry a value")
        if self.status == "conflicted" and (self.value is not None or len(self.evidence_ids) < 2):
            raise ValueError("conflicted comparison cell requires two Evidence refs and no value")
        if self.status != "supported" and self.reason_code is None:
            raise ValueError("non-supported comparison cell requires a reason code")
        return self


class ComparisonMatrixV2(ContractModel):
    schema_version: Literal[COMPARISON_MATRIX_V2_SCHEMA_VERSION] = (
        COMPARISON_MATRIX_V2_SCHEMA_VERSION
    )
    matrix_id: ContractId
    subject_refs: tuple[ContractId, ...] = Field(min_length=2, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    cells: tuple[ComparisonCellV2, ...] = Field(min_length=1, max_length=16_384)

    @model_validator(mode="after")
    def _matrix_is_complete(self) -> "ComparisonMatrixV2":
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


class VerifiedClaimV2(ContractModel):
    schema_version: Literal[VERIFIED_CLAIM_V2_SCHEMA_VERSION] = VERIFIED_CLAIM_V2_SCHEMA_VERSION
    claim_id: ContractId
    statement_kind: StatementKindV2
    text: str = Field(min_length=1, max_length=16_000)
    dimension_id: NonEmptyStr | None = None
    scope: ClaimScopeV2
    evidence_refs: tuple[EvidenceReferenceV2, ...] = Field(min_length=1, max_length=256)
    calculation_ref: ContractId | None = None
    comparison_matrix_ref: ContractId | None = None
    premise_claim_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    verification_reason_code: NonEmptyStr = "CLAIM_VERIFIED"

    @model_serializer(mode="wrap")
    def _serialize_optional_dimension(self, handler):
        payload = handler(self)
        if self.dimension_id is None:
            payload.pop("dimension_id", None)
        return payload

    @model_validator(mode="after")
    def _claim_is_evidence_bound(self) -> "VerifiedClaimV2":
        evidence_ids = [item.evidence_id for item in self.evidence_refs]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("Verified Claim Evidence refs must be unique")
        if self.statement_kind == "calculation" and self.calculation_ref is None:
            raise ValueError("calculation Claim requires calculation lineage")
        if self.statement_kind != "calculation" and self.calculation_ref is not None:
            raise ValueError("only calculation Claim may carry calculation lineage")
        if self.statement_kind == "comparison" and self.comparison_matrix_ref is None:
            raise ValueError("comparison Claim requires a comparison matrix")
        if self.statement_kind != "comparison" and self.comparison_matrix_ref is not None:
            raise ValueError("only comparison Claim may carry a comparison matrix")
        interpretation = self.statement_kind in {"inference", "recommendation"}
        if interpretation != bool(self.premise_claim_ids):
            raise ValueError(
                "inference/recommendation Claims require premises and factual Claims forbid them"
            )
        if len(self.premise_claim_ids) != len(set(self.premise_claim_ids)):
            raise ValueError("Claim premise IDs must be unique")
        if self.claim_id in self.premise_claim_ids:
            raise ValueError("Claim cannot use itself as a premise")
        return self


UnsupportedSummary = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)
]


class ClaimRejectionV2(ContractModel):
    schema_version: Literal[CLAIM_REJECTION_V2_SCHEMA_VERSION] = CLAIM_REJECTION_V2_SCHEMA_VERSION
    claim_id: ContractId
    statement_kind: StatementKindV2
    text: str = Field(min_length=1, max_length=16_000)
    reason_code: NonEmptyStr
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    unsupported_summary: UnsupportedSummary | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_summary(self, handler):
        value = handler(self)
        if self.unsupported_summary is None:
            value.pop("unsupported_summary", None)
        return value

    @model_validator(mode="after")
    def _evidence_ids_are_unique(self) -> "ClaimRejectionV2":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Rejected Claim Evidence IDs must be unique")
        return self


class VerifiedAnalysisSnapshotPayloadV2(ContractModel):
    """Hashable payload from which the closed v2 snapshot is created."""

    verified_snapshot_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    evidence_bundle_ref: ArtifactRef
    sufficiency_decision_ref: SufficiencyDecisionRef
    directive_id: ContractId
    verified_claims: tuple[VerifiedClaimV2, ...] = ()
    rejected_claims: tuple[ClaimRejectionV2, ...] = ()
    comparison_matrices: tuple[ComparisonMatrixV2, ...] = ()
    calculations: tuple[CalculationLineageV2, ...] = ()
    evidence_refs: tuple[EvidenceReferenceV2, ...] = ()
    limitations: tuple[NonEmptyStr, ...] = ()
    data_as_of: datetime | None = None

    @field_validator("data_as_of")
    @classmethod
    def _snapshot_time_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Analysis snapshot data_as_of must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _payload_is_closed(self) -> "VerifiedAnalysisSnapshotPayloadV2":
        declared_refs = {item.evidence_id: item for item in self.evidence_refs}
        if len(declared_refs) != len(self.evidence_refs):
            raise ValueError("Analysis snapshot Evidence refs must be unique")
        calculation_ids = {item.calculation_id for item in self.calculations}
        if len(calculation_ids) != len(self.calculations):
            raise ValueError("Analysis snapshot calculation IDs must be unique")
        matrix_ids = {item.matrix_id for item in self.comparison_matrices}
        if len(matrix_ids) != len(self.comparison_matrices):
            raise ValueError("Analysis snapshot comparison matrix IDs must be unique")
        claim_ids = {item.claim_id for item in self.verified_claims}
        if len(claim_ids) != len(self.verified_claims):
            raise ValueError("Analysis snapshot verified Claim IDs must be unique")
        rejected_ids = {item.claim_id for item in self.rejected_claims}
        if len(rejected_ids) != len(self.rejected_claims) or claim_ids & rejected_ids:
            raise ValueError("verified and rejected Claim IDs must be disjoint and unique")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis snapshot limitations must be unique")
        if not self.verified_claims and not self.comparison_matrices:
            raise ValueError("verified Analysis snapshot requires verified output")

        used_evidence: set[str] = set()
        for claim in self.verified_claims:
            for reference in claim.evidence_refs:
                declared = declared_refs.get(reference.evidence_id)
                if declared is None or declared != reference:
                    raise ValueError("verified Claim references undeclared Evidence")
                used_evidence.add(reference.evidence_id)
            if claim.calculation_ref is not None and claim.calculation_ref not in calculation_ids:
                raise ValueError("verified Claim references undeclared calculation")
            if (
                claim.comparison_matrix_ref is not None
                and claim.comparison_matrix_ref not in matrix_ids
            ):
                raise ValueError("verified Claim references undeclared comparison matrix")
            if not set(claim.premise_claim_ids) <= claim_ids:
                raise ValueError("verified Claim references undeclared premises")
        for calculation in self.calculations:
            used_evidence.update(calculation.input_evidence_ids)
        for matrix in self.comparison_matrices:
            for cell in matrix.cells:
                used_evidence.update(cell.evidence_ids)
        if not used_evidence <= set(declared_refs):
            raise ValueError("Analysis output references undeclared Evidence")
        if _claim_premise_cycle(self.verified_claims):
            raise ValueError("verified Claim premise graph must be acyclic")
        if self.data_as_of is None and "ANALYSIS_DATA_AS_OF_UNKNOWN" not in self.limitations:
            raise ValueError("unknown snapshot data_as_of requires an explicit limitation")
        return self


class VerifiedAnalysisSnapshotV2(VerifiedAnalysisSnapshotPayloadV2):
    schema_version: Literal[VERIFIED_ANALYSIS_SNAPSHOT_V2_SCHEMA_VERSION] = (
        VERIFIED_ANALYSIS_SNAPSHOT_V2_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values) -> "VerifiedAnalysisSnapshotV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = VerifiedAnalysisSnapshotPayloadV2(**values)
        return cls(
            **payload.model_dump(),
            content_hash=canonical_sha256(payload),
        )

    @model_validator(mode="after")
    def _content_hash_matches_payload(self) -> "VerifiedAnalysisSnapshotV2":
        payload = VerifiedAnalysisSnapshotPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("verified Analysis snapshot content hash mismatch")
        return self

    @property
    def snapshot_hash(self) -> str:
        return canonical_sha256(self)


def _claim_premise_cycle(claims: tuple[VerifiedClaimV2, ...]) -> bool:
    indegree = {claim.claim_id: len(claim.premise_claim_ids) for claim in claims}
    dependents: dict[str, list[str]] = {claim_id: [] for claim_id in indegree}
    for claim in claims:
        for premise_id in claim.premise_claim_ids:
            dependents[premise_id].append(claim.claim_id)
    ready = [claim_id for claim_id, degree in indegree.items() if degree == 0]
    processed = 0
    while ready:
        premise_id = ready.pop()
        processed += 1
        for dependent_id in dependents[premise_id]:
            indegree[dependent_id] -= 1
            if indegree[dependent_id] == 0:
                ready.append(dependent_id)
    return processed != len(indegree)
