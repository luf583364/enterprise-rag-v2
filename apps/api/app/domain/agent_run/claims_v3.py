"""Verified Analysis snapshot v3 with version-closed upstream artifacts.

V3 deliberately reuses the v2 Claim, calculation, comparison, rejection and
Evidence-reference value objects.  It changes only the upstream artifact
closure and snapshot identity.  In particular, formal CalculationLineageV2
remains Analysis-owned and is never projected from an Execution payload.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import SufficiencyDecisionRef
from app.domain.agent_run.analysis_input_v2 import (
    ANALYSIS_INPUT_V2_SCHEMA_VERSION,
    AnalysisInputV2,
)
from app.domain.agent_run.analysis_input_v3 import (
    AnalysisInput,
    AnalysisInputV3,
    revalidate_analysis_input,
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
from app.domain.analytics.monthly_summary import (
    PREFIX as MONTHLY_SUMMARY_PREFIX,
    HALF_PREFIX,
    SALES_METRICS,
    monthly_statistics,
    calendar_half_statistics,
)

GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION = "governed-evidence-bundle.v2"
EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION = "evidence-sufficiency-decision.v2"
ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION = "analysis-directive.v2"
VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION = "verified-analysis-snapshot.v3"
CALCULATION_LINEAGE_V3_SCHEMA_VERSION = "calculation-lineage.v3"
COMPARISON_CELL_V3_SCHEMA_VERSION = "comparison-cell.v3"
COMPARISON_MATRIX_V3_SCHEMA_VERSION = "comparison-matrix.v3"

_AMOUNT_PERIOD_SUM_METRIC_IDS = frozenset({"sales_amount_total", "sales_actual_payable_total"})
_PERIOD_SUM_METRIC_IDS = _AMOUNT_PERIOD_SUM_METRIC_IDS | {
    "sales_order_count",
    "shipment_count",
    "delivery_quantity_total",
}
PERIOD_ABSOLUTE_CHANGE_FORMULA_ID = "period_absolute_change"
PERIOD_PERCENT_CHANGE_FORMULA_ID = "period_percent_change"
PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE = "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE"
_PERIOD_COMPARISON_FORMULA_IDS = frozenset(
    {PERIOD_ABSOLUTE_CHANGE_FORMULA_ID, PERIOD_PERCENT_CHANGE_FORMULA_ID}
)
_PERCENT_QUANTUM = Decimal("0.0001")

__all__ = [
    "ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION",
    "ANALYSIS_INPUT_V2_SCHEMA_VERSION",
    "CALCULATION_LINEAGE_V3_SCHEMA_VERSION",
    "COMPARISON_CELL_V3_SCHEMA_VERSION",
    "COMPARISON_MATRIX_V3_SCHEMA_VERSION",
    "EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION",
    "GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION",
    "PERIOD_ABSOLUTE_CHANGE_FORMULA_ID",
    "PERIOD_PERCENT_CHANGE_FORMULA_ID",
    "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE",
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
    calculation_kind: Literal["registered_formula", "period_sum"] = "registered_formula"
    formula_id: NonEmptyStr
    input_evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)
    input_observation_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    input_observation_kind: Literal["source_fact", "calculated"] | None = None
    input_observation_hashes: tuple[str, ...] = Field(default_factory=tuple, max_length=256)
    result_decimal: Decimal
    unit: NonEmptyStr | None = None

    @field_validator("input_observation_hashes")
    @classmethod
    def _observation_hashes_are_sha256(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(
            len(value) != 64 or any(char not in "0123456789abcdef" for char in value)
            for value in values
        ):
            raise ValueError("Calculation input observation hashes must be lowercase SHA-256")
        return values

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
        if self.calculation_kind == "registered_formula":
            if (
                self.input_observation_refs
                or self.input_observation_hashes
                or self.input_observation_kind is not None
            ):
                raise ValueError("registered formula lineage cannot carry observation members")
            return self
        if not self.input_observation_refs or not self.input_observation_hashes:
            raise ValueError("period_sum requires input observation refs and hashes")
        if self.input_observation_kind is None:
            raise ValueError("period_sum requires one exact input observation kind")
        if not (
            len(self.input_evidence_ids)
            == len(self.input_observation_refs)
            == len(self.input_observation_hashes)
        ):
            raise ValueError("period_sum input Evidence, observation refs, and hashes must align")
        if len(self.input_observation_refs) != len(set(self.input_observation_refs)):
            raise ValueError("Calculation input observation refs must be unique")
        if len(self.input_observation_hashes) != len(set(self.input_observation_hashes)):
            raise ValueError("Calculation input observation hashes must be unique")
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
    analysis_input: AnalysisInput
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
        if isinstance(value, (AnalysisInputV2, AnalysisInputV3)):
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
                self.analysis_input.schema_version,
                "Analysis Input",
            ),
            (
                self.evidence_bundle_ref,
                self.analysis_input.evidence.schema_version,
                "Evidence Bundle",
            ),
            (
                self.sufficiency_decision_ref,
                self.analysis_input.sufficiency_decision.schema_version,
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
        expected_limitations = _comparison_limitations(
            recomputed.limitations,
            self.calculations,
        )
        if self.limitations != expected_limitations:
            raise ValueError("Verified Analysis limitations must equal deterministic verification")
        if self.data_as_of != recomputed.data_as_of:
            raise ValueError("Verified Analysis data_as_of must equal deterministic verification")
        if self.comparison_matrices:
            raise ValueError("fact-only Verified Analysis cannot carry comparison matrices")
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
        comparison_calculations = tuple(
            item
            for item in self.calculations
            if item.calculation_kind == "registered_formula"
            and not item.formula_id.startswith((MONTHLY_SUMMARY_PREFIX, HALF_PREFIX))
        )
        if comparison_calculations:
            if any(
                item.formula_id not in _PERIOD_COMPARISON_FORMULA_IDS
                for item in comparison_calculations
            ):
                raise ValueError(
                    "fact-only Verified Analysis rejects unapproved registered calculations"
                )
            self._validate_period_comparison(comparison_calculations)
        for calculation in self.calculations:
            if calculation.calculation_kind == "registered_formula":
                if (
                    calculation.formula_id not in _PERIOD_COMPARISON_FORMULA_IDS
                    and not calculation.formula_id.startswith((MONTHLY_SUMMARY_PREFIX, HALF_PREFIX))
                ):
                    raise ValueError("registered Analysis formula is not approved")
                continue
            if calculation.formula_id not in calculated_metric_ids:
                raise ValueError(
                    "Calculation formula must resolve to an enabled Analysis Input metric definition"
                )
            self._validate_period_sum(calculation)
        summary_calculations = tuple(
            item
            for item in self.calculations
            if item.formula_id.startswith((MONTHLY_SUMMARY_PREFIX, HALF_PREFIX))
        )
        if summary_calculations:
            self._validate_monthly_summary(summary_calculations)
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

    def _validate_monthly_summary(self, calculations: tuple[CalculationLineageV3, ...]) -> None:
        anchors = tuple(item for item in self.calculations if item.calculation_kind == "period_sum")
        if len(anchors) != 1 or anchors[0].formula_id not in SALES_METRICS:
            raise ValueError("monthly summary requires one approved sales period_sum anchor")
        anchor = anchors[0]
        evidence = {item.evidence_id: item for item in self.analysis_input.evidence.items}
        observations = tuple(
            evidence[item].candidate.content.observation for item in anchor.input_evidence_ids
        )
        if any(item.report_window is not None for item in observations):
            raise ValueError("monthly summary cannot reinterpret report comparison windows")
        expected = monthly_statistics(
            tuple((item.period_start, item.value_decimal) for item in observations),
            unit=anchor.unit,
        )
        if self.analysis_input.directive.period_comparison == "calendar_halves":
            expected += calendar_half_statistics(
                tuple((item.period_start, item.value_decimal) for item in observations),
                unit=anchor.unit,
            )
        actual = tuple(
            (item.formula_id, item.result_decimal, item.unit, item.input_evidence_ids)
            for item in calculations
        )
        required = tuple(
            (item.formula_id, item.value, item.unit, anchor.input_evidence_ids) for item in expected
        )
        if actual != required or any(
            item.calculation_kind != "registered_formula" for item in calculations
        ):
            raise ValueError(
                "monthly summary calculations must exactly match verified monthly Evidence"
            )

    def _validate_period_sum(self, calculation: CalculationLineageV3) -> None:
        evidence_by_id = {item.evidence_id: item for item in self.analysis_input.evidence.items}
        try:
            calculation_items = tuple(
                evidence_by_id[item] for item in calculation.input_evidence_ids
            )
        except KeyError as exc:
            raise ValueError("period_sum Evidence does not resolve in the governed Bundle") from exc
        report_windows = tuple(
            item.candidate.content.observation.report_window for item in calculation_items
        )
        if any(window is not None for window in report_windows):
            self._validate_report_window_period_sum(calculation, calculation_items)
            return

        coverage = tuple(
            item
            for item in self.analysis_input.evidence.requirement_coverage
            if item.metric_id == calculation.formula_id
        )
        if len(coverage) != 1:
            raise ValueError("period_sum requires exactly one requested metric coverage")
        requirement = coverage[0]
        if requirement.status not in {"covered", "limited"}:
            raise ValueError("period_sum requires complete requested monthly Evidence coverage")
        requested_evidence_ids = tuple(requirement.matching_item_ids)
        if set(requested_evidence_ids) != set(
            (*requirement.qualified_item_ids, *requirement.limited_item_ids)
        ):
            raise ValueError("period_sum cannot include mismatched or unclassified Evidence")
        try:
            requested_items = tuple(evidence_by_id[item] for item in requested_evidence_ids)
        except KeyError as exc:
            raise ValueError("period_sum Evidence does not resolve in the governed Bundle") from exc
        ordered = tuple(
            sorted(
                requested_items,
                key=lambda item: (
                    item.candidate.content.observation.period_start,
                    item.candidate.content.observation.observation_id,
                ),
            )
        )
        observations = tuple(item.candidate.content.observation for item in ordered)
        if not observations:
            raise ValueError("period_sum requires monthly Evidence observations")
        source_query_refs = self._coverage_source_query_refs(requirement)
        if any(
            observation.metric_id != calculation.formula_id
            or observation.metric_definition_version != requirement.metric_definition_version
            or observation.source_query_ref not in source_query_refs
            or tuple(observation.filter_policy_refs)
            != tuple(requirement.required_filter_policy_refs)
            or observation.null_state != "present"
            or observation.value_decimal is None
            for observation in observations
        ):
            raise ValueError(
                "period_sum inputs must share metric, QuerySpec, status policy, and Decimal values"
            )
        source_closures = {
            (
                tuple(item.candidate.content.semantic_closure.data_profile_refs),
                tuple(
                    binding.to_ref()
                    for binding in item.candidate.content.semantic_closure.source_bindings
                ),
            )
            for item in ordered
        }
        if len(source_closures) != 1:
            raise ValueError("period_sum inputs must share one exact governed source")
        observation_kinds = {item.observation_kind for item in observations}
        if observation_kinds != {calculation.input_observation_kind}:
            raise ValueError("period_sum input observation kind mismatch")
        expected_periods = _complete_month_periods(
            requirement.required_period_start,
            requirement.required_period_end,
        )
        actual_periods = tuple((item.period_start, item.period_end) for item in observations)
        if actual_periods != expected_periods:
            raise ValueError("period_sum requires complete requested monthly coverage")
        expected_evidence_ids = tuple(item.evidence_id for item in ordered)
        expected_observation_refs = tuple(item.observation_id for item in observations)
        expected_observation_hashes = tuple(
            item.candidate.observation_member_hash for item in ordered
        )
        if calculation.input_evidence_ids != expected_evidence_ids:
            raise ValueError("period_sum Evidence refs must preserve deterministic month order")
        if calculation.input_observation_refs != expected_observation_refs:
            raise ValueError("period_sum observation refs must preserve deterministic month order")
        if calculation.input_observation_hashes != expected_observation_hashes:
            raise ValueError("period_sum observation hashes must match governed Evidence")
        expected_unit = _period_sum_unit(calculation.formula_id, observations[0].unit_code)
        if calculation.unit != expected_unit:
            raise ValueError("period_sum unit does not match the governed metric semantics")
        expected_result = sum(
            (item.value_decimal for item in observations if item.value_decimal is not None),
            Decimal("0"),
        )
        if calculation.result_decimal != expected_result:
            raise ValueError("period_sum result must equal the exact Decimal observation sum")

    def _validate_report_window_period_sum(
        self,
        calculation: CalculationLineageV3,
        requested_items: tuple[object, ...],
    ) -> None:
        """Validate an exact report-role sum without weakening the legacy month rule."""

        observations = tuple(item.candidate.content.observation for item in requested_items)
        if not observations or any(item.report_window is None for item in observations):
            raise ValueError("report period_sum requires report windows on every input")
        windows = tuple(item.report_window for item in observations)
        if any(
            item.metric_id != calculation.formula_id
            or item.null_state != "present"
            or item.value_decimal is None
            for item in observations
        ):
            raise ValueError("report period_sum requires present values for one metric")
        first = windows[0]
        assert first is not None
        allowed_roles = {"primary", "previous_period"}
        if getattr(first, "schema_version", None) == "analytics-report-window.v2":
            allowed_roles.add("year_over_year")
        if first.window_role not in allowed_roles:
            raise ValueError("report period_sum accepts only primary or previous_period windows")
        if any(
            window is None
            or window.window_role != first.window_role
            or window.report_request_plan_ref != first.report_request_plan_ref
            or window.period_type != first.period_type
            or window.point_count != first.point_count
            or window.timezone != first.timezone
            for window in windows
        ):
            raise ValueError("report period_sum inputs must share one verified report role")

        ordered = tuple(
            sorted(
                requested_items,
                key=lambda item: item.candidate.content.observation.report_window.point_index,
            )
        )
        ordered_observations = tuple(item.candidate.content.observation for item in ordered)
        ordered_windows = tuple(item.report_window for item in ordered_observations)
        if tuple(item.point_index for item in ordered_windows) != tuple(range(first.point_count)):
            raise ValueError("report period_sum requires every report point exactly once")
        if any(
            left.end_at_exclusive != right.start_at
            for left, right in zip(ordered_windows, ordered_windows[1:])
        ):
            raise ValueError("report period_sum windows must be non-overlapping and contiguous")

        same_role_items = tuple(
            item
            for item in self.analysis_input.evidence.items
            if item.candidate.content.observation.metric_id == calculation.formula_id
            and item.candidate.content.observation.report_window is not None
            and item.candidate.content.observation.report_window.window_role == first.window_role
        )
        if {item.evidence_id for item in ordered} != {item.evidence_id for item in same_role_items}:
            raise ValueError("report period_sum must close the complete verified role")
        coverage_by_evidence = {
            evidence_id: coverage
            for coverage in self.analysis_input.evidence.requirement_coverage
            for evidence_id in coverage.matching_item_ids
        }
        if any(
            item.evidence_id not in coverage_by_evidence
            or coverage_by_evidence[item.evidence_id].status not in {"covered", "limited"}
            or item.evidence_id
            not in {
                *coverage_by_evidence[item.evidence_id].qualified_item_ids,
                *coverage_by_evidence[item.evidence_id].limited_item_ids,
            }
            for item in ordered
        ):
            raise ValueError("report period_sum requires classified Evidence coverage")
        source_closures = {
            (
                tuple(item.candidate.content.semantic_closure.data_profile_refs),
                tuple(
                    binding.to_ref()
                    for binding in item.candidate.content.semantic_closure.source_bindings
                ),
            )
            for item in ordered
        }
        if len(source_closures) != 1:
            raise ValueError("report period_sum inputs must share one exact governed source")
        if {item.observation_kind for item in ordered_observations} != {
            calculation.input_observation_kind
        }:
            raise ValueError("report period_sum input observation kind mismatch")
        expected_evidence_ids = tuple(item.evidence_id for item in ordered)
        expected_observation_refs = tuple(item.observation_id for item in ordered_observations)
        expected_observation_hashes = tuple(
            item.candidate.observation_member_hash for item in ordered
        )
        if calculation.input_evidence_ids != expected_evidence_ids:
            raise ValueError("report period_sum Evidence refs must preserve point order")
        if calculation.input_observation_refs != expected_observation_refs:
            raise ValueError("report period_sum observation refs must preserve point order")
        if calculation.input_observation_hashes != expected_observation_hashes:
            raise ValueError("report period_sum observation hashes must match governed Evidence")
        expected_unit = _period_sum_unit(calculation.formula_id, ordered_observations[0].unit_code)
        if calculation.unit != expected_unit:
            raise ValueError("report period_sum unit does not match metric semantics")
        expected_result = sum(
            (item.value_decimal for item in ordered_observations if item.value_decimal is not None),
            Decimal("0"),
        )
        if calculation.result_decimal != expected_result:
            raise ValueError("report period_sum result must equal the exact Decimal point sum")

    def _validate_period_comparison(
        self,
        calculations: tuple[CalculationLineageV3, ...],
    ) -> None:
        by_formula = {item.formula_id: item for item in calculations}
        if len(by_formula) != len(calculations):
            raise ValueError("period comparison formulas must be unique")
        if PERIOD_ABSOLUTE_CHANGE_FORMULA_ID not in by_formula:
            raise ValueError("period comparison requires an absolute change")
        if not set(by_formula) <= _PERIOD_COMPARISON_FORMULA_IDS:
            raise ValueError("period comparison formula is not approved")
        evidence_ids = by_formula[PERIOD_ABSOLUTE_CHANGE_FORMULA_ID].input_evidence_ids
        if len(evidence_ids) != 2 or any(
            item.input_evidence_ids != evidence_ids for item in calculations
        ):
            raise ValueError("period comparison requires the same two ordered Evidence inputs")
        evidence_by_id = {item.evidence_id: item for item in self.analysis_input.evidence.items}
        try:
            evidence = tuple(evidence_by_id[item] for item in evidence_ids)
        except KeyError as exc:
            raise ValueError("period comparison Evidence does not resolve") from exc
        observations = tuple(item.candidate.content.observation for item in evidence)
        baseline, current = observations
        if any(item.null_state != "present" or item.value_decimal is None for item in observations):
            raise ValueError("period comparison requires present Decimal observations")
        if not baseline.period_start < current.period_start:
            raise ValueError("period comparison Evidence must preserve baseline/current order")
        is_report_v2 = all(
            getattr(item.report_window, "schema_version", None) == "analytics-report-window.v2"
            for item in observations
        )
        if is_report_v2:
            previous, primary = (item.report_window for item in observations)
            if (
                previous.window_role not in {"previous_period", "year_over_year"}
                or primary.window_role != "primary"
                or previous.report_request_plan_ref != primary.report_request_plan_ref
                or previous.end_at_exclusive > primary.start_at
                or any(
                    window.point_count != 1 or window.point_index != 0
                    for window in (previous, primary)
                )
            ):
                raise ValueError("V2 comparison requires two exact ordered periods from one report")
        elif any(
            item.period_start.day != 1 or item.period_end != _month_end(item.period_start)
            for item in observations
        ):
            raise ValueError("period comparison requires complete natural months")
        same_source_query = baseline.source_query_ref == current.source_query_ref
        if isinstance(self.analysis_input, AnalysisInputV3):
            coverage = tuple(
                item
                for item in self.analysis_input.evidence.requirement_coverage
                if item.metric_id == baseline.metric_id
            )
            if (
                len(coverage) != 1
                or coverage[0].status not in {"covered", "limited"}
                or not set(evidence_ids) <= set(coverage[0].matching_item_ids)
            ):
                raise ValueError("period comparison requires one verified source coverage group")
            sources = self._coverage_source_query_refs(coverage[0])
            same_source_query = all(item.source_query_ref in sources for item in observations)
        if (
            baseline.metric_id != current.metric_id
            or baseline.metric_definition_version != current.metric_definition_version
            or (not is_report_v2 and not same_source_query)
            or baseline.filter_policy_refs != current.filter_policy_refs
            or baseline.unit_code != current.unit_code
            or baseline.unit_semantics_status != current.unit_semantics_status
            or baseline.timezone != current.timezone
        ):
            raise ValueError(
                "period comparison inputs must share metric, QuerySpec, status, unit, and timezone"
            )
        source_closures = {
            (
                tuple(item.candidate.content.semantic_closure.data_profile_refs),
                tuple(
                    binding.to_ref()
                    for binding in item.candidate.content.semantic_closure.source_bindings
                ),
            )
            for item in evidence
        }
        if len(source_closures) != 1:
            raise ValueError("period comparison inputs must share one governed source")
        assert baseline.value_decimal is not None
        assert current.value_decimal is not None
        expected_delta = current.value_decimal - baseline.value_decimal
        absolute = by_formula[PERIOD_ABSOLUTE_CHANGE_FORMULA_ID]
        expected_unit = _period_sum_unit(baseline.metric_id, baseline.unit_code)
        if absolute.result_decimal != expected_delta or absolute.unit != expected_unit:
            raise ValueError("period absolute change does not match governed observations")
        percent = by_formula.get(PERIOD_PERCENT_CHANGE_FORMULA_ID)
        if baseline.value_decimal == 0:
            if percent is not None:
                raise ValueError("zero baseline cannot produce a percent change")
            return
        if percent is None:
            raise ValueError("non-zero baseline requires a percent change")
        expected_percent = (expected_delta / baseline.value_decimal * Decimal("100")).quantize(
            _PERCENT_QUANTUM, rounding=ROUND_HALF_UP
        )
        if percent.result_decimal != expected_percent or percent.unit != "percent":
            raise ValueError("period percent change does not match governed observations")

    def _coverage_source_query_refs(self, requirement) -> tuple[VersionedArtifactRefV1, ...]:
        if isinstance(self.analysis_input, AnalysisInputV2):
            return (requirement.source_query_ref,)
        # BundleV3 already proved this ordered group has one exact governed source.
        expected = tuple(
            spec.to_ref()
            for spec in self.analysis_input.evidence.query_specs
            if requirement.metric_id in spec.metric_ids
        )
        if requirement.source_query_refs != expected:
            raise ValueError("Analysis coverage sources must equal the verified QuerySpec group")
        return expected


class VerifiedAnalysisSnapshotV3(VerifiedAnalysisSnapshotPayloadV3):
    """Self-verifying immutable delivery source for governed analytics."""

    schema_version: Literal[VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION] = (
        VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "VerifiedAnalysisSnapshotV3":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = VerifiedAnalysisSnapshotPayloadV3(**values)
        if isinstance(payload.analysis_input, AnalysisInputV3):
            return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))
        return cls.model_construct(
            **payload.__dict__,
            schema_version=VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
            content_hash=canonical_sha256(payload),
        )

    @classmethod
    def create_from_analysis_input(
        cls,
        *,
        analysis_input: AnalysisInput,
        candidates: AnalysisCandidateSetV2,
        verification_result_ref: VersionedArtifactRefV1,
        **values: object,
    ) -> "VerifiedAnalysisSnapshotV3":
        """Create only from one resolved Evidence -> Analysis handoff."""

        resolved_input = revalidate_analysis_input(analysis_input)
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


def _complete_month_periods(
    period_start: date,
    period_end: date,
) -> tuple[tuple[date, date], ...]:
    if period_start.day != 1 or period_end < period_start:
        raise ValueError("period_sum requires complete natural-month boundaries")
    exclusive_end = period_end + timedelta(days=1)
    if exclusive_end.day != 1:
        raise ValueError("period_sum coverage end must be the final natural-month day")
    periods = []
    cursor = period_start
    while cursor < exclusive_end:
        following = cursor.replace(
            year=cursor.year + (1 if cursor.month == 12 else 0),
            month=1 if cursor.month == 12 else cursor.month + 1,
            day=1,
        )
        periods.append((cursor, following - timedelta(days=1)))
        cursor = following
    if cursor != exclusive_end:
        raise ValueError("period_sum requested period must end on a natural-month boundary")
    return tuple(periods)


def _comparison_limitations(
    verified_limitations: tuple[str, ...],
    calculations: tuple[CalculationLineageV3, ...],
) -> tuple[str, ...]:
    formulas = {item.formula_id for item in calculations}
    if (
        PERIOD_ABSOLUTE_CHANGE_FORMULA_ID in formulas
        and PERIOD_PERCENT_CHANGE_FORMULA_ID not in formulas
    ):
        return tuple(
            dict.fromkeys(
                (
                    *verified_limitations,
                    PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE,
                )
            )
        )
    return verified_limitations


def _month_end(period_start: date) -> date:
    following = period_start.replace(
        year=period_start.year + (1 if period_start.month == 12 else 0),
        month=1 if period_start.month == 12 else period_start.month + 1,
        day=1,
    )
    return following - timedelta(days=1)


def _period_sum_unit(metric_id: str, source_unit: str) -> str | None:
    if metric_id not in _PERIOD_SUM_METRIC_IDS:
        raise ValueError("period_sum is not approved for this metric")
    if metric_id in _AMOUNT_PERIOD_SUM_METRIC_IDS:
        if source_unit == "CNY":
            return "CNY"
        if source_unit != "UNCONFIRMED":
            raise ValueError(
                "amount period_sum requires approved CNY or legacy unconfirmed currency"
            )
        return None
    if metric_id in {"sales_order_count", "shipment_count"} and source_unit != "count":
        raise ValueError("count period_sum requires count source observations")
    if metric_id == "delivery_quantity_total" and source_unit != "tonne":
        raise ValueError("delivery quantity period_sum requires tonne source observations")
    return source_unit
