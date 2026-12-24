"""Unverified Analysis proposals produced from one closed Analysis input."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_serializer, model_validator

from app.domain.agent_run.claims import ClaimScopeV2, EvidenceReferenceV2, StatementKindV2
from app.domain.agent_run.execution_result_v2 import AnalyticsDimensionCoordinateV1
from app.domain.agent_run.execution_result import ArtifactRef, ScalarValue
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_STRATEGY_REF_SCHEMA_VERSION = "analysis-strategy-ref.v1"
CANDIDATE_CLAIM_SCHEMA_VERSION = "analysis-candidate-claim.v1"
ORDER_MONTHLY_FORMULA = "sales.order_monthly.v1"
ATTACHMENT_BLANK_COUNT_FORMULA = "table.blank_count.v1"
ATTACHMENT_TABLE_EVIDENCE_LIMITED = "ATTACHMENT_TABLE_EVIDENCE_LIMITED"
CANDIDATE_CALCULATION_SCHEMA_VERSION = "analysis-candidate-calculation.v1"
CANDIDATE_COMPARISON_CELL_SCHEMA_VERSION = "analysis-candidate-comparison-cell.v1"
CANDIDATE_COMPARISON_MATRIX_SCHEMA_VERSION = "analysis-candidate-comparison-matrix.v1"
ANALYSIS_BUDGET_USAGE_SCHEMA_VERSION = "analysis-budget-usage.v1"
ANALYSIS_CANDIDATE_SET_SCHEMA_VERSION = "analysis-candidate-set.v1"
ANALYSIS_CANDIDATE_FACT_V2_SCHEMA_VERSION = "analysis-candidate-fact.v2"
ANALYSIS_BUDGET_USAGE_V2_SCHEMA_VERSION = "analysis-budget-usage.v2"
ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION = "analysis-candidate-set.v2"
ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE = "ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE"

CandidateVerificationMode = Literal[
    "exact_scalar",
    "exact_excerpt",
    "comparison_cell",
    "registered_calculation",
    "semantic_entailment",
    "premise_bound_interpretation",
]


class AnalysisStrategyRefV1(ContractModel):
    schema_version: Literal[ANALYSIS_STRATEGY_REF_SCHEMA_VERSION] = (
        ANALYSIS_STRATEGY_REF_SCHEMA_VERSION
    )
    strategy_id: ContractId
    strategy_version: NonEmptyStr
    strategy_kind: NonEmptyStr
    implementation_revision: NonEmptyStr


def structural_analysis_strategy_ref_v2() -> AnalysisStrategyRefV1:
    """Canonical identity of the only approved fact-only V2 strategy."""

    return AnalysisStrategyRefV1(
        strategy_id="structural-evidence-analysis",
        strategy_version="v2",
        strategy_kind="deterministic_analytics_facts",
        implementation_revision="v1",
    )


class CandidateClaimV1(ContractModel):
    schema_version: Literal[CANDIDATE_CLAIM_SCHEMA_VERSION] = CANDIDATE_CLAIM_SCHEMA_VERSION
    claim_id: ContractId
    statement_kind: StatementKindV2
    text: str = Field(min_length=1, max_length=16_000)
    dimension_id: NonEmptyStr | None = None
    scope: ClaimScopeV2
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    verification_mode: CandidateVerificationMode
    metric_id: NonEmptyStr | None = None
    asserted_value: ScalarValue = None
    unit: NonEmptyStr | None = None
    calculation_ref: ContractId | None = None
    comparison_matrix_ref: ContractId | None = None
    premise_claim_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)

    @model_serializer(mode="wrap")
    def _serialize_optional_dimension(self, handler):
        payload = handler(self)
        if self.dimension_id is None:
            payload.pop("dimension_id", None)
        return payload

    @model_validator(mode="after")
    def _candidate_is_closed(self) -> "CandidateClaimV1":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Candidate Claim Evidence IDs must be unique")
        if len(self.premise_claim_ids) != len(set(self.premise_claim_ids)):
            raise ValueError("Candidate Claim premise IDs must be unique")
        if self.claim_id in self.premise_claim_ids:
            raise ValueError("Candidate Claim cannot use itself as a premise")
        if self.verification_mode == "exact_scalar" and (
            self.metric_id is None or self.asserted_value is None or not self.evidence_ids
        ):
            raise ValueError("exact scalar candidate requires metric, value and Evidence")
        if self.verification_mode == "exact_excerpt" and not self.evidence_ids:
            raise ValueError("exact excerpt candidate requires Evidence")
        if self.verification_mode == "comparison_cell" and self.comparison_matrix_ref is None:
            raise ValueError("comparison candidate requires a matrix ref")
        if self.verification_mode == "registered_calculation" and self.calculation_ref is None:
            raise ValueError("calculation candidate requires calculation ref")
        if self.verification_mode == "premise_bound_interpretation" and not self.premise_claim_ids:
            raise ValueError("interpretation candidate requires premises")
        return self


class CandidateCalculationV1(ContractModel):
    schema_version: Literal[CANDIDATE_CALCULATION_SCHEMA_VERSION] = (
        CANDIDATE_CALCULATION_SCHEMA_VERSION
    )
    calculation_id: ContractId
    formula_id: NonEmptyStr
    input_evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    result: ScalarValue
    unit: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _calculation_inputs_are_unique(self) -> "CandidateCalculationV1":
        if len(self.input_evidence_ids) != len(set(self.input_evidence_ids)):
            raise ValueError("Candidate calculation Evidence IDs must be unique")
        return self


CandidateCellStatus = Literal[
    "supported",
    "missing",
    "conflicted",
    "ambiguous_subject",
]


class CandidateComparisonCellV1(ContractModel):
    schema_version: Literal[CANDIDATE_COMPARISON_CELL_SCHEMA_VERSION] = (
        CANDIDATE_COMPARISON_CELL_SCHEMA_VERSION
    )
    subject_ref: ContractId
    dimension_id: NonEmptyStr
    value: ScalarValue = None
    unit: NonEmptyStr | None = None
    status: CandidateCellStatus
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _cell_is_closed(self) -> "CandidateComparisonCellV1":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("Candidate comparison Evidence IDs must be unique")
        if self.status == "supported" and (self.value is None or not self.evidence_ids):
            raise ValueError("supported candidate cell requires value and Evidence")
        if self.status == "missing" and (self.value is not None or self.evidence_ids):
            raise ValueError("missing candidate cell cannot carry value or Evidence")
        if self.status == "conflicted" and (self.value is not None or len(self.evidence_ids) < 2):
            raise ValueError("conflicted candidate cell requires multiple Evidence refs")
        if self.status == "ambiguous_subject" and (self.value is not None or not self.evidence_ids):
            raise ValueError("ambiguous candidate cell requires Evidence and no value")
        if self.status != "supported" and self.reason_code is None:
            raise ValueError("non-supported candidate cell requires a reason code")
        return self


class CandidateComparisonMatrixV1(ContractModel):
    schema_version: Literal[CANDIDATE_COMPARISON_MATRIX_SCHEMA_VERSION] = (
        CANDIDATE_COMPARISON_MATRIX_SCHEMA_VERSION
    )
    matrix_id: ContractId
    subject_refs: tuple[ContractId, ...] = Field(min_length=2, max_length=64)
    dimension_ids: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    cells: tuple[CandidateComparisonCellV1, ...] = Field(min_length=1, max_length=16_384)

    @model_validator(mode="after")
    def _matrix_is_complete(self) -> "CandidateComparisonMatrixV1":
        if len(self.subject_refs) != len(set(self.subject_refs)):
            raise ValueError("Candidate comparison subjects must be unique")
        if len(self.dimension_ids) != len(set(self.dimension_ids)):
            raise ValueError("Candidate comparison dimensions must be unique")
        actual = {(cell.subject_ref, cell.dimension_id) for cell in self.cells}
        expected = {
            (subject_ref, dimension_id)
            for subject_ref in self.subject_refs
            for dimension_id in self.dimension_ids
        }
        if len(actual) != len(self.cells) or actual != expected:
            raise ValueError("Candidate comparison requires a complete unique grid")
        return self


class AnalysisBudgetUsageV1(ContractModel):
    schema_version: Literal[ANALYSIS_BUDGET_USAGE_SCHEMA_VERSION] = (
        ANALYSIS_BUDGET_USAGE_SCHEMA_VERSION
    )
    required_claims: int = Field(ge=0)
    produced_claims: int = Field(ge=0)
    required_comparison_cells: int = Field(ge=0)
    produced_comparison_cells: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _usage_does_not_overproduce(self) -> "AnalysisBudgetUsageV1":
        if self.produced_claims > self.required_claims:
            raise ValueError("Analysis cannot produce more Claims than required")
        if self.produced_comparison_cells > self.required_comparison_cells:
            raise ValueError("Analysis cannot produce more cells than required")
        return self


CandidateSetOutcome = Literal[
    "ready",
    "ready_with_limitations",
    "budget_exceeded",
    "unsupported",
]


class AnalysisCandidateSetV1(ContractModel):
    schema_version: Literal[ANALYSIS_CANDIDATE_SET_SCHEMA_VERSION] = (
        ANALYSIS_CANDIDATE_SET_SCHEMA_VERSION
    )
    candidate_set_id: ContractId
    analysis_input_ref: ArtifactRef
    analysis_input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    strategy_ref: AnalysisStrategyRefV1
    outcome: CandidateSetOutcome
    claims: tuple[CandidateClaimV1, ...] = ()
    comparison_matrices: tuple[CandidateComparisonMatrixV1, ...] = ()
    calculations: tuple[CandidateCalculationV1, ...] = ()
    budget_usage: AnalysisBudgetUsageV1
    limitations: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _candidate_set_is_closed(self) -> "AnalysisCandidateSetV1":
        claim_ids = [claim.claim_id for claim in self.claims]
        matrix_ids = [matrix.matrix_id for matrix in self.comparison_matrices]
        calculation_ids = [item.calculation_id for item in self.calculations]
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("Analysis Candidate Claim IDs must be unique")
        if len(matrix_ids) != len(set(matrix_ids)):
            raise ValueError("Analysis Candidate Matrix IDs must be unique")
        if len(calculation_ids) != len(set(calculation_ids)):
            raise ValueError("Analysis Candidate Calculation IDs must be unique")
        if self.budget_usage.produced_claims != len(self.claims):
            raise ValueError("Analysis Candidate Claim count must match budget usage")
        produced_cells = sum(len(matrix.cells) for matrix in self.comparison_matrices)
        if self.budget_usage.produced_comparison_cells != produced_cells:
            raise ValueError("Analysis Candidate cell count must match budget usage")
        known_claims = set(claim_ids)
        known_matrices = set(matrix_ids)
        known_calculations = set(calculation_ids)
        for claim in self.claims:
            if (
                claim.comparison_matrix_ref is not None
                and claim.comparison_matrix_ref not in known_matrices
            ):
                raise ValueError("Candidate Claim references undeclared comparison matrix")
            if (
                claim.calculation_ref is not None
                and claim.calculation_ref not in known_calculations
            ):
                raise ValueError("Candidate Claim references undeclared calculation")
            if not set(claim.premise_claim_ids) <= known_claims:
                raise ValueError("Candidate Claim references undeclared premises")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis Candidate limitations must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis Candidate reason codes must be unique")
        if self.outcome in {"budget_exceeded", "unsupported"} and (
            self.claims or self.comparison_matrices or self.calculations
        ):
            raise ValueError("non-ready Candidate Set cannot carry partial output")
        if self.outcome == "ready_with_limitations" and not self.limitations:
            raise ValueError("limited Candidate Set requires limitations")
        if self.outcome == "ready" and self.limitations:
            raise ValueError("fully ready Candidate Set cannot carry limitations")
        return self

    @property
    def candidate_set_hash(self) -> str:
        return canonical_sha256(self)


class CandidateFactV2(ContractModel):
    """One unverified Decimal fact projected from an exact Evidence member."""

    schema_version: Literal[ANALYSIS_CANDIDATE_FACT_V2_SCHEMA_VERSION] = (
        ANALYSIS_CANDIDATE_FACT_V2_SCHEMA_VERSION
    )
    claim_id: ContractId
    text: str = Field(min_length=1, max_length=16_000)
    scope: ClaimScopeV2
    evidence_ref: EvidenceReferenceV2
    observation_id: ContractId
    observation_member_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    metric_id: ContractId
    metric_definition_version: NonEmptyStr
    value_decimal: Decimal
    unit_code: NonEmptyStr
    unit_semantics_status: Literal["confirmed", "unconfirmed", "not_applicable"]
    period_start: date
    period_end: date
    timezone: NonEmptyStr
    dimension_coordinates: tuple[AnalyticsDimensionCoordinateV1, ...] = Field(
        min_length=1,
        max_length=16,
    )
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    verification_mode: Literal["exact_analytics_observation"] = "exact_analytics_observation"

    @field_validator("value_decimal", mode="before")
    @classmethod
    def _decimal_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("Analysis fact values must use Decimal, not float")
        return value

    @model_validator(mode="after")
    def _fact_is_closed(self) -> "CandidateFactV2":
        if not self.value_decimal.is_finite():
            raise ValueError("Analysis fact Decimal value must be finite")
        if self.period_end < self.period_start:
            raise ValueError("Analysis fact period is invalid")
        if len(self.limitation_codes) != len(set(self.limitation_codes)):
            raise ValueError("Analysis fact limitations must be unique")
        if len({item.dimension_id for item in self.dimension_coordinates}) != len(
            self.dimension_coordinates
        ):
            raise ValueError("Analysis fact dimensions must be unique")
        if self.scope.period_start != self.period_start or self.scope.period_end != self.period_end:
            raise ValueError("Analysis fact scope period must equal the observation period")
        if self.unit_semantics_status == "unconfirmed" and not self.limitation_codes:
            raise ValueError("unconfirmed Analysis fact requires a limitation")
        return self


class AnalysisBudgetUsageV2(ContractModel):
    schema_version: Literal[ANALYSIS_BUDGET_USAGE_V2_SCHEMA_VERSION] = (
        ANALYSIS_BUDGET_USAGE_V2_SCHEMA_VERSION
    )
    required_claims: int = Field(ge=0)
    produced_claims: int = Field(ge=0)
    required_output_tokens: int = Field(ge=0)
    produced_output_tokens: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def _usage_is_bounded(self) -> "AnalysisBudgetUsageV2":
        if self.produced_claims > self.required_claims:
            raise ValueError("Analysis cannot produce more facts than required")
        if self.produced_output_tokens > self.required_output_tokens:
            raise ValueError("Analysis cannot produce more tokens than required")
        return self


class AnalysisCandidateSetV2(ContractModel):
    """Fact-only candidate set for the governed V2 analytics handoff."""

    schema_version: Literal[ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION] = (
        ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION
    )
    candidate_set_id: ContractId
    revision: int = Field(default=1, ge=1)
    analysis_input_ref: VersionedArtifactRefV1
    analysis_input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    strategy_ref: AnalysisStrategyRefV1
    outcome: CandidateSetOutcome
    facts: tuple[CandidateFactV2, ...] = Field(default_factory=tuple, max_length=1_024)
    budget_usage: AnalysisBudgetUsageV2
    limitations: tuple[NonEmptyStr, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _candidate_set_is_closed(self) -> "AnalysisCandidateSetV2":
        if len({item.claim_id for item in self.facts}) != len(self.facts):
            raise ValueError("Analysis V2 fact IDs must be unique")
        if self.budget_usage.produced_claims != len(self.facts):
            raise ValueError("Analysis V2 fact count must match budget usage")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("Analysis V2 limitations must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Analysis V2 reasons must be unique")
        if self.outcome in {"budget_exceeded", "unsupported"} and self.facts:
            raise ValueError("terminal Analysis V2 Candidate Set cannot carry partial facts")
        if self.outcome == "ready_with_limitations" and not self.limitations:
            raise ValueError("limited Analysis V2 Candidate Set requires limitations")
        if self.outcome == "ready" and self.limitations:
            raise ValueError("ready Analysis V2 Candidate Set cannot carry limitations")
        return self

    @property
    def candidate_set_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.candidate_set_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.candidate_set_hash,
        )


def analytics_fact_text(
    *,
    metric_id: str,
    metric_definition_version: str,
    period_start: date,
    value_decimal: Decimal,
    unit_code: str,
    unit_semantics_status: str,
) -> str:
    """Single deterministic statement template shared by proposer and verifier."""

    qualifier = " unit_semantics[unconfirmed]" if unit_semantics_status == "unconfirmed" else ""
    return (
        f"metric[{metric_id}@{metric_definition_version}] "
        f"period[{period_start:%Y-%m}] = {format(value_decimal, 'f')} "
        f"unit[{unit_code}]{qualifier}"
    )
