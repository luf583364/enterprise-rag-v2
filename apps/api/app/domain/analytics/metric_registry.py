"""Metric registrations for the isolated Smoke Dataset.

Production candidates intentionally remain pending until the owner confirms
the Oracle field mapping and business definitions.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
import re

from pydantic import field_validator, model_validator

from app.domain.analytics.sales_logistics_model import SalesOrder
from app.domain.analytics.sales_model import (
    DerivedFormula,
    LogicalFieldFormulaInputV2,
    LogicalFieldRefV1,
    MetricDefinition,
    MetricDefinitionV2,
    MetricFormulaInputV2,
    MultiplyFormulaV2,
    RatioFormulaV2,
    StatusPolicyDefinitionV1,
    TimeRoleDefinitionV1,
)
from app.domain.analytics.semantic_alias_registry import (
    SemanticAliasResolutionV1,
    resolve_controlled_alias,
)
from app.domain.analytics.semantic_refs import DimensionRefV2, MetricRefV2, StatusPolicyRefV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

SMOKE_VALIDITY_FILTER = "smoke_exclude_cancelled"
SOURCE_CURRENCY_UNCONFIRMED_LIMITATION = "SOURCE_CURRENCY_UNCONFIRMED"

SMOKE_METRICS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="sales_amount_total",
        display_name="Sales amount",
        value_kind="money",
        unit="CNY",
        aggregation="sum",
        source_field="sales_amount",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.1",
    ),
    MetricDefinition(
        metric_id="sales_quantity_total",
        display_name="Sales quantity",
        value_kind="quantity",
        unit=None,
        aggregation="sum",
        source_field="quantity",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.4",
    ),
    MetricDefinition(
        metric_id="order_count",
        display_name="Order count",
        value_kind="count",
        unit="orders",
        aggregation="count_distinct",
        source_field="order_id",
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.3",
    ),
    MetricDefinition(
        metric_id="avg_order_value",
        display_name="Average order value",
        value_kind="money",
        unit="CNY",
        aggregation="derived",
        source_field=None,
        formula=DerivedFormula(
            numerator_metric_id="sales_amount_total",
            denominator_metric_id="order_count",
        ),
        validity_filter_ref=SMOKE_VALIDITY_FILTER,
        status="ready",
        owner_decision_ref="§12.1,§12.3",
    ),
)

PRODUCTION_MAPPING_CANDIDATES: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="oracle_sales_amount_total",
        display_name="Oracle sales amount (mapping pending)",
        value_kind="money",
        unit="CNY",
        aggregation="sum",
        source_field="sales_amount",
        validity_filter_ref=None,
        status="pending_owner_confirmation",
        owner_decision_ref="§12.1,§12.3",
    ),
    MetricDefinition(
        metric_id="oracle_sales_quantity_total",
        display_name="Oracle sales quantity (mapping pending)",
        value_kind="quantity",
        unit=None,
        aggregation="sum",
        source_field="quantity",
        validity_filter_ref=None,
        status="pending_owner_confirmation",
        owner_decision_ref="§12.4",
    ),
)

METRIC_REGISTRY = SMOKE_METRICS + PRODUCTION_MAPPING_CANDIDATES


def metric_by_id(metric_id: str) -> MetricDefinition:
    for definition in METRIC_REGISTRY:
        if definition.metric_id == metric_id:
            return definition
    raise KeyError(metric_id)


def is_available_for_production(definition: MetricDefinition) -> bool:
    """Production use requires a confirmed, non-Smoke registration.

    Batch 2 deliberately exposes no such registration. This guard is a stable
    assertion point for the Batch 3 planner rather than a query implementation.
    """

    return definition.status == "ready" and definition not in SMOKE_METRICS


# DA-4 extends this existing registry module with versioned governed semantics.
# The legacy Smoke registry above remains compatibility-only and is never
# treated as a source of production Oracle meanings.

P0_OWNER_DECISION_REF = "DA-P0-2026-08-21"


def _field(source_entity: str, logical_field_id: str) -> LogicalFieldRefV1:
    return LogicalFieldRefV1(
        source_entity=source_entity,
        logical_field_id=logical_field_id,
        definition_version="v1",
    )


def _dimension(dimension_id: str) -> DimensionRefV2:
    return DimensionRefV2(dimension_id=dimension_id, definition_version="v1")


def _metric(metric_id: str) -> MetricRefV2:
    return MetricRefV2(metric_id=metric_id, definition_version="v1")


SALES_ORDER_METRIC_VALIDITY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="sales_order_metric_validity",
    definition_version="v1",
    display_name="有效销售订单状态",
    description="默认仅状态 4 和 5；状态 7 单列且不计入默认销售指标。",
    source_entity="sales_order",
    included_statuses=(4, 5),
    separately_reported_statuses=(7,),
    excluded_statuses=(-1, 0, 1, 2, 3, 6),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

LOCKED_SALES_ORDER_ONLY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="locked_sales_order_only",
    definition_version="v1",
    display_name="Locked sales orders only",
    description=(
        "Includes only source status 7 for separate locked-order observations; "
        "it never contributes to the default status 4/5 sales metrics."
    ),
    source_entity="sales_order",
    included_statuses=(7,),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 0, 1, 2, 3, 4, 5, 6),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

COMPLETED_SALES_ORDER_ONLY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="completed_sales_order_only",
    definition_version="v1",
    display_name="已完结销售订单状态",
    description="仅状态 5（已完结）；状态 4 不作为已完结，状态 7 仍仅单列观察。",
    source_entity="sales_order",
    included_statuses=(5,),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 0, 1, 2, 3, 4, 6, 7),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

LOGISTICS_TASK_VALIDITY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="logistics_task_validity",
    definition_version="v1",
    display_name="有效物流任务状态",
    description="仅状态 5、6、7、8；状态 9 作废和 -1 锁定不计入。",
    source_entity="logistics_shipment",
    included_statuses=(5, 6, 7, 8),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 0, 1, 2, 3, 4, 9),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

ACTUAL_OUTBOUND_VALIDITY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="actual_outbound_delivery_validity",
    definition_version="v1",
    display_name="实际出库配送状态",
    description="仅状态 6、7、8 且出库时间非空。",
    source_entity="logistics_shipment",
    included_statuses=(6, 7, 8),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 0, 1, 2, 3, 4, 5, 9),
    required_non_null_fields=(_field("logistics_shipment", "leave_out_at"),),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

DELIVERED_COMPLETED_VALIDITY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="delivered_completed_validity",
    definition_version="v1",
    display_name="已送达或完成状态",
    description="仅状态 7、8；不把回单上传时间解释为实际送达时间。",
    source_entity="logistics_shipment",
    included_statuses=(7, 8),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 0, 1, 2, 3, 4, 5, 6, 9),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

P0_STATUS_POLICY_DEFINITIONS_V1 = (
    SALES_ORDER_METRIC_VALIDITY_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
    COMPLETED_SALES_ORDER_ONLY_V1,
    LOGISTICS_TASK_VALIDITY_V1,
    ACTUAL_OUTBOUND_VALIDITY_V1,
    DELIVERED_COMPLETED_VALIDITY_V1,
)

_SALES_DIMENSIONS = tuple(
    _dimension(item) for item in ("sales_year", "sales_quarter", "sales_month", "sales_customer")
)
_SALES_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=SALES_ORDER_METRIC_VALIDITY_V1.status_policy_id,
    definition_version=SALES_ORDER_METRIC_VALIDITY_V1.definition_version,
)
_LOCKED_SALES_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=LOCKED_SALES_ORDER_ONLY_V1.status_policy_id,
    definition_version=LOCKED_SALES_ORDER_ONLY_V1.definition_version,
)
_COMPLETED_SALES_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=COMPLETED_SALES_ORDER_ONLY_V1.status_policy_id,
    definition_version=COMPLETED_SALES_ORDER_ONLY_V1.definition_version,
)
_LOGISTICS_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=LOGISTICS_TASK_VALIDITY_V1.status_policy_id,
    definition_version=LOGISTICS_TASK_VALIDITY_V1.definition_version,
)
_DELIVERED_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=DELIVERED_COMPLETED_VALIDITY_V1.status_policy_id,
    definition_version=DELIVERED_COMPLETED_VALIDITY_V1.definition_version,
)
_ACTUAL_OUTBOUND_STATUS_REF = StatusPolicyRefV1(
    status_policy_id=ACTUAL_OUTBOUND_VALIDITY_V1.status_policy_id,
    definition_version=ACTUAL_OUTBOUND_VALIDITY_V1.definition_version,
)
_CROSS_DOMAIN_DEDUPE_KEYS = (
    _field("sales_order", "source_order_id"),
    _field("logistics_shipment", "source_shipment_id"),
)
_SHIPMENT_DIMENSIONS = tuple(
    _dimension(item)
    for item in (
        "shipment_leave_out_year",
        "shipment_leave_out_quarter",
        "shipment_leave_out_month",
        "carrier",
        "origin_city",
        "destination_city",
        "shipment_status",
    )
)

SALES_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="sales_order_count",
    definition_version="v1",
    display_name="销售订单数",
    description="状态 4、5 的销售订单按 source_order_id 去重计数；状态 7 单列不计入。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "source_order_id"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SALES_AMOUNT_TOTAL_V1 = MetricDefinitionV2(
    metric_id="sales_amount_total",
    definition_version="v1",
    display_name="销售额",
    description="订单头 total_amount 逻辑值，按 source_order_id 去重后汇总。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "total_amount"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
)

SALES_ACTUAL_PAYABLE_TOTAL_V1 = MetricDefinitionV2(
    metric_id="sales_actual_payable_total",
    definition_version="v1",
    display_name="实际应付金额",
    description="订单头 actual_payable_amount 逻辑值所表达的源系统实际应付金额；不是实际收款、净收入或财务结算金额。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "actual_payable_amount"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
)

LOCKED_SALES_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="locked_sales_order_count",
    definition_version="v1",
    display_name="Locked sales order count",
    description=(
        "Count of status 7 sales-order heads deduplicated by source_order_id; "
        "reported separately from default sales_order_count."
    ),
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "source_order_id"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_LOCKED_SALES_STATUS_REF,),
    null_policy="reject",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

LOCKED_SALES_AMOUNT_TOTAL_V1 = MetricDefinitionV2(
    metric_id="locked_sales_amount_total",
    definition_version="v1",
    display_name="Locked sales amount",
    description=(
        "Status 7 order-head total_amount deduplicated by source_order_id; "
        "reported separately and never included in default sales_amount_total."
    ),
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "total_amount"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_LOCKED_SALES_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
)

LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1 = MetricDefinitionV2(
    metric_id="locked_sales_actual_payable_total",
    definition_version="v1",
    display_name="Locked sales actual payable amount",
    description=(
        "Status 7 order-head actual_payable_amount deduplicated by source_order_id; "
        "it is not actual receipt, net revenue, or financial settlement."
    ),
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "actual_payable_amount"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_LOCKED_SALES_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
)

CALCULATED_LINE_SALES_AMOUNT_V1 = MetricDefinitionV2(
    metric_id="calculated_line_sales_amount",
    definition_version="v1",
    display_name="产品明细销售金额（计算值）",
    description="销售明细 sale_quantity × sale_price 的计算值，不替代订单头销售额。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    formula=MultiplyFormulaV2(
        inputs=(
            LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_quantity")),
            LogicalFieldFormulaInputV2(field_ref=_field("sales_order_item", "sale_price")),
        )
    ),
    aggregation="derived",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(_dimension("product"),),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    ),
)

SALES_QUANTITY_TOTAL_V1 = MetricDefinitionV2(
    metric_id="sales_quantity_total",
    definition_version="v1",
    display_name="销售数量（单位未确认）",
    description="销售明细数量；单位确认前不得用于跨域履约或差异计算。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    logical_source_field=_field("sales_order_item", "sale_quantity"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(_dimension("product"),),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
    ),
)

SALES_NO_SEND_QUANTITY_V1 = MetricDefinitionV2(
    metric_id="sales_no_send_quantity",
    definition_version="v1",
    display_name="未发货数量（禁用）",
    description="订单商品明细 no_send_quantity；源字段映射及数量单位确认前不可执行。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    logical_source_field=_field("sales_order_item", "no_send_quantity"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=tuple(
        _dimension(item) for item in ("producer", "sales_category", "product")
    ),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="exclude_with_limitation",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
    ),
)

SALES_SENT_QUANTITY_V1 = MetricDefinitionV2(
    metric_id="sales_sent_quantity",
    definition_version="v1",
    display_name="已发货数量（禁用）",
    description="拟由销售数量减未发货数量确定；源映射、单位和确定性减法合同闭合前不可执行。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=tuple(
        _dimension(item) for item in ("producer", "sales_category", "product")
    ),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
        "DETERMINISTIC_SUBTRACTION_OPERATOR_UNPUBLISHED",
    ),
)

SALES_NO_SEND_RATE_V1 = MetricDefinitionV2(
    metric_id="sales_no_send_rate",
    definition_version="v1",
    display_name="未发货率（禁用）",
    description="未发货数量占销售数量的比例；数量单位和明细绑定闭合前不可执行。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    formula=RatioFormulaV2(
        numerator=MetricFormulaInputV2(metric_ref=_metric("sales_no_send_quantity")),
        denominator=MetricFormulaInputV2(metric_ref=_metric("sales_quantity_total")),
        zero_denominator_policy="null_with_limitation",
    ),
    aggregation="derived",
    unit_code="ratio",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=tuple(
        _dimension(item) for item in ("producer", "sales_category", "product")
    ),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
    ),
)

SALES_AVG_ORDER_AMOUNT_V1 = MetricDefinitionV2(
    metric_id="sales_avg_order_amount",
    definition_version="v1",
    display_name="平均订单金额",
    description="销售额除以状态 4、5 的去重销售订单数；源金额币种未确认。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    formula=RatioFormulaV2(
        numerator=MetricFormulaInputV2(metric_ref=_metric("sales_amount_total")),
        denominator=MetricFormulaInputV2(metric_ref=_metric("sales_order_count")),
        zero_denominator_policy="null_with_limitation",
    ),
    aggregation="derived",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
)

SALES_AVG_UNIT_PRICE_WEIGHTED_V1 = MetricDefinitionV2(
    metric_id="sales_avg_unit_price_weighted",
    definition_version="v1",
    display_name="加权平均销售单价（禁用）",
    description="产品明细计算金额除以销售数量；明细绑定、币种与数量单位确认前不可执行。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    dedupe_key_refs=(_field("sales_order_item", "source_order_item_id"),),
    formula=RatioFormulaV2(
        numerator=MetricFormulaInputV2(metric_ref=_metric("calculated_line_sales_amount")),
        denominator=MetricFormulaInputV2(metric_ref=_metric("sales_quantity_total")),
        zero_denominator_policy="null_with_limitation",
    ),
    aggregation="derived",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=tuple(
        _dimension(item) for item in ("producer", "sales_category", "product")
    ),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "SALES_ORDER_ITEM_BINDING_UNPUBLISHED",
        "SALE_QUANTITY_UNIT_UNCONFIRMED",
        SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
    ),
)

SALES_CUSTOMER_COUNT_V1 = MetricDefinitionV2(
    metric_id="sales_customer_count",
    definition_version="v1",
    display_name="客户数量",
    description="状态 4、5 的销售订单头按 sales_customer 去重计数。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "sales_customer"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=tuple(
        _dimension(item) for item in ("sales_year", "sales_quarter", "sales_month")
    ),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="exclude_with_limitation",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SALES_COMPLETED_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="sales_completed_order_count",
    definition_version="v1",
    display_name="完结订单数",
    description="状态 5 的销售订单按 source_order_id 去重计数。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    logical_source_field=_field("sales_order", "source_order_id"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(_COMPLETED_SALES_STATUS_REF,),
    null_policy="reject",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SALES_CANCELLED_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="sales_cancelled_order_count",
    definition_version="v1",
    display_name="取消订单数（状态待确认）",
    description="源取消订单状态码尚未获得 Owner 确认，因此不发布可执行状态过滤。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    aggregation="unavailable",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(),
    null_policy="reject",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CANCELLED_SALES_ORDER_STATUS_UNCONFIRMED",),
)

SALES_COMPLETION_RATE_V1 = MetricDefinitionV2(
    metric_id="sales_completion_rate",
    definition_version="v1",
    display_name="订单完成率",
    description="完成率的分母 cohort 尚未获得 Owner 确认，因此不发布可执行公式。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    dedupe_key_refs=(_field("sales_order", "source_order_id"),),
    aggregation="unavailable",
    unit_code="ratio",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=_SALES_DIMENSIONS,
    status_policy_refs=(),
    null_policy="reject",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SALES_COMPLETION_RATE_COHORT_UNCONFIRMED",),
)

DELIVERY_QUANTITY_TOTAL_V1 = MetricDefinitionV2(
    metric_id="delivery_quantity_total",
    definition_version="v1",
    display_name="实际出库配送吨数",
    description="运单状态 6、7、8 且 leave_out_at 非空的 transport_tonne 逻辑值汇总。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    logical_source_field=_field("logistics_shipment", "transport_tonne"),
    aggregation="sum",
    unit_code="tonne",
    unit_semantics_status="CONFIRMED",
    time_role_id="shipment_leave_out_period",
    time_role_version="v1",
    allowed_dimensions=_SHIPMENT_DIMENSIONS,
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="actual_outbound_delivery_validity",
            definition_version="v1",
        ),
    ),
    null_policy="reject",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

CARRIER_FREIGHT_RAW_V1 = MetricDefinitionV2(
    metric_id="carrier_freight_raw",
    definition_version="v1",
    display_name="承运方运价原始值（语义未确认）",
    description="carrier_freight_raw 逻辑原始值；不是已确认物流成本、每吨价格或整单结算金额。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    logical_source_field=_field("logistics_shipment", "carrier_freight_raw"),
    aggregation="sum",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="shipment_leave_out_period",
    time_role_version="v1",
    allowed_dimensions=(_dimension("logistics_customer"),),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="logistics_task_validity",
            definition_version="v1",
        ),
    ),
    null_policy="exclude_with_limitation",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("FREIGHT_UNIT_AND_SETTLEMENT_SEMANTICS_UNCONFIRMED",),
)

SHIPMENT_COUNT_V1 = MetricDefinitionV2(
    metric_id="shipment_count",
    definition_version="v1",
    display_name="实际出库运单数量",
    description="状态 6、7、8 且 leave_out_at 非空的运单按 source_shipment_id 去重计数。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    logical_source_field=_field("logistics_shipment", "source_shipment_id"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="shipment_leave_out_period",
    time_role_version="v1",
    allowed_dimensions=_SHIPMENT_DIMENSIONS,
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="actual_outbound_delivery_validity",
            definition_version="v1",
        ),
    ),
    null_policy="reject",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SHIPMENT_FREIGHT_TOTAL_V1 = MetricDefinitionV2(
    metric_id="shipment_freight_total",
    definition_version="v1",
    display_name="物流运费总额（禁用）",
    description="carrier_freight_raw 尚不能解释为每吨价格、整单金额或结算成本，因此不得汇总为物流成本。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="shipment_leave_out_period",
    time_role_version="v1",
    allowed_dimensions=_SHIPMENT_DIMENSIONS,
    status_policy_refs=(_LOGISTICS_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("FREIGHT_UNIT_AND_SETTLEMENT_SEMANTICS_UNCONFIRMED",),
)

SHIPMENT_DELIVERED_COUNT_V1 = MetricDefinitionV2(
    metric_id="shipment_delivered_count",
    definition_version="v1",
    display_name="已送达或完成运单数（创建 cohort）",
    description="状态 7、8 运单按 source_shipment_id 去重；仅能按流向创建 cohort 观察，不代表实际送达归期。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    logical_source_field=_field("logistics_shipment", "source_shipment_id"),
    aggregation="count_distinct",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="flow_created_at",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_DELIVERED_STATUS_REF,),
    null_policy="reject",
    availability="limited",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("ACTUAL_DELIVERY_TIME_UNAVAILABLE_CREATED_COHORT_ONLY",),
)

SHIPMENT_DELIVERY_RATE_V1 = MetricDefinitionV2(
    metric_id="shipment_delivery_rate",
    definition_version="v1",
    display_name="送达率（分母与归期待确认）",
    description="送达/完成状态已确认，但默认 cohort、分母和归期尚未获得 Owner 确认。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    aggregation="unavailable",
    unit_code="ratio",
    unit_semantics_status="CONFIRMED",
    time_role_id="flow_created_at",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(),
    null_policy="reject",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SHIPMENT_DELIVERY_RATE_COHORT_UNCONFIRMED",),
)

SHIPMENT_AVG_ORDER_TO_OUTBOUND_DAYS_V1 = MetricDefinitionV2(
    metric_id="shipment_avg_order_to_outbound_days",
    definition_version="v1",
    display_name="下单到出库平均天数（禁用）",
    description="需要精确订单运单桥、平均粒度和 1900 日期哨兵策略；这些前置尚未闭合。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="day",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "ORDER_SHIPMENT_BRIDGE_UNPUBLISHED",
        "DURATION_GRAIN_UNCONFIRMED",
        "SENTINEL_DATE_POLICY_UNCONFIRMED",
    ),
)

SHIPMENT_AVG_PICKUP_TO_DELIVERY_DAYS_V1 = MetricDefinitionV2(
    metric_id="shipment_avg_pickup_to_delivery_days",
    definition_version="v1",
    display_name="提货到送达平均天数（禁用）",
    description="pickup_at_candidate 计划/实际语义未确认，receipt_uploaded_at 不是实际送达时间。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    dedupe_key_refs=(_field("logistics_shipment", "source_shipment_id"),),
    aggregation="unavailable",
    unit_code="day",
    unit_semantics_status="CONFIRMED",
    time_role_id="pickup_at_candidate",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_DELIVERED_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "PICKUP_TIME_SEMANTICS_UNCONFIRMED",
        "ACTUAL_DELIVERY_TIME_UNAVAILABLE",
    ),
)

FULFILLMENT_RATIO_V1 = MetricDefinitionV2(
    metric_id="fulfillment_ratio",
    definition_version="v1",
    display_name="履约率（禁用）",
    description="销售数量单位与物流吨数一致前禁用，不做隐式换算。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=(
        _field("sales_order", "source_order_id"),
        _field("logistics_shipment", "source_shipment_id"),
    ),
    formula=RatioFormulaV2(
        numerator=MetricFormulaInputV2(metric_ref=_metric("delivery_quantity_total")),
        denominator=MetricFormulaInputV2(metric_ref=_metric("sales_quantity_total")),
        zero_denominator_policy="null_with_limitation",
    ),
    aggregation="derived",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF,),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

ORDER_FULFILLMENT_QUANTITY_V1 = MetricDefinitionV2(
    metric_id="order_fulfillment_quantity",
    definition_version="v1",
    display_name="已配送数量（禁用）",
    description="销售数量单位与物流吨数一致且有正式分摊规则前不可按订单发布已配送数量。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF, _ACTUAL_OUTBOUND_STATUS_REF),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

ORDER_UNFULFILLED_QUANTITY_V1 = MetricDefinitionV2(
    metric_id="order_unfulfilled_quantity",
    definition_version="v1",
    display_name="未履约数量（禁用）",
    description="不得把无物流记录或未分摊运单默认为 0；跨域单位与分摊规则闭合前不可执行。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF, _ACTUAL_OUTBOUND_STATUS_REF),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

ORDER_FULFILLMENT_RATE_V1 = MetricDefinitionV2(
    metric_id="order_fulfillment_rate",
    definition_version="v1",
    display_name="订单履约率（禁用）",
    description="计划要求的规范指标 ID；单位一致和分摊规则确认前无可执行公式。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF, _ACTUAL_OUTBOUND_STATUS_REF),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

ORDER_SHIPMENT_QUANTITY_GAP_V1 = MetricDefinitionV2(
    metric_id="order_shipment_quantity_gap",
    definition_version="v1",
    display_name="销售数量与配送量差异（禁用）",
    description="销售数量单位与吨不一致且运单不可复制到多个订单或商品，因此差异指标不可执行。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="UNCONFIRMED",
    unit_semantics_status="UNCONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF, _ACTUAL_OUTBOUND_STATUS_REF),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

UNFULFILLED_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="unfulfilled_order_count",
    definition_version="v1",
    display_name="未完全履约订单数（禁用）",
    description="未履约判定依赖跨单位比较和正式分摊；无物流记录不能自动视作数量 0。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(_SALES_STATUS_REF, _ACTUAL_OUTBOUND_STATUS_REF),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CROSS_UNIT_COMPARISON_DISABLED", "ALLOCATION_POLICY_MISSING"),
)

LATE_OUTBOUND_ORDER_COUNT_V1 = MetricDefinitionV2(
    metric_id="late_outbound_order_count",
    definition_version="v1",
    display_name="超时出库订单数（规则待确认）",
    description="SLA 阈值、起止时间、订单/运单粒度及桥接规则尚未获得 Owner 确认。",
    source_entity="cross_domain",
    fact_grain="cross_domain_unallocated",
    dedupe_key_refs=_CROSS_DOMAIN_DEDUPE_KEYS,
    aggregation="unavailable",
    unit_code="count",
    unit_semantics_status="CONFIRMED",
    time_role_id="sales_order_period",
    time_role_version="v1",
    allowed_dimensions=(),
    status_policy_refs=(),
    null_policy="reject",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(
        "OUTBOUND_SLA_RULE_UNCONFIRMED",
        "ORDER_SHIPMENT_BRIDGE_UNPUBLISHED",
        "SENTINEL_DATE_POLICY_UNCONFIRMED",
    ),
)

# Owner confirmed the LF sales source currency on 2026-10-19; V1 remains immutable for replay.
LF_CNY_SALES_METRICS_V2 = tuple(
    MetricDefinitionV2.model_validate(
        {
            **definition.model_dump(),
            "definition_version": "v2",
            "unit_code": "CNY",
            "unit_semantics_status": "CONFIRMED",
            "availability": "production_ready",
            "owner_decision_ref": "LF-SALES-CNY-2026-10-19",
            "limitation_codes": (),
        }
    )
    for definition in (SALES_AMOUNT_TOTAL_V1, SALES_ACTUAL_PAYABLE_TOTAL_V1)
)

GOVERNED_METRIC_DEFINITIONS_V2 = (
    SALES_ORDER_COUNT_V1,
    SALES_AMOUNT_TOTAL_V1,
    SALES_ACTUAL_PAYABLE_TOTAL_V1,
    LOCKED_SALES_ORDER_COUNT_V1,
    LOCKED_SALES_AMOUNT_TOTAL_V1,
    LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    CALCULATED_LINE_SALES_AMOUNT_V1,
    SALES_QUANTITY_TOTAL_V1,
    SALES_NO_SEND_QUANTITY_V1,
    SALES_SENT_QUANTITY_V1,
    SALES_NO_SEND_RATE_V1,
    SALES_AVG_ORDER_AMOUNT_V1,
    SALES_AVG_UNIT_PRICE_WEIGHTED_V1,
    SALES_CUSTOMER_COUNT_V1,
    SALES_COMPLETED_ORDER_COUNT_V1,
    SALES_CANCELLED_ORDER_COUNT_V1,
    SALES_COMPLETION_RATE_V1,
    DELIVERY_QUANTITY_TOTAL_V1,
    CARRIER_FREIGHT_RAW_V1,
    SHIPMENT_COUNT_V1,
    SHIPMENT_FREIGHT_TOTAL_V1,
    SHIPMENT_DELIVERED_COUNT_V1,
    SHIPMENT_DELIVERY_RATE_V1,
    SHIPMENT_AVG_ORDER_TO_OUTBOUND_DAYS_V1,
    SHIPMENT_AVG_PICKUP_TO_DELIVERY_DAYS_V1,
    FULFILLMENT_RATIO_V1,
    ORDER_FULFILLMENT_QUANTITY_V1,
    ORDER_UNFULFILLED_QUANTITY_V1,
    ORDER_FULFILLMENT_RATE_V1,
    ORDER_SHIPMENT_QUANTITY_GAP_V1,
    UNFULFILLED_ORDER_COUNT_V1,
    LATE_OUTBOUND_ORDER_COUNT_V1,
    *LF_CNY_SALES_METRICS_V2,
)

SALES_ORDER_PERIOD_V1 = TimeRoleDefinitionV1(
    time_role_id="sales_order_period",
    definition_version="v1",
    display_name="销售订单归期",
    description="销售额、实际应付金额和订单数按订单日期归期。",
    source_entity="sales_order",
    logical_source_field=_field("sales_order", "order_date"),
    applicable_metric_refs=tuple(
        _metric(item)
        for item in (
            "sales_order_count",
            "sales_amount_total",
            "sales_actual_payable_total",
            "locked_sales_order_count",
            "locked_sales_amount_total",
            "locked_sales_actual_payable_total",
            "calculated_line_sales_amount",
            "sales_quantity_total",
            "sales_no_send_quantity",
            "sales_sent_quantity",
            "sales_no_send_rate",
            "sales_avg_order_amount",
            "sales_avg_unit_price_weighted",
            "sales_customer_count",
            "sales_completed_order_count",
            "sales_cancelled_order_count",
            "sales_completion_rate",
            "fulfillment_ratio",
            "order_fulfillment_quantity",
            "order_unfulfilled_quantity",
            "order_fulfillment_rate",
            "order_shipment_quantity_gap",
            "unfulfilled_order_count",
            "late_outbound_order_count",
            "shipment_avg_order_to_outbound_days",
        )
    ),
    semantic_kind="sales_order_period",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SHIPMENT_LEAVE_OUT_PERIOD_V1 = TimeRoleDefinitionV1(
    time_role_id="shipment_leave_out_period",
    definition_version="v1",
    display_name="配送出库归期",
    description="配送量按 leave_out_at 归期；不使用回单上传时间作为送达时间。",
    source_entity="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "leave_out_at"),
    applicable_metric_refs=tuple(
        _metric(item)
        for item in (
            "delivery_quantity_total",
            "shipment_count",
            "carrier_freight_raw",
            "shipment_freight_total",
        )
    ),
    semantic_kind="shipment_leave_out_period",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

FLOW_CREATED_AT_V1 = TimeRoleDefinitionV1(
    time_role_id="flow_created_at",
    definition_version="v1",
    display_name="流向创建时间",
    description="flow_created_at 的规范逻辑角色，仅表达流向创建，不等同出库或实际送达。",
    source_entity="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "flow_created_at"),
    applicable_metric_refs=tuple(
        _metric(item) for item in ("shipment_delivered_count", "shipment_delivery_rate")
    ),
    semantic_kind="flow_created_at",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

PICKUP_AT_CANDIDATE_V1 = TimeRoleDefinitionV1(
    time_role_id="pickup_at_candidate",
    definition_version="v1",
    display_name="提货时间候选",
    description="pickup_at_candidate 暂作提货时间候选；计划/实际语义确认前不可用于正式时效指标。",
    source_entity="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "pickup_at_candidate"),
    applicable_metric_refs=(_metric("shipment_avg_pickup_to_delivery_days"),),
    semantic_kind="pickup_at_candidate",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("PICKUP_TIME_SEMANTICS_UNCONFIRMED",),
)

P0_TIME_ROLE_DEFINITIONS_V1 = (
    SALES_ORDER_PERIOD_V1,
    SHIPMENT_LEAVE_OUT_PERIOD_V1,
    FLOW_CREATED_AT_V1,
    PICKUP_AT_CANDIDATE_V1,
)

_METRIC_ALIASES = {
    "订单数": ("sales_order_count",),
    "销售订单数": ("sales_order_count",),
    "销售额": ("sales_amount_total",),
    "销售总额": ("sales_amount_total",),
    "订单金额": ("sales_amount_total",),
    "订单总金额": ("sales_amount_total",),
    "实际应付金额": ("sales_actual_payable_total",),
    "应付金额": ("sales_actual_payable_total",),
    "金额": (
        "sales_amount_total",
        "sales_actual_payable_total",
        "calculated_line_sales_amount",
    ),
    "销售数量": ("sales_quantity_total",),
    "销量": ("sales_quantity_total",),
    "未发货数量": ("sales_no_send_quantity",),
    "已发货数量": ("sales_sent_quantity",),
    "未发货率": ("sales_no_send_rate",),
    "平均订单金额": ("sales_avg_order_amount",),
    "加权平均销售单价": ("sales_avg_unit_price_weighted",),
    "客户数量": ("sales_customer_count",),
    "完结订单数": ("sales_completed_order_count",),
    "取消订单数": ("sales_cancelled_order_count",),
    "订单完成率": ("sales_completion_rate",),
    "运单数量": ("shipment_count",),
    "配送数量": ("delivery_quantity_total",),
    "配送量": ("delivery_quantity_total",),
    "shipment_transport_quantity": ("delivery_quantity_total",),
    "发货量": ("sales_sent_quantity", "delivery_quantity_total"),
    "已送达运单数": ("shipment_delivered_count",),
    "送达率": ("shipment_delivery_rate",),
    "下单到出库平均天数": ("shipment_avg_order_to_outbound_days",),
    "提货到送达平均天数": ("shipment_avg_pickup_to_delivery_days",),
    "履约率": ("order_fulfillment_rate",),
    "已配送数量": ("order_fulfillment_quantity",),
    "未履约数量": ("order_unfulfilled_quantity",),
    "未履约量": ("order_unfulfilled_quantity",),
    "销售配送数量差异": ("order_shipment_quantity_gap",),
    "未完全履约订单数": ("unfulfilled_order_count",),
    "超时出库订单数": ("late_outbound_order_count",),
    "物流运费总额": ("shipment_freight_total",),
    "承运方运价原始值": ("carrier_freight_raw",),
}


def governed_metric_by_id(metric_id: str) -> MetricDefinitionV2:
    for definition in GOVERNED_METRIC_DEFINITIONS_V2:
        if definition.metric_id == metric_id:
            return definition
    raise KeyError(metric_id)


def lf_governed_metric_by_id(
    metric_id: str, *, definition_version: str | None = None
) -> MetricDefinitionV2:
    """Current LF currency confirmation; exact V1 requests retain their old semantics."""
    for definition in LF_CNY_SALES_METRICS_V2:
        if definition.metric_id == metric_id and definition_version in {
            None,
            definition.definition_version,
        }:
            return definition
    definition = governed_metric_by_id(metric_id)
    if definition_version not in {None, definition.definition_version}:
        raise KeyError((metric_id, definition_version))
    return definition


def governed_status_policy_by_id(status_policy_id: str) -> StatusPolicyDefinitionV1:
    for definition in P0_STATUS_POLICY_DEFINITIONS_V1:
        if definition.status_policy_id == status_policy_id:
            return definition
    raise KeyError(status_policy_id)


def resolve_metric_alias(alias: str) -> SemanticAliasResolutionV1:
    return resolve_controlled_alias(alias, alias_kind="metric", aliases=_METRIC_ALIASES)


_METRIC_ALIAS_MENTION = re.compile(
    "|".join(map(re.escape, sorted(_METRIC_ALIASES, key=len, reverse=True)))
)


def mentioned_metric_candidates(query: str) -> tuple[tuple[str, ...], ...]:
    """Preserve all meanings per longest alias, independent of the caller's access."""
    return tuple(
        _METRIC_ALIASES[match[0]]
        for match in _METRIC_ALIAS_MENTION.finditer("".join(query.split()))
    )


def mentioned_metric_ids(query: str) -> frozenset[str] | None:
    """Resolve longest catalog mentions; an ambiguous alias cannot authorize an execution choice."""
    matches = mentioned_metric_candidates(query)
    if any(len(candidates) != 1 for candidates in matches):
        return None
    return frozenset(candidates[0] for candidates in matches)


def validate_governed_metric_registry_closure() -> None:
    """Validate cross-registry refs so a well-shaped but dangling metric cannot publish."""

    from app.domain.analytics.dimension_registry import (
        GOVERNED_DIMENSION_DEFINITIONS_V2,
        validate_governed_dimension_registry_closure,
    )

    validate_governed_dimension_registry_closure()
    metrics = {
        (item.metric_id, item.definition_version): item for item in GOVERNED_METRIC_DEFINITIONS_V2
    }
    if len(metrics) != len(GOVERNED_METRIC_DEFINITIONS_V2):
        raise ValueError("governed metric ids and versions must be unique")
    dimensions = {
        (item.dimension_id, item.definition_version): item
        for item in GOVERNED_DIMENSION_DEFINITIONS_V2
    }
    policies = {
        (item.status_policy_id, item.definition_version): item
        for item in P0_STATUS_POLICY_DEFINITIONS_V1
    }
    time_roles = {
        (item.time_role_id, item.definition_version): item for item in P0_TIME_ROLE_DEFINITIONS_V1
    }
    if len(policies) != len(P0_STATUS_POLICY_DEFINITIONS_V1):
        raise ValueError("governed status policy ids and versions must be unique")
    if len(time_roles) != len(P0_TIME_ROLE_DEFINITIONS_V1):
        raise ValueError("governed time role ids and versions must be unique")

    registered_ids = {item.metric_id for item in GOVERNED_METRIC_DEFINITIONS_V2}
    dangling_aliases = {
        candidate
        for candidates in _METRIC_ALIASES.values()
        for candidate in candidates
        if candidate not in registered_ids
    }
    if dangling_aliases:
        raise ValueError(f"metric aliases reference unregistered ids: {sorted(dangling_aliases)}")

    for metric in GOVERNED_METRIC_DEFINITIONS_V2:
        for ref in metric.allowed_dimensions:
            dimension = dimensions.get((ref.dimension_id, ref.definition_version))
            if dimension is None:
                raise ValueError(f"metric {metric.metric_id} references an unknown dimension")
            if metric.availability in {"production_ready", "limited"} and (
                dimension.source_entity != metric.source_entity
                or dimension.fact_grain != metric.fact_grain
            ):
                raise ValueError(f"available metric {metric.metric_id} crosses dimension grain")
        for ref in metric.status_policy_refs:
            policy = policies.get((ref.status_policy_id, ref.definition_version))
            if policy is None:
                raise ValueError(f"metric {metric.metric_id} references an unknown status policy")
            if metric.availability in {"production_ready", "limited"} and (
                policy.source_entity != metric.source_entity
            ):
                raise ValueError(f"available metric {metric.metric_id} crosses status-policy grain")
        time_role = time_roles.get((metric.time_role_id, metric.time_role_version))
        if time_role is None:
            raise ValueError(f"metric {metric.metric_id} references an unknown time role")
        if _metric(metric.metric_id) not in time_role.applicable_metric_refs:
            raise ValueError(f"time role does not declare metric {metric.metric_id}")
        if metric.availability in {"production_ready", "limited"} and (
            time_role.source_entity != metric.source_entity
        ):
            raise ValueError(f"available metric {metric.metric_id} crosses time-role grain")
        if metric.formula is not None:
            formula_inputs = (
                metric.formula.inputs
                if isinstance(metric.formula, MultiplyFormulaV2)
                else (metric.formula.numerator, metric.formula.denominator)
            )
            for formula_input in formula_inputs:
                metric_ref = getattr(formula_input, "metric_ref", None)
                if (
                    metric_ref is not None
                    and (
                        metric_ref.metric_id,
                        metric_ref.definition_version,
                    )
                    not in metrics
                ):
                    raise ValueError(f"metric {metric.metric_id} formula references unknown metric")


def validate_metric_dimensions_v2(
    definition: MetricDefinitionV2,
    dimension_refs: Iterable[DimensionRefV2],
) -> tuple[DimensionRefV2, ...]:
    resolved = tuple(dimension_refs)
    if len(resolved) != len({(item.dimension_id, item.definition_version) for item in resolved}):
        raise ValueError("requested metric dimensions must be unique")
    allowed = {
        (item.dimension_id, item.definition_version) for item in definition.allowed_dimensions
    }
    requested = {(item.dimension_id, item.definition_version) for item in resolved}
    if not requested <= allowed:
        raise ValueError("metric does not allow one or more requested dimensions")
    from app.domain.analytics.dimension_registry import governed_dimension_by_id

    for ref in resolved:
        try:
            dimension = governed_dimension_by_id(ref.dimension_id)
        except KeyError as exc:
            raise ValueError("requested metric dimension is not registered") from exc
        if dimension.definition_version != ref.definition_version:
            raise ValueError("requested metric dimension version is not registered")
        if dimension.availability != "production_ready":
            raise ValueError("requested metric dimension is not production-ready")
        if definition.source_entity != "cross_domain" and (
            dimension.source_entity != definition.source_entity
            or dimension.fact_grain != definition.fact_grain
        ):
            raise ValueError("requested metric dimension crosses the metric fact grain")
    return resolved


class SalesOrderMetricAggregationV2(ContractModel):
    metric_id: NonEmptyStr
    definition_version: NonEmptyStr
    value: Decimal | None
    separately_reported_value: Decimal | None
    unit_code: NonEmptyStr
    included_order_ids: tuple[ContractId, ...]
    separately_reported_order_ids: tuple[ContractId, ...]
    excluded_order_ids: tuple[ContractId, ...]
    excluded_order_count: int
    limitation_codes: tuple[NonEmptyStr, ...]

    @field_validator("value", "separately_reported_value", mode="before")
    @classmethod
    def _value_rejects_float(cls, value: object) -> object:
        if value is None:
            return value
        if isinstance(value, float):
            raise ValueError("metric aggregate must use Decimal, not float")
        return value

    @model_validator(mode="after")
    def _status_audit_is_closed(self) -> "SalesOrderMetricAggregationV2":
        if self.excluded_order_count != len(self.excluded_order_ids):
            raise ValueError("excluded order count must match auditable excluded IDs")
        status_sets = (
            set(self.included_order_ids),
            set(self.separately_reported_order_ids),
            set(self.excluded_order_ids),
        )
        if any(
            left & right
            for index, left in enumerate(status_sets)
            for right in status_sets[index + 1 :]
        ):
            raise ValueError(
                "included, separately reported, and excluded order IDs must be disjoint"
            )
        if len(self.limitation_codes) != len(set(self.limitation_codes)):
            raise ValueError("metric aggregation limitation codes must be unique")
        return self


def aggregate_sales_order_metric_v2(
    metric_id: str,
    orders: Iterable[SalesOrder],
    *,
    dimension_refs: Iterable[DimensionRefV2] = (),
) -> SalesOrderMetricAggregationV2:
    """Evaluate one approved order-head metric with deterministic P0 guards."""

    definition = governed_metric_by_id(metric_id)
    if definition.source_entity != "sales_order" or definition.fact_grain != "sales_order_head":
        raise ValueError("sales-order aggregation requires an order-head metric")
    if definition.availability not in {"production_ready", "limited"}:
        raise ValueError("metric is disabled for governed aggregation")
    validate_metric_dimensions_v2(definition, dimension_refs)

    unique_orders: dict[str, SalesOrder] = {}
    for order in orders:
        existing = unique_orders.get(order.source_order_id)
        if existing is not None and existing != order:
            raise ValueError("conflicting duplicate source_order_id cannot be aggregated")
        unique_orders[order.source_order_id] = order

    policy_ref = definition.status_policy_refs[0]
    policy = governed_status_policy_by_id(policy_ref.status_policy_id)
    if policy.definition_version != policy_ref.definition_version:
        raise ValueError("metric status policy version is not registered")
    included_statuses = set(policy.included_statuses)
    separate_statuses = set(policy.separately_reported_statuses)
    included = tuple(
        order for order in unique_orders.values() if order.order_status in included_statuses
    )
    separately_reported = tuple(
        order for order in unique_orders.values() if order.order_status in separate_statuses
    )
    excluded = tuple(
        order
        for order in unique_orders.values()
        if order.order_status not in included_statuses | separate_statuses
    )

    zero_denominator = False

    def aggregate_selected(selected: tuple[SalesOrder, ...]) -> Decimal | None:
        nonlocal zero_denominator
        if definition.aggregation == "count_distinct" and (
            definition.logical_source_field is not None
            and definition.logical_source_field.logical_field_id == "source_order_id"
        ):
            return Decimal(len(selected))
        if definition.aggregation == "count_distinct" and (
            definition.logical_source_field is not None
            and definition.logical_source_field.logical_field_id == "sales_customer"
        ):
            return Decimal(
                len({order.sales_customer for order in selected if order.sales_customer})
            )
        if definition.logical_source_field is not None and (
            definition.logical_source_field.logical_field_id == "total_amount"
        ):
            return sum((order.total_amount for order in selected), start=Decimal("0"))
        if definition.logical_source_field is not None and (
            definition.logical_source_field.logical_field_id == "actual_payable_amount"
        ):
            return sum((order.actual_payable_amount for order in selected), start=Decimal("0"))
        if definition.metric_id == "sales_avg_order_amount":
            if not selected:
                zero_denominator = True
                return None
            total = sum((order.total_amount for order in selected), start=Decimal("0"))
            return total / Decimal(len(selected))
        raise ValueError("metric is not an approved order-head aggregation")

    value = aggregate_selected(included)
    separately_reported_value = aggregate_selected(separately_reported)
    limitations = definition.limitation_codes
    if excluded:
        limitations = (*limitations, "SALES_ORDER_STATUS_EXCLUDED_WITH_LIMITATION")
    if zero_denominator:
        limitations = (*limitations, "ZERO_DENOMINATOR_NULL")
    return SalesOrderMetricAggregationV2(
        metric_id=definition.metric_id,
        definition_version=definition.definition_version,
        value=value,
        separately_reported_value=separately_reported_value,
        unit_code=definition.unit_code,
        included_order_ids=tuple(order.source_order_id for order in included),
        separately_reported_order_ids=tuple(order.source_order_id for order in separately_reported),
        excluded_order_ids=tuple(order.source_order_id for order in excluded),
        excluded_order_count=len(excluded),
        limitation_codes=limitations,
    )
