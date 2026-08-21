from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.analytics.dimension_registry import (
    DA7A_FIRST_SLICE_DIMENSION_IDS,
    GOVERNED_DIMENSION_DEFINITIONS_V2,
    LOGISTICS_CUSTOMER_V1,
    P0_FIRST_SLICE_DIMENSION_IDS,
    PRODUCT_V1,
    SALES_CUSTOMER_V1,
    SALES_MONTH_V1,
    SHIPMENT_LEAVE_OUT_MONTH_V1,
    governed_dimension_by_id,
    resolve_dimension_alias,
)
from app.domain.analytics.metric_registry import (
    ACTUAL_OUTBOUND_VALIDITY_V1,
    CALCULATED_LINE_SALES_AMOUNT_V1,
    CARRIER_FREIGHT_RAW_V1,
    DELIVERY_QUANTITY_TOTAL_V1,
    FULFILLMENT_RATIO_V1,
    GOVERNED_METRIC_DEFINITIONS_V2,
    LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    LOCKED_SALES_AMOUNT_TOTAL_V1,
    LOCKED_SALES_ORDER_COUNT_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
    LOGISTICS_TASK_VALIDITY_V1,
    P0_TIME_ROLE_DEFINITIONS_V1,
    SALES_ACTUAL_PAYABLE_TOTAL_V1,
    SALES_AMOUNT_TOTAL_V1,
    SALES_ORDER_COUNT_V1,
    SALES_ORDER_METRIC_VALIDITY_V1,
    SALES_QUANTITY_TOTAL_V1,
    SHIPMENT_LEAVE_OUT_PERIOD_V1,
    aggregate_sales_order_metric_v2,
    governed_metric_by_id,
    resolve_metric_alias,
    validate_metric_dimensions_v2,
)
from app.domain.analytics.sales_logistics_model import SalesOrder
from app.domain.analytics.sales_model import MetricDefinitionV2
from app.domain.analytics.semantic_refs import DimensionRefV2

NOW = datetime(2026, 8, 21, 9, 0, tzinfo=timezone.utc)


def _order(
    source_order_id: str,
    *,
    status: int,
    total: str,
    payable: str,
    customer: str = "客户甲",
) -> SalesOrder:
    return SalesOrder(
        source_order_id=source_order_id,
        order_num=f"RD{source_order_id}",
        order_date=NOW,
        order_status=status,
        sales_customer=customer,
        total_amount=Decimal(total),
        actual_payable_amount=Decimal(payable),
    )


def _orders() -> tuple[SalesOrder, ...]:
    first = _order("1", status=4, total="10.25", payable="9.25")
    return (
        first,
        first,
        _order("2", status=5, total="20.75", payable="18.75"),
        _order("3", status=7, total="100", payable="90"),
        _order("4", status=1, total="1000", payable="900"),
        _order("5", status=42, total="10000", payable="9000"),
    )


def test_published_and_limited_governed_metrics_match_current_slices() -> None:
    queryable = {
        item.metric_id
        for item in GOVERNED_METRIC_DEFINITIONS_V2
        if item.availability in {"production_ready", "limited"}
    }

    assert queryable == {
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_order_count",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
        "delivery_quantity_total",
    }
    assert SALES_ORDER_COUNT_V1.require_production_ready() is SALES_ORDER_COUNT_V1
    assert LOCKED_SALES_ORDER_COUNT_V1.require_production_ready() is LOCKED_SALES_ORDER_COUNT_V1
    for amount_metric in (
        SALES_AMOUNT_TOTAL_V1,
        SALES_ACTUAL_PAYABLE_TOTAL_V1,
        LOCKED_SALES_AMOUNT_TOTAL_V1,
        LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    ):
        assert amount_metric.availability == "limited"
        assert amount_metric.unit_code == "UNCONFIRMED"
        assert amount_metric.limitation_codes == ("SOURCE_CURRENCY_UNCONFIRMED",)
        with pytest.raises(ValueError, match="not production-ready"):
            amount_metric.require_production_ready()

    assert {
        item.status_policy_refs[0].status_policy_id
        for item in (SALES_ORDER_COUNT_V1, SALES_AMOUNT_TOTAL_V1, SALES_ACTUAL_PAYABLE_TOTAL_V1)
    } == {"sales_order_metric_validity"}
    assert {
        item.status_policy_refs[0].status_policy_id
        for item in (
            LOCKED_SALES_ORDER_COUNT_V1,
            LOCKED_SALES_AMOUNT_TOTAL_V1,
            LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
        )
    } == {"locked_sales_order_only"}


@pytest.mark.parametrize(
    ("metric_id", "expected", "separate_expected", "unit"),
    (
        ("sales_order_count", Decimal("2"), Decimal("1"), "count"),
        ("sales_amount_total", Decimal("31.00"), Decimal("100"), "UNCONFIRMED"),
        (
            "sales_actual_payable_total",
            Decimal("28.00"),
            Decimal("90"),
            "UNCONFIRMED",
        ),
    ),
)
def test_each_enabled_metric_aggregates_order_heads_after_dedupe_and_status_filter(
    metric_id: str,
    expected: Decimal,
    separate_expected: Decimal,
    unit: str,
) -> None:
    result = aggregate_sales_order_metric_v2(metric_id, _orders())

    assert result.value == expected
    assert isinstance(result.value, Decimal)
    assert result.separately_reported_value == separate_expected
    assert isinstance(result.separately_reported_value, Decimal)
    assert result.unit_code == unit
    assert result.included_order_ids == ("1", "2")
    assert result.separately_reported_order_ids == ("3",)
    assert result.excluded_order_ids == ("4", "5")
    assert result.excluded_order_count == 2
    assert "SALES_ORDER_STATUS_EXCLUDED_WITH_LIMITATION" in result.limitation_codes


@pytest.mark.parametrize(
    ("metric_id", "expected", "unit"),
    (
        ("locked_sales_order_count", Decimal("1"), "count"),
        ("locked_sales_amount_total", Decimal("100"), "UNCONFIRMED"),
        ("locked_sales_actual_payable_total", Decimal("90"), "UNCONFIRMED"),
    ),
)
def test_locked_companion_metrics_use_only_status_seven_after_order_head_dedupe(
    metric_id: str,
    expected: Decimal,
    unit: str,
) -> None:
    result = aggregate_sales_order_metric_v2(metric_id, _orders())

    assert result.value == expected
    assert isinstance(result.value, Decimal)
    assert result.separately_reported_value == Decimal("0")
    assert result.unit_code == unit
    assert result.included_order_ids == ("3",)
    assert result.separately_reported_order_ids == ()
    assert result.excluded_order_ids == ("1", "2", "4", "5")
    assert result.excluded_order_count == 4


def test_conflicting_order_head_duplicates_fail_instead_of_double_counting() -> None:
    with pytest.raises(ValueError, match="conflicting duplicate"):
        aggregate_sales_order_metric_v2(
            "sales_amount_total",
            (
                _order("1", status=4, total="10", payable="9"),
                _order("1", status=4, total="11", payable="9"),
            ),
        )


def test_metric_dimensions_are_versioned_and_fail_closed_by_grain() -> None:
    month = DimensionRefV2(dimension_id="sales_month", definition_version="v1")
    accepted = aggregate_sales_order_metric_v2(
        "sales_order_count", _orders(), dimension_refs=(month,)
    )
    assert accepted.value == Decimal("2")

    for forbidden in ("product", "logistics_customer"):
        with pytest.raises(ValueError, match="does not allow"):
            aggregate_sales_order_metric_v2(
                "sales_amount_total",
                _orders(),
                dimension_refs=(DimensionRefV2(dimension_id=forbidden, definition_version="v1"),),
            )
    with pytest.raises(ValueError, match="order-head metric"):
        aggregate_sales_order_metric_v2("calculated_line_sales_amount", _orders())


def test_metric_contract_rejects_wrong_fact_grain() -> None:
    values = SALES_AMOUNT_TOTAL_V1.model_dump()
    values["fact_grain"] = "sales_order_item"
    with pytest.raises(ValidationError, match="fact grain"):
        MetricDefinitionV2.model_validate(values)


def test_actual_payable_and_calculated_or_freight_labels_cannot_change_meaning() -> None:
    assert SALES_ACTUAL_PAYABLE_TOTAL_V1.display_name == "实际应付金额"
    assert "不是实际收款、净收入或财务结算金额" in SALES_ACTUAL_PAYABLE_TOTAL_V1.description
    assert "计算值" in CALCULATED_LINE_SALES_AMOUNT_V1.display_name
    assert CALCULATED_LINE_SALES_AMOUNT_V1.fact_grain == "sales_order_item"
    assert CALCULATED_LINE_SALES_AMOUNT_V1.availability == "disabled"
    assert CARRIER_FREIGHT_RAW_V1.metric_id == "carrier_freight_raw"
    assert CARRIER_FREIGHT_RAW_V1.unit_semantics_status == "UNCONFIRMED"
    assert "物流成本" not in CARRIER_FREIGHT_RAW_V1.display_name
    assert resolve_metric_alias("物流成本").status == "not_found"


def test_delivery_quantity_is_published_without_enabling_cross_unit_metrics() -> None:
    assert SALES_QUANTITY_TOTAL_V1.unit_semantics_status == "UNCONFIRMED"
    assert SALES_QUANTITY_TOTAL_V1.availability == "disabled"
    assert DELIVERY_QUANTITY_TOTAL_V1.unit_code == "tonne"
    assert DELIVERY_QUANTITY_TOTAL_V1.unit_semantics_status == "CONFIRMED"
    assert DELIVERY_QUANTITY_TOTAL_V1.fact_grain == "logistics_shipment"
    assert DELIVERY_QUANTITY_TOTAL_V1.dedupe_key_refs[0].logical_field_id == ("source_shipment_id")
    assert DELIVERY_QUANTITY_TOTAL_V1.time_role_id == "shipment_leave_out_period"
    assert DELIVERY_QUANTITY_TOTAL_V1.allowed_dimensions == (
        DimensionRefV2(dimension_id="shipment_leave_out_month", definition_version="v1"),
    )
    assert DELIVERY_QUANTITY_TOTAL_V1.require_production_ready() is DELIVERY_QUANTITY_TOTAL_V1
    assert FULFILLMENT_RATIO_V1.availability == "disabled"
    assert "CROSS_UNIT_COMPARISON_DISABLED" in FULFILLMENT_RATIO_V1.limitation_codes
    for metric_id in (
        "sales_quantity_total",
        "fulfillment_ratio",
        "carrier_freight_raw",
    ):
        with pytest.raises(ValueError, match="not production-ready"):
            governed_metric_by_id(metric_id).require_production_ready()
    for unapproved_metric_id in (
        "unfulfilled_quantity",
        "sales_delivery_quantity_difference",
    ):
        with pytest.raises(KeyError):
            governed_metric_by_id(unapproved_metric_id)
    for unapproved_alias in (
        "未履约量",
        "销售配送数量差异",
        "实际送达时长",
        "提货到送达时长",
    ):
        assert resolve_metric_alias(unapproved_alias).status == "not_found"


def test_status_and_time_roles_match_owner_p0_without_delivery_time_inference() -> None:
    assert SALES_ORDER_METRIC_VALIDITY_V1.included_statuses == (4, 5)
    assert SALES_ORDER_METRIC_VALIDITY_V1.separately_reported_statuses == (7,)
    assert LOCKED_SALES_ORDER_ONLY_V1.included_statuses == (7,)
    assert LOCKED_SALES_ORDER_ONLY_V1.separately_reported_statuses == ()
    assert LOGISTICS_TASK_VALIDITY_V1.included_statuses == (5, 6, 7, 8)
    assert LOGISTICS_TASK_VALIDITY_V1.excluded_statuses == (-1, 0, 1, 2, 3, 4, 9)
    assert ACTUAL_OUTBOUND_VALIDITY_V1.included_statuses == (6, 7, 8)
    assert ACTUAL_OUTBOUND_VALIDITY_V1.excluded_statuses == (-1, 0, 1, 2, 3, 4, 5, 9)
    assert (
        ACTUAL_OUTBOUND_VALIDITY_V1.required_non_null_fields[0].logical_field_id == "leave_out_at"
    )
    assert SHIPMENT_LEAVE_OUT_PERIOD_V1.availability == "production_ready"
    assert SHIPMENT_LEAVE_OUT_PERIOD_V1.limitation_codes == ()
    assert SHIPMENT_LEAVE_OUT_PERIOD_V1.logical_source_field.logical_field_id == "leave_out_at"
    assert {item.time_role_id for item in P0_TIME_ROLE_DEFINITIONS_V1} == {
        "sales_order_period",
        "shipment_leave_out_period",
    }
    assert all(
        item.logical_source_field.logical_field_id != "receipt_uploaded_at"
        for item in P0_TIME_ROLE_DEFINITIONS_V1
    )


def test_period_and_customer_dimensions_preserve_time_role_and_domain_grain() -> None:
    assert len(GOVERNED_DIMENSION_DEFINITIONS_V2) == 7
    assert SALES_MONTH_V1.semantic_role == "period"
    assert SALES_MONTH_V1.time_role_id == "sales_order_period"
    assert SHIPMENT_LEAVE_OUT_MONTH_V1.semantic_role == "period"
    assert SHIPMENT_LEAVE_OUT_MONTH_V1.fact_grain == "logistics_shipment"
    assert SHIPMENT_LEAVE_OUT_MONTH_V1.time_role_id == "shipment_leave_out_period"
    assert SHIPMENT_LEAVE_OUT_MONTH_V1.availability == "production_ready"
    assert SALES_CUSTOMER_V1.fact_grain == "sales_order_head"
    assert SALES_CUSTOMER_V1.logical_source_field.logical_field_id == "sales_customer"
    assert LOGISTICS_CUSTOMER_V1.semantic_role == "logistics_customer"
    assert LOGISTICS_CUSTOMER_V1.availability == "disabled"
    assert PRODUCT_V1.fact_grain == "sales_order_item"
    assert PRODUCT_V1.availability == "disabled"
    assert governed_dimension_by_id("sales_customer") is SALES_CUSTOMER_V1
    assert governed_dimension_by_id("sales_month") is SALES_MONTH_V1
    assert governed_dimension_by_id("shipment_leave_out_month") is SHIPMENT_LEAVE_OUT_MONTH_V1
    with pytest.raises(KeyError):
        governed_dimension_by_id("month")
    assert P0_FIRST_SLICE_DIMENSION_IDS == ("sales_month",)
    assert SALES_CUSTOMER_V1.dimension_id not in P0_FIRST_SLICE_DIMENSION_IDS
    assert DA7A_FIRST_SLICE_DIMENSION_IDS == ("shipment_leave_out_month",)


def test_delivery_semantics_fail_closed_for_wrong_grain_unit_or_time_dimension() -> None:
    wrong_grain = DELIVERY_QUANTITY_TOTAL_V1.model_dump()
    wrong_grain["fact_grain"] = "sales_order_head"
    with pytest.raises(ValidationError, match="fact grain"):
        MetricDefinitionV2.model_validate(wrong_grain)

    unconfirmed_unit = DELIVERY_QUANTITY_TOTAL_V1.model_dump()
    unconfirmed_unit["unit_semantics_status"] = "UNCONFIRMED"
    with pytest.raises(ValidationError, match="unconfirmed unit semantics"):
        MetricDefinitionV2.model_validate(unconfirmed_unit)

    with pytest.raises(ValueError, match="does not allow"):
        validate_metric_dimensions_v2(
            DELIVERY_QUANTITY_TOTAL_V1,
            (DimensionRefV2(dimension_id="sales_month", definition_version="v1"),),
        )


def test_controlled_chinese_aliases_return_clarification_instead_of_guessing() -> None:
    amount = resolve_metric_alias("金额")
    customer = resolve_dimension_alias("客户")
    period = resolve_dimension_alias("时间")
    month = resolve_dimension_alias("月")

    assert amount.status == "clarification_required"
    assert set(amount.candidate_ids) == {
        "sales_amount_total",
        "sales_actual_payable_total",
        "calculated_line_sales_amount",
    }
    assert customer.status == "clarification_required"
    assert customer.resolved_id is None
    assert period.status == "clarification_required"
    assert month.status == "clarification_required"
    assert resolve_metric_alias("实际应付金额").resolved_id == "sales_actual_payable_total"
    assert resolve_dimension_alias("销售客户").resolved_id == "sales_customer"
    assert resolve_dimension_alias("出库月").resolved_id == "shipment_leave_out_month"


def test_routing_facing_registry_repr_does_not_leak_physical_source_columns() -> None:
    public_registry_repr = repr(
        (
            GOVERNED_METRIC_DEFINITIONS_V2,
            GOVERNED_DIMENSION_DEFINITIONS_V2,
            SALES_ORDER_METRIC_VALIDITY_V1,
            ACTUAL_OUTBOUND_VALIDITY_V1,
            P0_TIME_ROLE_DEFINITIONS_V1,
        )
    ).upper()

    for forbidden in (
        "TOTALAMOUNT",
        "REALTOTALPRICE",
        "BUYCOMPANYNAME",
        "TRANSPORTTONNE",
        "EXPRESSORDERID",
        "LEAVEOUTDATE",
        "EXP_FREIGHT",
        "DELIVERYTIME",
        "PICKDATE",
        "OR_ORDER",
        "SENDERCOMPANY",
        "CELLPHONE",
        "IDCARD",
        "SHIPTO",
        "ADDRESS",
        "DRIVER_PHONE",
        "DRIVER_ID_CARD",
    ):
        assert forbidden not in public_registry_repr
