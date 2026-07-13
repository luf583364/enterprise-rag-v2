"""Canonical, source-neutral sales record contract for analytics."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, TypeAlias

from pydantic import BaseModel, field_validator, model_validator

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
