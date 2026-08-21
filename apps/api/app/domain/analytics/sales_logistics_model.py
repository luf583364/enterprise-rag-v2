"""Source-neutral canonical entities for governed sales/logistics analytics.

These contracts freeze fact grain and safe business semantics only. They do not
contain Oracle bindings, query behavior, metric aggregation, or allocation
rules. Physical source mappings belong to versioned Source Binding artifacts.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1

DATA_PROFILE_SCHEMA_VERSIONS = frozenset(
    {
        "single-source-data-profile.v1",
        "composite-data-profile.v1",
    }
)

NonEmptyId = Annotated[str, Field(min_length=1)]
BridgeRelationType = Literal["source_ids", "resolved_exact_business_keys"]


def _reject_binary_float(value: object) -> object:
    if isinstance(value, float):
        raise ValueError("amount and quantity fields must use Decimal, not float")
    return value


class _CanonicalEntity(BaseModel):
    """Shared immutability and input-shape rules for canonical facts."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class SalesOrder(_CanonicalEntity):
    """One canonical fact per sales order head.

    Order-head amounts must be deduplicated by ``source_order_id`` before any
    aggregation. Currency is intentionally absent because P0 has not approved
    a currency for the source amounts.
    """

    source_order_id: NonEmptyId
    order_num: NonEmptyId
    order_date: datetime
    order_type: str | None = None
    order_status: int
    sales_customer: str
    seller: str | None = None
    total_amount: Decimal
    coupon_amount: Decimal | None = None
    actual_payable_amount: Decimal
    handling_fee: Decimal | None = None
    actual_trading_fee: Decimal | None = None

    _decimal_input_must_not_be_float = field_validator(
        "total_amount",
        "coupon_amount",
        "actual_payable_amount",
        "handling_fee",
        "actual_trading_fee",
        mode="before",
    )(_reject_binary_float)


class SalesOrderItem(_CanonicalEntity):
    """One canonical fact per source sales-order product detail."""

    source_order_item_id: NonEmptyId
    source_order_id: NonEmptyId
    order_num: NonEmptyId
    producer: str | None = None
    product_address: str | None = None
    purchase_type: str | None = None
    category: str | None = None
    product_name: str | None = None
    sale_quantity: Decimal
    no_send_quantity: Decimal | None = None
    sale_price: Decimal
    balance_price: Decimal | None = None

    _decimal_input_must_not_be_float = field_validator(
        "sale_quantity",
        "no_send_quantity",
        "sale_price",
        "balance_price",
        mode="before",
    )(_reject_binary_float)

    @computed_field(return_type=Decimal)
    @property
    def calculated_line_sales_amount(self) -> Decimal:
        """A calculation only; it never substitutes for order ``total_amount``."""

        return self.sale_quantity * self.sale_price


class LogisticsShipment(_CanonicalEntity):
    """One canonical fact per logistics shipment.

    Driver and vehicle data are deliberately represented as child relations so
    joining either relation cannot redefine or multiply shipment-grain facts.
    ``receipt_uploaded_at`` is not an actual-delivery timestamp.
    """

    source_shipment_id: NonEmptyId
    express_num: NonEmptyId
    category: str | None = None
    product_name: str | None = None
    logistics_customer: str | None = None
    transport_tonne: Decimal
    flow_created_at: datetime | None = None
    pickup_at_candidate: datetime | None = None
    leave_out_at: datetime | None = None
    receipt_uploaded_at: datetime | None = None
    carrier: str | None = None
    state: int
    origin_city: str | None = None
    origin_county: str | None = None
    destination_city: str | None = None
    destination_county: str | None = None
    carrier_freight_raw: Decimal | None = None
    carrier_freight_semantics: Literal["UNCONFIRMED"] = "UNCONFIRMED"

    _decimal_input_must_not_be_float = field_validator(
        "transport_tonne",
        "carrier_freight_raw",
        mode="before",
    )(_reject_binary_float)


class OrderShipmentBridge(_CanonicalEntity):
    """One exact order-to-shipment relation, supporting 1:N and M:N.

    Shipment quantities and monetary allocations are intentionally absent.
    Until an allocation policy is approved, a bridge row identifies only a
    relationship and must never copy shipment-grain facts to an order or item.
    """

    source_order_id: NonEmptyId
    source_shipment_id: NonEmptyId
    order_num: NonEmptyId | None = None
    express_num: NonEmptyId | None = None
    relation_type: BridgeRelationType
    source_snapshot_ref: VersionedArtifactRefV1

    @model_validator(mode="after")
    def _snapshot_is_a_versioned_data_profile(self) -> "OrderShipmentBridge":
        if self.source_snapshot_ref.artifact_schema_version not in DATA_PROFILE_SCHEMA_VERSIONS:
            raise ValueError("bridge source snapshot must reference a DataProfile artifact")
        return self


class ShipmentDriverRelation(_CanonicalEntity):
    """Opaque shipment-driver child relation; no driver PII is exposed."""

    source_driver_relation_id: NonEmptyId
    source_shipment_id: NonEmptyId
    source_driver_id: NonEmptyId


class ShipmentVehicleRelation(_CanonicalEntity):
    """Opaque shipment-vehicle child relation; no vehicle identifier is exposed."""

    source_vehicle_relation_id: NonEmptyId
    source_shipment_id: NonEmptyId
    source_vehicle_id: NonEmptyId


__all__ = [
    "LogisticsShipment",
    "OrderShipmentBridge",
    "SalesOrder",
    "SalesOrderItem",
    "ShipmentDriverRelation",
    "ShipmentVehicleRelation",
]
