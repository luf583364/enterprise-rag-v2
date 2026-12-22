"""Analysis -> Delivery boundary v2 with version-closed runtime lineage.

V2 reuses the verified data-view and limitation value objects from v1.  It
does not infer a V2 output from a V1 envelope: V1 lacks both the multi-profile
runtime closure and the typed VerifiedAnalysisSnapshotV3 reference.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, TypeAlias

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
    model_serializer,
)
from app.domain.agent_run.analytics_explanation import AnalyticsExplanationV1
from app.domain.agent_run.claims import VerifiedClaimV2
from app.domain.agent_run.analytics_explanation import analysis_finding_claims

from app.domain.agent_run.analysis_output import (
    AnalysisLimitationV1,
    AnalysisOutputOutcome,
    DataCellStatus,
    DataValueType,
    DataViewKind,
    VerifiedDataColumnV1,
)
from app.domain.agent_run.analysis_input_v2 import ANALYSIS_INPUT_V2_SCHEMA_VERSION
from app.domain.agent_run.analysis_input_v3 import ANALYSIS_INPUT_V3_SCHEMA_VERSION
from app.domain.agent_run.claims_v3 import (
    CalculationLineageV3,
    ComparisonMatrixV3,
    VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.evidence_v2 import GovernedEvidenceItemV2
from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_DIMENSION_IDS,
    P0_SALES_METRIC_IDS,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_OUTPUT_ENVELOPE_V2 = "analysis-output-envelope.v2"
ANALYSIS_OUTPUT_PROJECTION_V2 = "analysis-output-projection.v2"
VERIFIED_DATA_VIEW_V2 = "verified-data-view.v2"
P0_MONTHLY_SALES_TITLE_KEY = "analysis.p0_monthly_sales"
GovernedDataValue: TypeAlias = str | StrictInt | Decimal | StrictBool | None

__all__ = [
    "ANALYSIS_OUTPUT_ENVELOPE_V2",
    "ANALYSIS_OUTPUT_PROJECTION_V2",
    "P0_MONTHLY_SALES_TITLE_KEY",
    "VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION",
    "VERIFIED_DATA_VIEW_V2",
    "AnalysisOutputEnvelopeV2",
    "AnalysisOutputProjectionV2",
    "AnalysisOutputRefV2",
    "VerifiedDataCellV2",
    "VerifiedDataRowV2",
    "VerifiedDataViewV2",
    "canonical_p0_sales_column_label_key",
    "is_p0_monthly_sales_view",
]


def canonical_p0_sales_column_label_key(semantic_field_id: str) -> str:
    """Return the only presentation key allowed for one P0 typed column."""

    if semantic_field_id in P0_SALES_METRIC_IDS:
        return f"metric.{semantic_field_id}"
    if semantic_field_id in P0_SALES_DIMENSION_IDS:
        return f"dimension.{semantic_field_id}"
    raise ValueError("column is outside the governed P0 sales semantic set")


class VerifiedDataCellV2(ContractModel):
    """A typed Analysis cell that preserves Decimal through JSON round trips."""

    column_id: ContractId
    value_type: DataValueType
    value: GovernedDataValue = None
    status: DataCellStatus
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    calculation_id: ContractId | None = None
    metric_id: ContractId | None = None
    metric_definition_version: NonEmptyStr | None = None
    dimension_id: ContractId | None = None
    dimension_definition_version: NonEmptyStr | None = None
    period_start: date | None = None
    period_end: date | None = None
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="before")
    @classmethod
    def _parse_exact_value(cls, values: object) -> object:
        if not isinstance(values, dict):
            return values
        value = values.get("value")
        if isinstance(value, float):
            raise ValueError("verified data values must not use float")
        if value is not None and values.get("value_type") in {
            "decimal",
            "percentage",
            "currency",
        }:
            try:
                values = {**values, "value": Decimal(value)}
            except Exception as exc:
                raise ValueError("numeric data values must be valid Decimal values") from exc
        return values

    @model_validator(mode="after")
    def _status_and_value_type_are_closed(self) -> "VerifiedDataCellV2":
        _assert_unique(self.evidence_ids, "data cell Evidence IDs")
        decimal_type = self.value_type in {"decimal", "percentage", "currency"}
        if decimal_type and self.value is not None:
            if not isinstance(self.value, Decimal) or not self.value.is_finite():
                raise ValueError("numeric data cells require a finite Decimal value")
        if self.value_type == "integer" and self.value is not None:
            if not isinstance(self.value, int) or isinstance(self.value, bool):
                raise ValueError("integer data cells require an integer value")
        if self.value_type == "boolean" and self.value is not None:
            if not isinstance(self.value, bool):
                raise ValueError("boolean data cells require a boolean value")
        if self.value_type in {"string", "date", "datetime", "status"} and self.value is not None:
            if not isinstance(self.value, str):
                raise ValueError("textual data cells require a string value")
        if self.status == "supported":
            if self.value is None or not self.evidence_ids:
                raise ValueError("supported data cell requires value and Evidence")
            if self.reason_code is not None:
                raise ValueError("supported data cell cannot carry a reason code")
        elif self.status == "missing":
            if self.value is not None or self.evidence_ids:
                raise ValueError("missing data cell cannot carry value or Evidence")
            if self.reason_code is None:
                raise ValueError("missing data cell requires a reason code")
        elif self.status == "conflicted":
            if self.value is not None or len(self.evidence_ids) < 2:
                raise ValueError("conflicted data cell requires two Evidence refs and no value")
            if self.reason_code is None:
                raise ValueError("conflicted data cell requires a reason code")
        elif self.value is not None or self.reason_code is None:
            raise ValueError("masked data cell requires no value and an explicit reason code")
        return self


class VerifiedDataRowV2(ContractModel):
    row_id: ContractId
    subject_ref: ContractId | None = None
    cells: tuple[VerifiedDataCellV2, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _columns_are_unique(self) -> "VerifiedDataRowV2":
        _assert_unique((item.column_id for item in self.cells), "data row column IDs")
        return self


class _VerifiedDataViewPayloadV2(ContractModel):
    data_view_id: ContractId
    kind: DataViewKind
    title_key: NonEmptyStr
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    columns: tuple[VerifiedDataColumnV1, ...] = Field(min_length=1, max_length=256)
    rows: tuple[VerifiedDataRowV2, ...] = Field(default_factory=tuple, max_length=20_000)
    source_matrix_ref: ContractId | None = None
    source_calculation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)

    @model_validator(mode="after")
    def _view_is_rectangular_typed_and_safe(self) -> "_VerifiedDataViewPayloadV2":
        _assert_unique(self.subject_refs, "data view subject refs")
        _assert_unique((item.column_id for item in self.columns), "data view column IDs")
        _assert_unique((item.row_id for item in self.rows), "data view row IDs")
        _assert_unique(self.source_calculation_ids, "data view calculation IDs")
        columns = {item.column_id: item for item in self.columns}
        expected = set(columns)
        cells_by_column: dict[str, list[VerifiedDataCellV2]] = {
            column_id: [] for column_id in columns
        }
        for row in self.rows:
            if {item.column_id for item in row.cells} != expected:
                raise ValueError("data view row must contain exactly one cell for every column")
            for cell in row.cells:
                column = columns[cell.column_id]
                cells_by_column[cell.column_id].append(cell)
                if cell.value_type != column.value_type:
                    raise ValueError("data cell value_type must match its semantic column")
                if column.sensitivity == "masked" and cell.status != "masked":
                    raise ValueError("masked semantic columns cannot expose a data value")
        for column in self.columns:
            cells = cells_by_column[column.column_id]
            metric_ids = {cell.metric_id for cell in cells if cell.metric_id is not None}
            dimension_ids = {cell.dimension_id for cell in cells if cell.dimension_id is not None}
            if metric_ids and dimension_ids:
                raise ValueError("one data column cannot mix metric and dimension identities")
            typed_ids = metric_ids or dimension_ids
            if len(typed_ids) > 1:
                raise ValueError("one data column must bind one typed semantic identity")
            typed_id = next(iter(typed_ids), None)
            if typed_id is not None:
                prefix = "metric" if metric_ids else "dimension"
                if (
                    column.semantic_field_id != typed_id
                    or column.label_key != f"{prefix}.{typed_id}"
                ):
                    raise ValueError(
                        "typed data column label must equal its canonical semantic key"
                    )
            if column.semantic_field_id in {
                *P0_SALES_METRIC_IDS,
                *P0_SALES_DIMENSION_IDS,
            }:
                if column.label_key != canonical_p0_sales_column_label_key(
                    column.semantic_field_id
                ):
                    raise ValueError("P0 data column label must equal its canonical semantic key")
        if self.kind == "comparison_matrix" and self.source_matrix_ref is None:
            raise ValueError("comparison matrix data view requires source_matrix_ref")
        if self.kind != "comparison_matrix" and self.source_matrix_ref is not None:
            raise ValueError("only comparison matrix data view may carry source_matrix_ref")
        if is_p0_monthly_sales_view(self) and (
            self.kind != "time_series" or self.title_key != P0_MONTHLY_SALES_TITLE_KEY
        ):
            raise ValueError("P0 monthly sales view requires its canonical title key")
        return self


class VerifiedDataViewV2(_VerifiedDataViewPayloadV2):
    schema_version: Literal[VERIFIED_DATA_VIEW_V2] = VERIFIED_DATA_VIEW_V2
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "VerifiedDataViewV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _VerifiedDataViewPayloadV2(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "VerifiedDataViewV2":
        payload = _VerifiedDataViewPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("verified data view v2 content hash mismatch")
        return self


def is_p0_monthly_sales_view(view: _VerifiedDataViewPayloadV2) -> bool:
    """Identify the exact governed P0 monthly-sales semantic column set."""

    return tuple(column.semantic_field_id for column in view.columns) == (
        *P0_SALES_DIMENSION_IDS,
        *P0_SALES_METRIC_IDS,
    )


class AnalysisOutputRefV2(VersionedArtifactRefV1):
    """Typed artifact ref that cannot point to a V1 Analysis output."""

    artifact_schema_version: Literal[ANALYSIS_OUTPUT_ENVELOPE_V2]


class _AnalysisOutputPayloadV2(ContractModel):
    analysis_output_id: ContractId
    revision: int = Field(default=1, ge=1)
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeLineageRefV1
    analysis_input_ref: VersionedArtifactRefV1 | None = None
    verified_snapshot_ref: VersionedArtifactRefV1 | None = None
    verified_snapshot_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    verified_snapshot: VerifiedAnalysisSnapshotV3 | None = None
    outcome: AnalysisOutputOutcome
    verified_data_views: tuple[VerifiedDataViewV2, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    limitations: tuple[AnalysisLimitationV1, ...] = Field(default_factory=tuple, max_length=64)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    data_as_of: datetime | None = None
    produced_at: datetime
    explanation: AnalyticsExplanationV1 | None = None
    findings: tuple[VerifiedClaimV2, ...] = Field(default_factory=tuple, max_length=12)

    @model_serializer(mode="wrap")
    def _legacy_hash_shape(self, handler):
        payload = handler(self)
        # Old stored V2 artifacts must retain their original bytes and hashes.
        if self.explanation is None:
            payload.pop("explanation", None)
        if not self.findings:
            payload.pop("findings", None)
        return payload

    @field_validator("data_as_of", "produced_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Analysis output timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _v1_outcome_semantics_and_v2_refs_are_closed(self) -> "_AnalysisOutputPayloadV2":
        if self.findings:
            if self.verified_snapshot is None or self.findings != analysis_finding_claims(
                self.verified_snapshot, self.explanation
            ):
                raise ValueError("Analysis findings must exactly match verified calculations")
            view_calculations = {
                cell.calculation_id
                for view in self.verified_data_views
                for row in view.rows
                for cell in row.cells
            }
            if any(
                item.calculation_ref is not None and item.calculation_ref not in view_calculations
                for item in self.findings
            ):
                raise ValueError("Analysis finding requires a verified DataView")
        if self.explanation is not None:
            if self.verified_snapshot is None:
                raise ValueError("explanation requires a verified snapshot")
            explanation = AnalyticsExplanationV1.model_validate(self.explanation.model_dump())
            explanation.render(self.verified_snapshot)
        _assert_unique(
            (item.data_view_id for item in self.verified_data_views),
            "Analysis output data view IDs",
        )
        _assert_unique(
            (item.limitation_id for item in self.limitations),
            "Analysis output limitation IDs",
        )
        _assert_unique(self.reason_codes, "Analysis output reason codes")
        deliverable = self.outcome in {"deliverable", "deliverable_with_limitations"}
        if deliverable != (self.analysis_input_ref is not None):
            raise ValueError("deliverable Analysis output requires exactly one Analysis Input ref")
        if deliverable != (self.verified_snapshot_ref is not None):
            raise ValueError("deliverable Analysis output requires exactly one snapshot ref")
        if deliverable != (self.verified_snapshot_hash is not None):
            raise ValueError("deliverable Analysis output requires exactly one snapshot hash")
        if deliverable != (self.verified_snapshot is not None):
            raise ValueError("deliverable Analysis output requires one embedded snapshot")
        if self.verified_snapshot_ref is not None:
            if (
                self.verified_snapshot_ref.artifact_schema_version
                != VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
            ):
                raise ValueError(
                    "verified snapshot ref schema version must be "
                    f"{VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION}"
                )
            if self.verified_snapshot_hash != self.verified_snapshot_ref.artifact_hash:
                raise ValueError("verified snapshot ref/hash mismatch")
        if self.verified_snapshot is not None:
            VerifiedAnalysisSnapshotV3.model_validate(self.verified_snapshot.model_dump())
            if self.verified_snapshot.to_ref() != self.verified_snapshot_ref:
                raise ValueError("embedded Verified Analysis snapshot ref mismatch")
            if self.analysis_input_ref != self.verified_snapshot.analysis_input_ref:
                raise ValueError("Analysis output Analysis Input ref mismatch")
            if (
                self.analysis_input_ref is None
                or self.analysis_input_ref.artifact_schema_version
                not in {ANALYSIS_INPUT_V2_SCHEMA_VERSION, ANALYSIS_INPUT_V3_SCHEMA_VERSION}
                or self.analysis_input_ref.artifact_schema_version
                != self.verified_snapshot.analysis_input.schema_version
            ):
                raise ValueError("Analysis output requires its verified V2 or V3 Analysis Input")
            closure_pairs = (
                (self.request_ref, self.verified_snapshot.request_ref, "request"),
                (self.plan_ref, self.verified_snapshot.plan_ref, "plan"),
                (self.scope_grant_ref, self.verified_snapshot.scope_grant_ref, "ScopeGrant"),
                (self.runtime_ref, self.verified_snapshot.runtime_lineage_ref, "runtime"),
            )
            for actual, expected, label in closure_pairs:
                if actual != expected:
                    raise ValueError(f"Analysis output {label} closure mismatch")
            if self.data_as_of != self.verified_snapshot.data_as_of:
                raise ValueError("Analysis output data_as_of must equal Verified Analysis")
            limitation_codes = tuple(item.code for item in self.limitations)
            _assert_unique(limitation_codes, "Analysis output limitation codes")
            if set(limitation_codes) != set(self.verified_snapshot.limitations):
                raise ValueError(
                    "Analysis output limitation codes must exactly equal Verified Analysis"
                )
            if any(item.message != item.code for item in self.limitations):
                raise ValueError("Analysis output limitation messages must equal their codes")
            self._validate_verified_content(self.verified_snapshot)
        if not deliverable and self.verified_data_views:
            raise ValueError("non-deliverable Analysis output cannot carry data views")
        if self.outcome == "deliverable" and self.limitations:
            raise ValueError("deliverable outcome cannot carry limitations")
        if self.outcome == "deliverable_with_limitations" and not self.limitations:
            raise ValueError("limited deliverable requires at least one limitation")
        if not (
            self.scope_grant_ref.issued_at <= self.produced_at < self.scope_grant_ref.expires_at
        ):
            raise ValueError("Analysis output requires an active ScopeGrant")
        return self

    def _validate_verified_content(self, snapshot: VerifiedAnalysisSnapshotV3) -> None:
        evidence_items = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
        evidence_ids = set(evidence_items)
        calculations = {item.calculation_id: item for item in snapshot.calculations}
        matrices = {item.matrix_id: item for item in snapshot.comparison_matrices}
        allowed_logical_fields = {
            field.logical_field_id
            for item in snapshot.analysis_input.evidence.items
            for field in item.candidate.content.semantic_closure.field_policy_projection.allowed_logical_field_refs
        }
        allowed_metric_ids = {
            metric.metric_id for metric in snapshot.analysis_input.directive.metric_refs
        }
        allowed_dimension_ids = {
            dimension.dimension_id for dimension in snapshot.analysis_input.directive.dimension_refs
        }
        for view in self.verified_data_views:
            if any(
                column.semantic_field_id
                not in allowed_logical_fields | allowed_metric_ids | allowed_dimension_ids
                for column in view.columns
            ):
                raise ValueError(
                    "Verified Data View columns must use field-policy logical projections"
                )
            if not set(view.source_calculation_ids) <= set(calculations):
                raise ValueError("Verified Data View calculation IDs do not resolve")
            cell_calculation_ids = {
                cell.calculation_id
                for row in view.rows
                for cell in row.cells
                if cell.calculation_id is not None
            }
            if set(view.source_calculation_ids) != cell_calculation_ids:
                raise ValueError(
                    "Verified Data View calculation IDs must exactly equal cell lineage"
                )
            if view.source_matrix_ref is not None and view.source_matrix_ref not in matrices:
                raise ValueError("Verified Data View matrix ID does not resolve")
            for row in view.rows:
                for cell in row.cells:
                    if not set(cell.evidence_ids) <= evidence_ids:
                        raise ValueError("Verified Data cell contains fake Evidence")
                    if cell.status != "supported":
                        continue
                    if not _cell_value_is_verified(
                        cell,
                        view,
                        next(
                            column for column in view.columns if column.column_id == cell.column_id
                        ),
                        evidence_items,
                        calculations,
                        matrices,
                        allowed_metric_ids,
                    ):
                        raise ValueError(
                            "Verified Data cell value must equal Evidence or Analysis result"
                        )


class AnalysisOutputEnvelopeV2(_AnalysisOutputPayloadV2):
    schema_version: Literal[ANALYSIS_OUTPUT_ENVELOPE_V2] = ANALYSIS_OUTPUT_ENVELOPE_V2
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AnalysisOutputEnvelopeV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisOutputPayloadV2(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @classmethod
    def create_from_verified_snapshot(
        cls,
        *,
        verified_snapshot: VerifiedAnalysisSnapshotV3,
        **values: object,
    ) -> "AnalysisOutputEnvelopeV2":
        resolved = VerifiedAnalysisSnapshotV3.model_validate(verified_snapshot.model_dump())
        values.update(
            request_ref=resolved.request_ref,
            plan_ref=resolved.plan_ref,
            scope_grant_ref=resolved.scope_grant_ref,
            runtime_ref=resolved.runtime_lineage_ref,
            analysis_input_ref=resolved.analysis_input_ref,
            verified_snapshot_ref=resolved.to_ref(),
            verified_snapshot_hash=resolved.content_hash,
            verified_snapshot=resolved,
            data_as_of=resolved.data_as_of,
        )
        return cls.create(**values)

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "AnalysisOutputEnvelopeV2":
        payload = _AnalysisOutputPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Analysis output v2 content hash mismatch")
        return self

    def to_ref(self) -> AnalysisOutputRefV2:
        return AnalysisOutputRefV2(
            artifact_id=self.analysis_output_id,
            artifact_schema_version=ANALYSIS_OUTPUT_ENVELOPE_V2,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class AnalysisOutputProjectionV2(ContractModel):
    schema_version: Literal[ANALYSIS_OUTPUT_PROJECTION_V2] = ANALYSIS_OUTPUT_PROJECTION_V2
    idempotency_key: NonEmptyStr
    analysis_output_ref: AnalysisOutputRefV2 | None = None
    outcome: AnalysisOutputOutcome
    verified_claim_count: int = Field(ge=0)
    data_view_count: int = Field(ge=0)
    limitation_count: int = Field(ge=0)
    next_action: Literal[
        "continue_to_delivery",
        "continue_to_delivery_limited",
        "request_bounded_replan",
        "refuse",
    ]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _projection_matches_outcome(self) -> "AnalysisOutputProjectionV2":
        expected = {
            "deliverable": "continue_to_delivery",
            "deliverable_with_limitations": "continue_to_delivery_limited",
            "not_ready": "request_bounded_replan",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action != expected:
            raise ValueError("Analysis output projection next_action mismatch")
        if (self.analysis_output_ref is not None) != self.outcome.startswith("deliverable"):
            raise ValueError("only deliverable projection may carry Analysis output ref")
        _assert_unique(self.reason_codes, "Analysis output projection reason codes")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


def _assert_unique(values: Iterable[str], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _cell_value_is_verified(
    cell: VerifiedDataCellV2,
    view: VerifiedDataViewV2,
    column: VerifiedDataColumnV1,
    evidence_items: dict[str, GovernedEvidenceItemV2],
    calculations: dict[str, CalculationLineageV3],
    matrices: dict[str, ComparisonMatrixV3],
    directive_metric_ids: set[str],
) -> bool:
    if cell.calculation_id is not None:
        calculation = calculations.get(cell.calculation_id)
        if calculation is not None and view.title_key.startswith("analysis.summary."):
            observations = tuple(
                evidence_items[key].candidate.content.observation
                for key in calculation.input_evidence_ids
            )
            metric_versions = {
                (item.metric_id, item.metric_definition_version) for item in observations
            }
            if (
                metric_versions != {(cell.metric_id, cell.metric_definition_version)}
                or column.semantic_field_id != cell.metric_id
                or column.unit != calculation.unit
                or column.column_id != calculation.formula_id
                or cell.period_start != min(item.period_start for item in observations)
                or cell.period_end != max(item.period_end for item in observations)
            ):
                return False
        return bool(
            calculation is not None
            and cell.calculation_id in view.source_calculation_ids
            and cell.evidence_ids == calculation.input_evidence_ids
            and _strict_equal(cell.value, calculation.result_decimal)
        )
    if view.source_matrix_ref is not None:
        matrix = matrices[view.source_matrix_ref]
        return any(
            candidate.evidence_ids == cell.evidence_ids
            and _strict_equal(cell.value, candidate.value_decimal)
            for candidate in matrix.cells
            if candidate.status == "supported"
        )

    def _evidence_supports_value(evidence_id: str) -> bool:
        item = evidence_items[evidence_id]
        observation = item.candidate.content.observation
        if cell.dimension_id is not None:
            coordinate = next(
                (
                    item
                    for item in observation.dimension_coordinates
                    if item.dimension_id == cell.dimension_id
                    and item.dimension_definition_version == cell.dimension_definition_version
                ),
                None,
            )
            return bool(
                cell.metric_id is None
                and cell.metric_definition_version is None
                and coordinate is not None
                and _strict_equal(cell.value, coordinate.coordinate_value)
                and cell.period_start == observation.period_start
                and cell.period_end == observation.period_end
                and column.semantic_field_id == coordinate.dimension_id
                and column.label_key == f"dimension.{coordinate.dimension_id}"
                and (
                    coordinate.dimension_id != "sales_month"
                    or coordinate.coordinate_value == f"{observation.period_start:%Y-%m}"
                )
            )
        return bool(
            cell.dimension_id is None
            and cell.dimension_definition_version is None
            and _strict_equal(cell.value, observation.value_decimal)
            and cell.metric_id == observation.metric_id
            and cell.metric_definition_version == observation.metric_definition_version
            and cell.period_start == observation.period_start
            and cell.period_end == observation.period_end
            and column.semantic_field_id == observation.metric_id
            and column.label_key == f"metric.{observation.metric_id}"
        )

    supported = bool(cell.evidence_ids) and all(
        _evidence_supports_value(evidence_id) for evidence_id in cell.evidence_ids
    )
    if not supported or cell.dimension_id != "sales_month":
        return supported
    expected_month_evidence = {
        evidence_id
        for evidence_id, item in evidence_items.items()
        if item.candidate.content.observation.period_start == cell.period_start
        and any(
            coordinate.dimension_id == "sales_month"
            and coordinate.dimension_definition_version == cell.dimension_definition_version
            and coordinate.coordinate_value == cell.value
            for coordinate in item.candidate.content.observation.dimension_coordinates
        )
    }
    expected_month_metrics = {
        evidence_items[evidence_id].candidate.content.observation.metric_id
        for evidence_id in expected_month_evidence
    }
    return (
        set(cell.evidence_ids) == expected_month_evidence
        and expected_month_metrics == directive_metric_ids
        and len(expected_month_evidence) == len(expected_month_metrics)
    )


def _strict_equal(left: object, right: object) -> bool:
    return type(left) is type(right) and left == right
