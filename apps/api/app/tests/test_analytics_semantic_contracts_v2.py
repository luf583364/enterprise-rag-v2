from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.analytics import sales_model
from app.domain.analytics.sales_model import (
    CanonicalSalesRecord,
    DimensionDefinitionV2,
    LogicalFieldFormulaInputV2,
    LogicalFieldRefV1,
    MetricDefinitionV2,
    MetricFormulaInputV2,
    MultiplyFormulaV2,
    RatioFormulaV2,
    StatusPolicyDefinitionV1,
    TimeRoleDefinitionV1,
)
from app.domain.analytics.semantic_refs import (
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)


def _field(entity: str, field_id: str) -> LogicalFieldRefV1:
    return LogicalFieldRefV1(
        source_entity=entity,
        logical_field_id=field_id,
        definition_version="v1",
    )


def _metric_ref(metric_id: str) -> MetricRefV2:
    return MetricRefV2(metric_id=metric_id, definition_version="v1")


def _sales_status_ref() -> StatusPolicyRefV1:
    return StatusPolicyRefV1(
        status_policy_id="sales_order_metric_validity",
        definition_version="v1",
    )


def _source_metric(**changes: object) -> MetricDefinitionV2:
    values: dict[str, object] = {
        "metric_id": "sales_order_count",
        "definition_version": "v1",
        "display_name": "销售订单数",
        "description": "按订单头规范主键去重后的有效销售订单数。",
        "source_entity": "sales_order",
        "fact_grain": "sales_order_head",
        "dedupe_key_refs": (_field("sales_order", "source_order_id"),),
        "logical_source_field": _field("sales_order", "source_order_id"),
        "aggregation": "count_distinct",
        "unit_code": "count",
        "unit_semantics_status": "CONFIRMED",
        "time_role_id": "sales_order_period",
        "time_role_version": "v1",
        "allowed_dimensions": (
            DimensionRefV2(dimension_id="sales_customer", definition_version="v1"),
        ),
        "status_policy_refs": (_sales_status_ref(),),
        "null_policy": "reject",
        "availability": "production_ready",
        "owner_decision_ref": "DA-P0-2026-08-21",
        "limitation_codes": (),
    }
    values.update(changes)
    return MetricDefinitionV2(**values)


def test_v1_sales_record_behavior_is_unchanged() -> None:
    record = CanonicalSalesRecord(
        sale_date="2026-08-21",
        order_id="order-1",
        sales_amount=Decimal("1.25"),
        order_status="completed",
        company_id="company-1",
    )

    assert record.currency == "CNY"
    record.region = "east"
    assert record.region == "east"


def test_order_head_metric_closes_grain_status_time_and_dimension_versions() -> None:
    metric = _source_metric()

    assert metric.fact_grain == "sales_order_head"
    assert metric.dedupe_key_refs[0].logical_field_id == "source_order_id"
    assert metric.require_production_ready() is metric
    with pytest.raises(ValidationError):
        metric.metric_id = "changed"


def test_calculated_line_amount_uses_typed_logical_fields_not_physical_columns() -> None:
    formula = MultiplyFormulaV2(
        inputs=(
            LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_quantity")),
            LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_price")),
        ),
        quantize=Decimal("0.001"),
    )
    metric = _source_metric(
        metric_id="calculated_line_sales_amount",
        source_entity="sales_order_item",
        fact_grain="sales_order_item",
        dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
        logical_source_field=None,
        formula=formula,
        aggregation="derived",
        unit_code="UNCONFIRMED",
        unit_semantics_status="UNCONFIRMED",
        availability="limited",
        limitation_codes=("CURRENCY_UNCONFIRMED",),
    )

    assert metric.formula is not None
    assert metric.formula.result_semantics == "calculated"
    with pytest.raises(ValidationError):
        _field("sales_order_item", "OR_ORDERPRODUCT.SALECOUNT")


def test_formula_decimal_rejects_binary_float() -> None:
    with pytest.raises(ValidationError, match="binary float"):
        MultiplyFormulaV2(
            inputs=(
                LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_quantity")),
                LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_price")),
            ),
            quantize=0.01,
        )


def test_unconfirmed_sales_quantity_and_freight_fail_closed_for_production() -> None:
    quantity = _source_metric(
        metric_id="sales_quantity_total",
        source_entity="sales_order_item",
        fact_grain="sales_order_item",
        dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
        logical_source_field=_field("sales_order_item", "sale_quantity"),
        aggregation="sum",
        unit_code="UNCONFIRMED",
        unit_semantics_status="UNCONFIRMED",
        availability="limited",
        limitation_codes=("SALE_QUANTITY_UNIT_UNCONFIRMED",),
    )
    freight = _source_metric(
        metric_id="carrier_freight_raw",
        source_entity="logistics_shipment",
        fact_grain="logistics_shipment",
        dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
        logical_source_field=_field("logistics_shipment", "carrier_freight_raw"),
        aggregation="sum",
        unit_code="UNCONFIRMED",
        unit_semantics_status="UNCONFIRMED",
        time_role_id="shipment_leave_out_period",
        allowed_dimensions=(),
        status_policy_refs=(
            StatusPolicyRefV1(status_policy_id="logistics_task_validity", definition_version="v1"),
        ),
        availability="disabled",
        limitation_codes=("FREIGHT_SEMANTICS_UNCONFIRMED",),
    )

    for metric in (quantity, freight):
        with pytest.raises(ValueError, match="not production-ready"):
            metric.require_production_ready()


def test_cross_unit_fulfillment_ratio_is_typed_but_disabled() -> None:
    metric = _source_metric(
        metric_id="fulfillment_ratio",
        source_entity="cross_domain",
        fact_grain="cross_domain_unallocated",
        dedupe_key_refs=(
            _field("sales_order", "source_order_id"),
            _field("logistics_shipment", "source_shipment_id"),
        ),
        logical_source_field=None,
        formula=RatioFormulaV2(
            numerator=MetricFormulaInputV2(metric_ref=_metric_ref("delivery_quantity_total")),
            denominator=MetricFormulaInputV2(metric_ref=_metric_ref("sales_quantity_total")),
            zero_denominator_policy="null_with_limitation",
        ),
        aggregation="derived",
        unit_code="ratio",
        unit_semantics_status="UNCONFIRMED",
        allowed_dimensions=(),
        availability="disabled",
        limitation_codes=(
            "CROSS_UNIT_COMPARISON_DISABLED",
            "ALLOCATION_POLICY_MISSING",
        ),
    )

    assert isinstance(metric.formula, RatioFormulaV2)
    with pytest.raises(ValueError, match="not production-ready"):
        metric.require_production_ready()


def test_p0_status_policies_support_metric_specific_sets_and_non_null_condition() -> None:
    sales = StatusPolicyDefinitionV1(
        status_policy_id="sales_order_metric_validity",
        definition_version="v1",
        display_name="有效销售订单状态",
        description="默认仅状态4和5，状态7单列。",
        source_entity="sales_order",
        included_statuses=(4, 5),
        separately_reported_statuses=(7,),
        excluded_statuses=(-1, 0, 1, 2, 3, 6),
        required_non_null_fields=(),
        owner_decision_ref="DA-P0-2026-08-21",
    )
    delivery = StatusPolicyDefinitionV1(
        status_policy_id="actual_outbound_delivery_validity",
        definition_version="v1",
        display_name="实际出库配送状态",
        description="状态6、7、8且出库时间非空。",
        source_entity="logistics_shipment",
        included_statuses=(6, 7, 8),
        separately_reported_statuses=(),
        excluded_statuses=(-1, 9),
        required_non_null_fields=(_field("logistics_shipment", "leave_out_at"),),
        owner_decision_ref="DA-P0-2026-08-21",
    )
    logistics_tasks = StatusPolicyDefinitionV1(
        status_policy_id="logistics_task_validity",
        definition_version="v1",
        display_name="有效物流任务状态",
        description="状态5、6、7、8进入有效任务范围。",
        source_entity="logistics_shipment",
        included_statuses=(5, 6, 7, 8),
        separately_reported_statuses=(),
        excluded_statuses=(-1, 9),
        required_non_null_fields=(),
        owner_decision_ref="DA-P0-2026-08-21",
    )
    delivered = StatusPolicyDefinitionV1(
        status_policy_id="delivered_completed_validity",
        definition_version="v1",
        display_name="已送达或完成状态",
        description="仅状态7和8，不推导实际送达时间。",
        source_entity="logistics_shipment",
        included_statuses=(7, 8),
        separately_reported_statuses=(),
        excluded_statuses=(-1, 9),
        required_non_null_fields=(),
        owner_decision_ref="DA-P0-2026-08-21",
    )

    assert sales.included_statuses == (4, 5)
    assert sales.separately_reported_statuses == (7,)
    assert delivery.required_non_null_fields[0].logical_field_id == "leave_out_at"
    assert logistics_tasks.included_statuses == (5, 6, 7, 8)
    assert delivered.included_statuses == (7, 8)


def test_customer_dimensions_remain_split_across_source_domains() -> None:
    sales_customer = DimensionDefinitionV2(
        dimension_id="sales_customer",
        definition_version="v1",
        display_name="销售客户",
        description="销售订单头的统一销售客户。",
        source_entity="sales_order",
        fact_grain="sales_order_head",
        logical_source_field=_field("sales_order", "sales_customer"),
        normalization="exact",
        semantic_role="sales_customer",
        cross_domain_resolution="exact_order_shipment_bridge_then_sales_customer",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )
    logistics_customer = DimensionDefinitionV2(
        dimension_id="logistics_customer",
        definition_version="v1",
        display_name="物流客户",
        description="运单侧客户，不自动等同销售客户。",
        source_entity="logistics_shipment",
        fact_grain="logistics_shipment",
        logical_source_field=_field("logistics_shipment", "logistics_customer"),
        normalization="exact",
        semantic_role="logistics_customer",
        cross_domain_resolution="not_applicable",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )

    assert sales_customer.semantic_role != logistics_customer.semantic_role
    with pytest.raises(ValidationError, match="cannot cross source domains"):
        DimensionDefinitionV2(
            **{
                **sales_customer.model_dump(),
                "source_entity": "logistics_shipment",
                "fact_grain": "logistics_shipment",
                "logical_source_field": _field("logistics_shipment", "logistics_customer"),
            }
        )


def test_time_roles_bind_only_declared_metrics_and_preserve_candidate_semantics() -> None:
    sales_period = TimeRoleDefinitionV1(
        time_role_id="sales_order_period",
        definition_version="v1",
        display_name="销售订单归期",
        description="销售指标按订单日期归期。",
        source_entity="sales_order",
        logical_source_field=_field("sales_order", "order_date"),
        applicable_metric_refs=(
            _metric_ref("sales_amount_total"),
            _metric_ref("sales_order_count"),
        ),
        semantic_kind="sales_order_period",
        availability="production_ready",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=(),
    )
    pickup = TimeRoleDefinitionV1(
        time_role_id="pickup_at_candidate",
        definition_version="v1",
        display_name="提货时间候选",
        description="计划/实际语义未确认。",
        source_entity="logistics_shipment",
        logical_source_field=_field("logistics_shipment", "pickup_at_candidate"),
        applicable_metric_refs=(_metric_ref("pickup_observation"),),
        semantic_kind="pickup_at_candidate",
        availability="pending_owner_confirmation",
        owner_decision_ref="DA-P0-2026-08-21",
        limitation_codes=("PICKUP_TIME_SEMANTICS_UNCONFIRMED",),
    )

    assert sales_period.applicable_metric_refs[0].definition_version == "v1"
    assert pickup.availability == "pending_owner_confirmation"


def test_duplicate_versioned_refs_and_extra_fields_fail_closed() -> None:
    duplicate_dimension = DimensionRefV2(dimension_id="sales_customer", definition_version="v1")
    with pytest.raises(ValidationError, match="allowed dimension refs"):
        _source_metric(allowed_dimensions=(duplicate_dimension, duplicate_dimension))
    with pytest.raises(ValidationError, match="exactly one version"):
        _source_metric(
            allowed_dimensions=(
                duplicate_dimension,
                DimensionRefV2(dimension_id="sales_customer", definition_version="v2"),
            )
        )
    with pytest.raises(ValidationError):
        MetricDefinitionV2(
            **{
                **_source_metric().model_dump(),
                "physical_column": "OR_ORDER.TOTALAMOUNT",
            }
        )


def test_semantic_definition_refs_are_one_shared_type_and_hash_exact_versions() -> None:
    metric_v1 = MetricRefV2(metric_id="sales_amount_total", definition_version="v1")
    metric_v2 = MetricRefV2(metric_id="sales_amount_total", definition_version="v2")

    assert sales_model.MetricDefinitionRefV2 is MetricRefV2
    assert sales_model.DimensionDefinitionRefV2 is DimensionRefV2
    assert sales_model.StatusPolicyDefinitionRefV1 is StatusPolicyRefV1
    assert metric_v1.ref_hash != metric_v2.ref_hash
    assert metric_v1.ref_hash == MetricRefV2.model_validate(metric_v1.model_dump()).ref_hash

    with pytest.raises(ValidationError):
        TimeRoleRefV2.model_validate(metric_v1.model_dump())
