"""Canonical, source-neutral sales record contract for analytics."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.analytics.semantic_refs import (
    DefinitionVersion,
    DimensionDefinitionRefV2,
    MetricDefinitionRefV2,
    SemanticId,
    StatusPolicyDefinitionRefV1,
    SemanticDefinitionArtifactRefV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr

DefinitionStatus: TypeAlias = Literal["ready", "pending_owner_confirmation"]


class CanonicalSalesRecord(BaseModel):
    sale_date: date
    order_id: str
    sales_amount: Decimal
    order_status: str
    currency: str = "CNY"
    company_id: str
    customer_id: str | None = None
    customer_name: str | None = None
    product_id: str | None = None
    product_name: str | None = None
    product_series: str | None = None
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    unit_price: Decimal | None = None
    region: str | None = None
    salesperson: str | None = None
    cost_amount: Decimal | None = None
    gross_profit: Decimal | None = None
    channel: str | None = None
    warehouse_id: str | None = None

    @field_validator(
        "sales_amount",
        "quantity",
        "unit_price",
        "cost_amount",
        "gross_profit",
        mode="before",
    )
    @classmethod
    def _reject_binary_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("money and quantity fields must use Decimal, not float")
        return value


class DerivedFormula(BaseModel):
    numerator_metric_id: str
    denominator_metric_id: str
    quantize: str = "0.01"


class QuantityAggregationScope(BaseModel):
    quantity_units: tuple[str, ...]
    conversion_table_ref: str | None = None

    @model_validator(mode="after")
    def _reject_unconverted_cross_unit_aggregation(self) -> "QuantityAggregationScope":
        distinct_units = {unit for unit in self.quantity_units if unit}
        if len(distinct_units) > 1 and not self.conversion_table_ref:
            raise ValueError("cross-unit quantity aggregation requires a conversion table")
        return self


class MetricDefinition(BaseModel):
    metric_id: str
    display_name: str
    value_kind: Literal["money", "quantity", "count", "ratio"]
    unit: str | None
    aggregation: Literal["sum", "avg", "count", "min", "max", "count_distinct", "derived"]
    source_field: str | None
    formula: DerivedFormula | None = None
    validity_filter_ref: str | None
    requires_role: str | None = None
    status: DefinitionStatus
    owner_decision_ref: str | None = None

    @model_validator(mode="after")
    def _validate_formula_shape(self) -> "MetricDefinition":
        if self.aggregation == "derived":
            if self.source_field is not None or self.formula is None:
                raise ValueError("derived metrics require formula and no source_field")
        elif self.source_field is None or self.formula is not None:
            raise ValueError("non-derived metrics require source_field and no formula")
        return self


class DimensionDefinition(BaseModel):
    dimension_id: str
    display_name: str
    source_field: str
    grain: Literal["exact", "normalized"]
    status: DefinitionStatus


# V2 definitions extend the existing semantic model.  They are value objects
# consumed by the existing registries once DA-4 publishes registry revisions;
# they deliberately do not introduce a parallel registry or physical binding.

METRIC_DEFINITION_V2_SCHEMA_VERSION = "metric-definition.v2"
DIMENSION_DEFINITION_V2_SCHEMA_VERSION = "dimension-definition.v2"
STATUS_POLICY_DEFINITION_V1_SCHEMA_VERSION = "status-policy-definition.v1"
TIME_ROLE_DEFINITION_V1_SCHEMA_VERSION = "time-role-definition.v1"

SourceEntityV2: TypeAlias = Literal[
    "sales_order",
    "sales_order_item",
    "logistics_shipment",
    "order_shipment_bridge",
    "cross_domain",
]
FactGrainV2: TypeAlias = Literal[
    "sales_order_head",
    "sales_order_item",
    "logistics_shipment",
    "order_shipment_relation",
    "cross_domain_unallocated",
]
DefinitionAvailabilityV2: TypeAlias = Literal[
    "production_ready",
    "limited",
    "disabled",
    "pending_owner_confirmation",
]


class LogicalFieldRefV1(ContractModel):
    """Reference to a canonical logical field, never a table or physical column."""

    source_entity: SourceEntityV2
    logical_field_id: SemanticId
    definition_version: DefinitionVersion


class LogicalFieldFormulaInputV2(ContractModel):
    input_kind: Literal["logical_field"] = "logical_field"
    field_ref: LogicalFieldRefV1


class MetricFormulaInputV2(ContractModel):
    input_kind: Literal["metric"] = "metric"
    metric_ref: MetricDefinitionRefV2


FormulaInputV2: TypeAlias = Annotated[
    LogicalFieldFormulaInputV2 | MetricFormulaInputV2,
    Field(discriminator="input_kind"),
]


class MultiplyFormulaV2(ContractModel):
    operator: Literal["multiply"] = "multiply"
    inputs: tuple[FormulaInputV2, FormulaInputV2]
    result_semantics: Literal["calculated"] = "calculated"
    quantize: Decimal | None = None

    @field_validator("quantize", mode="before")
    @classmethod
    def _quantize_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("formula Decimal values must not use binary float")
        return value

    @model_validator(mode="after")
    def _inputs_are_distinct(self) -> "MultiplyFormulaV2":
        if self.inputs[0] == self.inputs[1]:
            raise ValueError("multiply formula inputs must be distinct")
        if self.quantize is not None and (not self.quantize.is_finite() or self.quantize <= 0):
            raise ValueError("formula quantize must be finite and positive")
        return self


class RatioFormulaV2(ContractModel):
    operator: Literal["ratio"] = "ratio"
    numerator: FormulaInputV2
    denominator: FormulaInputV2
    zero_denominator_policy: Literal["null_with_limitation", "reject"]
    result_semantics: Literal["calculated"] = "calculated"
    quantize: Decimal | None = None

    @field_validator("quantize", mode="before")
    @classmethod
    def _quantize_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("formula Decimal values must not use binary float")
        return value

    @model_validator(mode="after")
    def _ratio_is_closed(self) -> "RatioFormulaV2":
        if self.numerator == self.denominator:
            raise ValueError("ratio numerator and denominator must be distinct")
        if self.quantize is not None and (not self.quantize.is_finite() or self.quantize <= 0):
            raise ValueError("formula quantize must be finite and positive")
        return self


FormulaV2: TypeAlias = Annotated[
    MultiplyFormulaV2 | RatioFormulaV2,
    Field(discriminator="operator"),
]


class MetricDefinitionV2(ContractModel):
    """Closed semantic definition for a source or calculated metric."""

    schema_version: Literal[METRIC_DEFINITION_V2_SCHEMA_VERSION] = (
        METRIC_DEFINITION_V2_SCHEMA_VERSION
    )
    metric_id: SemanticId
    definition_version: DefinitionVersion
    display_name: NonEmptyStr
    description: NonEmptyStr
    source_entity: SourceEntityV2
    fact_grain: FactGrainV2
    dedupe_key_refs: tuple[LogicalFieldRefV1, ...] = Field(min_length=1)
    logical_source_field: LogicalFieldRefV1 | None = None
    formula: FormulaV2 | None = None
    aggregation: Literal[
        "sum",
        "avg",
        "count",
        "count_distinct",
        "min",
        "max",
        "derived",
        "unavailable",
    ]
    unit_code: NonEmptyStr
    unit_semantics_status: Literal["CONFIRMED", "UNCONFIRMED", "NOT_APPLICABLE"]
    time_role_id: SemanticId
    time_role_version: DefinitionVersion
    allowed_dimensions: tuple[DimensionDefinitionRefV2, ...]
    status_policy_refs: tuple[StatusPolicyDefinitionRefV1, ...] = ()
    null_policy: Literal["exclude_with_limitation", "preserve", "reject"]
    availability: DefinitionAvailabilityV2
    owner_decision_ref: NonEmptyStr
    limitation_codes: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _metric_is_closed(self) -> "MetricDefinitionV2":
        unavailable_definition = self.aggregation == "unavailable"
        derived = self.aggregation == "derived"
        if unavailable_definition:
            if self.logical_source_field is not None or self.formula is not None:
                raise ValueError(
                    "unavailable metrics cannot publish an executable source or formula"
                )
            if self.availability not in {"disabled", "pending_owner_confirmation"}:
                raise ValueError("unavailable metrics must remain disabled or pending confirmation")
        elif derived != (self.formula is not None):
            raise ValueError("derived aggregation requires exactly one typed formula")
        if not unavailable_definition and derived == (self.logical_source_field is not None):
            raise ValueError(
                "source metrics require a logical field; derived metrics must not have one"
            )
        if self.logical_source_field is not None and (
            self.logical_source_field.source_entity != self.source_entity
        ):
            raise ValueError("logical source field must belong to the metric source entity")
        if self.source_entity != "cross_domain" and any(
            ref.source_entity != self.source_entity for ref in self.dedupe_key_refs
        ):
            raise ValueError("dedupe keys must belong to the metric source entity")
        expected_grain = {
            "sales_order": "sales_order_head",
            "sales_order_item": "sales_order_item",
            "logistics_shipment": "logistics_shipment",
            "order_shipment_bridge": "order_shipment_relation",
            "cross_domain": "cross_domain_unallocated",
        }[self.source_entity]
        if self.fact_grain != expected_grain:
            raise ValueError("metric fact grain must match its canonical source entity")
        _require_unique_versioned_refs(
            ((ref.logical_field_id, ref.definition_version) for ref in self.dedupe_key_refs),
            "dedupe key refs",
        )
        _require_unique_versioned_refs(
            ((ref.dimension_id, ref.definition_version) for ref in self.allowed_dimensions),
            "allowed dimension refs",
        )
        _require_unique_versioned_refs(
            ((ref.status_policy_id, ref.definition_version) for ref in self.status_policy_refs),
            "status policy refs",
        )
        if not self.status_policy_refs and self.availability != "pending_owner_confirmation":
            raise ValueError("only pending metrics may omit an unconfirmed status policy")
        if len(self.limitation_codes) != len(set(self.limitation_codes)):
            raise ValueError("metric limitation codes must be unique")
        unavailable = self.availability != "production_ready"
        if unavailable and not self.limitation_codes:
            raise ValueError("non-production metric must declare at least one limitation")
        if self.availability == "production_ready" and self.limitation_codes:
            raise ValueError("production-ready metric cannot retain unresolved limitations")
        if self.availability == "production_ready" and self.unit_semantics_status == "UNCONFIRMED":
            raise ValueError("unconfirmed unit semantics cannot be production-ready")
        if self.unit_semantics_status == "UNCONFIRMED" and not unavailable:
            raise ValueError("unconfirmed unit semantics require a non-production state")
        return self

    def require_production_ready(self) -> "MetricDefinitionV2":
        """Fail closed when a runtime tries to publish an unavailable metric."""

        if self.availability != "production_ready":
            raise ValueError(
                f"metric {self.metric_id}@{self.definition_version} is not production-ready"
            )
        if self.unit_semantics_status == "UNCONFIRMED":
            raise ValueError(
                f"metric {self.metric_id}@{self.definition_version} has unconfirmed units"
            )
        return self

    def to_ref(self) -> SemanticDefinitionArtifactRefV1:
        return _semantic_definition_ref("metric", self.metric_id, self.definition_version, self)


class DimensionDefinitionV2(ContractModel):
    """Versioned dimension semantics kept separate across sales and logistics."""

    schema_version: Literal[DIMENSION_DEFINITION_V2_SCHEMA_VERSION] = (
        DIMENSION_DEFINITION_V2_SCHEMA_VERSION
    )
    dimension_id: SemanticId
    definition_version: DefinitionVersion
    display_name: NonEmptyStr
    description: NonEmptyStr
    source_entity: SourceEntityV2
    fact_grain: FactGrainV2
    logical_source_field: LogicalFieldRefV1
    normalization: Literal["exact", "registered_normalization"]
    semantic_role: Literal[
        "sales_customer",
        "customer_sales_region",
        "logistics_customer",
        "product",
        "seller",
        "producer",
        "category",
        "order_type",
        "carrier",
        "city",
        "status",
        "period",
    ]
    time_role_id: SemanticId | None = None
    time_role_version: DefinitionVersion | None = None
    cross_domain_resolution: Literal[
        "not_applicable",
        "exact_order_shipment_bridge_then_sales_customer",
    ]
    availability: DefinitionAvailabilityV2
    owner_decision_ref: NonEmptyStr
    limitation_codes: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _dimension_is_closed(self) -> "DimensionDefinitionV2":
        if self.logical_source_field.source_entity != self.source_entity:
            raise ValueError("dimension field must belong to its source entity")
        expected_grain = {
            "sales_order": "sales_order_head",
            "sales_order_item": "sales_order_item",
            "logistics_shipment": "logistics_shipment",
            "order_shipment_bridge": "order_shipment_relation",
            "cross_domain": "cross_domain_unallocated",
        }[self.source_entity]
        if self.fact_grain != expected_grain:
            raise ValueError("dimension fact grain must match its canonical source entity")
        expected_source = {
            "sales_customer": "sales_order",
            "customer_sales_region": "sales_order",
            "logistics_customer": "logistics_shipment",
        }.get(self.semantic_role)
        if expected_source is not None and self.source_entity != expected_source:
            raise ValueError("customer semantic role cannot cross source domains")
        if (
            self.semantic_role == "logistics_customer"
            and self.cross_domain_resolution != "not_applicable"
        ):
            raise ValueError("logistics customer cannot be promoted to sales customer")
        if self.semantic_role == "period":
            if self.time_role_id is None or self.time_role_version is None:
                raise ValueError("period dimension requires a versioned time role")
        elif self.time_role_id is not None or self.time_role_version is not None:
            raise ValueError("non-period dimension cannot carry a time role")
        if len(self.limitation_codes) != len(set(self.limitation_codes)):
            raise ValueError("dimension limitation codes must be unique")
        if self.availability != "production_ready" and not self.limitation_codes:
            raise ValueError("non-production dimension must declare a limitation")
        return self

    def to_ref(self) -> SemanticDefinitionArtifactRefV1:
        return _semantic_definition_ref(
            "dimension", self.dimension_id, self.definition_version, self
        )


class StatusPolicyDefinitionV1(ContractModel):
    """Metric-specific deterministic status set and required-field policy."""

    schema_version: Literal[STATUS_POLICY_DEFINITION_V1_SCHEMA_VERSION] = (
        STATUS_POLICY_DEFINITION_V1_SCHEMA_VERSION
    )
    status_policy_id: SemanticId
    definition_version: DefinitionVersion
    display_name: NonEmptyStr
    description: NonEmptyStr
    source_entity: SourceEntityV2
    included_statuses: tuple[int, ...] = Field(min_length=1)
    separately_reported_statuses: tuple[int, ...]
    excluded_statuses: tuple[int, ...]
    required_non_null_fields: tuple[LogicalFieldRefV1, ...]
    unknown_status_policy: Literal["exclude_with_limitation"] = "exclude_with_limitation"
    owner_decision_ref: NonEmptyStr

    @model_validator(mode="after")
    def _status_policy_is_closed(self) -> "StatusPolicyDefinitionV1":
        status_sets = (
            self.included_statuses,
            self.separately_reported_statuses,
            self.excluded_statuses,
        )
        if any(tuple(sorted(set(values))) != values for values in status_sets):
            raise ValueError("status sets must be unique and canonically sorted")
        included, separate, excluded = (set(values) for values in status_sets)
        if included & separate or included & excluded or separate & excluded:
            raise ValueError("status sets must be disjoint")
        if any(
            field.source_entity != self.source_entity for field in self.required_non_null_fields
        ):
            raise ValueError("status required fields must belong to the policy source entity")
        _require_unique_versioned_refs(
            (
                (field.logical_field_id, field.definition_version)
                for field in self.required_non_null_fields
            ),
            "status required field refs",
        )
        return self

    def to_ref(self) -> SemanticDefinitionArtifactRefV1:
        return _semantic_definition_ref(
            "status_policy",
            self.status_policy_id,
            self.definition_version,
            self,
        )


class TimeRoleDefinitionV1(ContractModel):
    """Metric-specific period assignment; it does not infer actual-event semantics."""

    schema_version: Literal[TIME_ROLE_DEFINITION_V1_SCHEMA_VERSION] = (
        TIME_ROLE_DEFINITION_V1_SCHEMA_VERSION
    )
    time_role_id: SemanticId
    definition_version: DefinitionVersion
    display_name: NonEmptyStr
    description: NonEmptyStr
    source_entity: SourceEntityV2
    logical_source_field: LogicalFieldRefV1
    applicable_metric_refs: tuple[MetricDefinitionRefV2, ...] = Field(min_length=1)
    semantic_kind: Literal[
        "sales_order_period",
        "shipment_leave_out_period",
        "flow_created_at",
        "pickup_at_candidate",
        "receipt_uploaded_at",
    ]
    availability: DefinitionAvailabilityV2
    owner_decision_ref: NonEmptyStr
    limitation_codes: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _time_role_is_closed(self) -> "TimeRoleDefinitionV1":
        if self.logical_source_field.source_entity != self.source_entity:
            raise ValueError("time-role field must belong to its source entity")
        _require_unique_versioned_refs(
            ((ref.metric_id, ref.definition_version) for ref in self.applicable_metric_refs),
            "time-role metric refs",
        )
        if len(self.limitation_codes) != len(set(self.limitation_codes)):
            raise ValueError("time-role limitation codes must be unique")
        if self.availability != "production_ready" and not self.limitation_codes:
            raise ValueError("non-production time role must declare a limitation")
        return self

    def to_ref(self) -> SemanticDefinitionArtifactRefV1:
        return _semantic_definition_ref(
            "time_role", self.time_role_id, self.definition_version, self
        )


def _semantic_definition_ref(
    kind: Literal["metric", "dimension", "time_role", "status_policy"],
    semantic_id: str,
    definition_version: str,
    definition: ContractModel,
) -> SemanticDefinitionArtifactRefV1:
    return SemanticDefinitionArtifactRefV1(
        artifact_id=f"semantic-{kind}-{semantic_id}",
        revision=1,
        artifact_hash=canonical_sha256(definition),
        definition_kind=kind,
        semantic_id=semantic_id,
        definition_version=definition_version,
    )


def _require_unique_versioned_refs(
    refs: Iterable[tuple[str, str]],
    label: str,
) -> None:
    materialized = tuple(refs)
    identifiers = tuple(identifier for identifier, _version in materialized)
    if len(identifiers) != len(set(identifiers)):
        raise ValueError(f"{label} must close each id to exactly one version")
