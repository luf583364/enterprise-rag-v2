from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.sales_logistics_model import (
    LogisticsShipment,
    OrderShipmentBridge,
    SalesOrder,
    SalesOrderItem,
    ShipmentDriverRelation,
    ShipmentVehicleRelation,
)


def _profile_ref(schema: str = "composite-data-profile.v1") -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id="or-ep-operational-snapshot",
        artifact_schema_version=schema,
        revision=1,
        artifact_hash="a" * 64,
    )


def _sales_order(**overrides: object) -> SalesOrder:
    values: dict[str, object] = {
        "source_order_id": "order-1",
        "order_num": "RD0001",
        "order_date": datetime(2022, 6, 1, 12, 30),
        "order_status": 5,
        "sales_customer": "buyer-a",
        "total_amount": Decimal("100.125"),
        "actual_payable_amount": Decimal("98.125"),
    }
    values.update(overrides)
    return SalesOrder.model_validate(values)


def _sales_item(**overrides: object) -> SalesOrderItem:
    values: dict[str, object] = {
        "source_order_item_id": "item-1",
        "source_order_id": "order-1",
        "order_num": "RD0001",
        "sale_quantity": Decimal("2.5"),
        "sale_price": Decimal("10.25"),
    }
    values.update(overrides)
    return SalesOrderItem.model_validate(values)


def _shipment(**overrides: object) -> LogisticsShipment:
    values: dict[str, object] = {
        "source_shipment_id": "shipment-1",
        "express_num": "EXP0001",
        "transport_tonne": Decimal("12.345"),
        "state": 7,
    }
    values.update(overrides)
    return LogisticsShipment.model_validate(values)


def test_sales_order_preserves_order_head_grain_and_amount_semantics() -> None:
    order = _sales_order()

    assert order.source_order_id == "order-1"
    assert order.total_amount == Decimal("100.125")
    assert order.actual_payable_amount == Decimal("98.125")
    assert "currency" not in type(order).model_fields


def test_multiple_items_can_belong_to_one_order_without_fixing_sample_cardinality() -> None:
    first = _sales_item()
    second = _sales_item(source_order_item_id="item-2")

    assert first.source_order_id == second.source_order_id
    assert first.source_order_item_id != second.source_order_item_id


def test_line_sales_amount_is_calculated_and_cannot_be_supplied_as_source_fact() -> None:
    item = _sales_item()

    assert item.calculated_line_sales_amount == Decimal("25.625")
    assert item.model_dump()["calculated_line_sales_amount"] == Decimal("25.625")
    with pytest.raises(ValidationError, match="calculated_line_sales_amount"):
        _sales_item(calculated_line_sales_amount=Decimal("999"))


@pytest.mark.parametrize(
    ("factory", "field"),
    [
        (_sales_order, "total_amount"),
        (_sales_order, "actual_payable_amount"),
        (_sales_item, "sale_quantity"),
        (_sales_item, "sale_price"),
        (_shipment, "transport_tonne"),
        (_shipment, "carrier_freight_raw"),
    ],
)
def test_decimal_facts_reject_binary_float(factory: object, field: str) -> None:
    with pytest.raises(ValidationError, match="must use Decimal, not float"):
        factory(**{field: 1.25})  # type: ignore[operator]


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (
            SalesOrder,
            {
                "source_order_id": " ",
                "order_num": "RD0001",
                "order_date": datetime(2022, 6, 1),
                "order_status": 5,
                "sales_customer": "buyer-a",
                "total_amount": Decimal("1"),
                "actual_payable_amount": Decimal("1"),
            },
        ),
        (
            SalesOrderItem,
            {
                "source_order_item_id": "",
                "source_order_id": "order-1",
                "order_num": "RD0001",
                "sale_quantity": Decimal("1"),
                "sale_price": Decimal("1"),
            },
        ),
        (
            LogisticsShipment,
            {
                "source_shipment_id": "",
                "express_num": "EXP0001",
                "transport_tonne": Decimal("1"),
                "state": 7,
            },
        ),
    ],
)
def test_canonical_source_ids_are_required_and_non_empty(
    model: type[SalesOrder] | type[SalesOrderItem] | type[LogisticsShipment],
    values: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(values)


def test_bridge_supports_one_to_many_and_many_to_many_without_allocations() -> None:
    relations = (
        OrderShipmentBridge(
            source_order_id="order-1",
            source_shipment_id="shipment-1",
            order_num="RD0001",
            express_num="EXP0001",
            relation_type="source_ids",
            source_snapshot_ref=_profile_ref(),
        ),
        OrderShipmentBridge(
            source_order_id="order-1",
            source_shipment_id="shipment-2",
            order_num="RD0001",
            express_num="EXP0002",
            relation_type="source_ids",
            source_snapshot_ref=_profile_ref(),
        ),
        OrderShipmentBridge(
            source_order_id="order-2",
            source_shipment_id="shipment-1",
            order_num="RD0002",
            express_num="EXP0001",
            relation_type="resolved_exact_business_keys",
            source_snapshot_ref=_profile_ref(),
        ),
    )

    assert {(row.source_order_id, row.source_shipment_id) for row in relations} == {
        ("order-1", "shipment-1"),
        ("order-1", "shipment-2"),
        ("order-2", "shipment-1"),
    }
    assert not {
        "allocated_transport_tonne",
        "allocation_ratio",
        "allocated_amount",
    }.intersection(OrderShipmentBridge.model_fields)
    with pytest.raises(ValidationError):
        OrderShipmentBridge(
            source_order_id="order-1",
            source_shipment_id="shipment-1",
            relation_type="source_ids",
            source_snapshot_ref=_profile_ref(),
            allocated_transport_tonne=Decimal("12.345"),
        )

    with pytest.raises(ValidationError, match="DataProfile artifact"):
        OrderShipmentBridge(
            source_order_id="order-1",
            source_shipment_id="shipment-1",
            relation_type="source_ids",
            source_snapshot_ref=_profile_ref("row-policy.v1"),
        )


def test_driver_and_vehicle_are_child_relations_not_shipment_facts() -> None:
    driver = ShipmentDriverRelation(
        source_driver_relation_id="driver-relation-1",
        source_shipment_id="shipment-1",
        source_driver_id="driver-1",
    )
    vehicle = ShipmentVehicleRelation(
        source_vehicle_relation_id="vehicle-relation-1",
        source_shipment_id="shipment-1",
        source_vehicle_id="vehicle-1",
    )

    assert driver.source_shipment_id == vehicle.source_shipment_id
    assert "driver" not in LogisticsShipment.model_fields
    assert "vehicle_num" not in LogisticsShipment.model_fields
    assert "transport_tonne" not in ShipmentDriverRelation.model_fields
    assert "transport_tonne" not in ShipmentVehicleRelation.model_fields


def test_shipment_time_and_freight_names_preserve_p0_limitations() -> None:
    shipment = _shipment(
        receipt_uploaded_at=datetime(2022, 6, 2),
        carrier_freight_raw=Decimal("80"),
    )

    assert shipment.carrier_freight_semantics == "UNCONFIRMED"
    assert "delivery_date" not in LogisticsShipment.model_fields
    assert "out_time" not in LogisticsShipment.model_fields
