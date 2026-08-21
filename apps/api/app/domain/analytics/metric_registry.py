"""Metric registrations for the isolated Smoke Dataset.

Production candidates intentionally remain pending until the owner confirms
the Oracle field mapping and business definitions.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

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

LOGISTICS_TASK_VALIDITY_V1 = StatusPolicyDefinitionV1(
    status_policy_id="logistics_task_validity",
    definition_version="v1",
    display_name="有效物流任务状态",
    description="仅状态 5、6、7、8；状态 9 作废和 -1 锁定不计入。",
    source_entity="logistics_shipment",
    included_statuses=(5, 6, 7, 8),
    separately_reported_statuses=(),
    excluded_statuses=(-1, 9),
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
    excluded_statuses=(-1, 5, 9),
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
    excluded_statuses=(-1, 5, 6, 9),
    required_non_null_fields=(),
    owner_decision_ref=P0_OWNER_DECISION_REF,
)

P0_STATUS_POLICY_DEFINITIONS_V1 = (
    SALES_ORDER_METRIC_VALIDITY_V1,
    LOCKED_SALES_ORDER_ONLY_V1,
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
    limitation_codes=("SALE_QUANTITY_UNIT_UNCONFIRMED",),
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
    allowed_dimensions=(_dimension("logistics_customer"),),
    status_policy_refs=(
        StatusPolicyRefV1(
            status_policy_id="actual_outbound_delivery_validity",
            definition_version="v1",
        ),
    ),
    null_policy="reject",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("NOT_IN_P0_ENABLED_METRIC_SET",),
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

GOVERNED_METRIC_DEFINITIONS_V2 = (
    SALES_ORDER_COUNT_V1,
    SALES_AMOUNT_TOTAL_V1,
    SALES_ACTUAL_PAYABLE_TOTAL_V1,
    LOCKED_SALES_ORDER_COUNT_V1,
    LOCKED_SALES_AMOUNT_TOTAL_V1,
    LOCKED_SALES_ACTUAL_PAYABLE_TOTAL_V1,
    CALCULATED_LINE_SALES_AMOUNT_V1,
    SALES_QUANTITY_TOTAL_V1,
    DELIVERY_QUANTITY_TOTAL_V1,
    CARRIER_FREIGHT_RAW_V1,
    FULFILLMENT_RATIO_V1,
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
    applicable_metric_refs=(_metric("delivery_quantity_total"),),
    semantic_kind="shipment_leave_out_period",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("NOT_IN_P0_ENABLED_METRIC_SET",),
)

P0_TIME_ROLE_DEFINITIONS_V1 = (
    SALES_ORDER_PERIOD_V1,
    SHIPMENT_LEAVE_OUT_PERIOD_V1,
)

_METRIC_ALIASES = {
    "订单数": ("sales_order_count",),
    "销售订单数": ("sales_order_count",),
    "销售额": ("sales_amount_total",),
    "订单总金额": ("sales_amount_total",),
    "实际应付金额": ("sales_actual_payable_total",),
    "应付金额": ("sales_actual_payable_total",),
    "金额": (
        "sales_amount_total",
        "sales_actual_payable_total",
        "calculated_line_sales_amount",
    ),
    "销售数量": ("sales_quantity_total",),
    "配送数量": ("delivery_quantity_total",),
    "履约率": ("fulfillment_ratio",),
    "承运方运价原始值": ("carrier_freight_raw",),
}


def governed_metric_by_id(metric_id: str) -> MetricDefinitionV2:
    for definition in GOVERNED_METRIC_DEFINITIONS_V2:
        if definition.metric_id == metric_id:
            return definition
    raise KeyError(metric_id)


def governed_status_policy_by_id(status_policy_id: str) -> StatusPolicyDefinitionV1:
    for definition in P0_STATUS_POLICY_DEFINITIONS_V1:
        if definition.status_policy_id == status_policy_id:
            return definition
    raise KeyError(status_policy_id)


def resolve_metric_alias(alias: str) -> SemanticAliasResolutionV1:
    return resolve_controlled_alias(alias, alias_kind="metric", aliases=_METRIC_ALIASES)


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
    return resolved


class SalesOrderMetricAggregationV2(ContractModel):
    metric_id: NonEmptyStr
    definition_version: NonEmptyStr
    value: Decimal
    separately_reported_value: Decimal
    unit_code: NonEmptyStr
    included_order_ids: tuple[ContractId, ...]
    separately_reported_order_ids: tuple[ContractId, ...]
    excluded_order_ids: tuple[ContractId, ...]
    excluded_order_count: int
    limitation_codes: tuple[NonEmptyStr, ...]

    @field_validator("value", "separately_reported_value", mode="before")
    @classmethod
    def _value_rejects_float(cls, value: object) -> object:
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

    def aggregate_selected(selected: tuple[SalesOrder, ...]) -> Decimal:
        if definition.aggregation == "count_distinct" and (
            definition.logical_source_field is not None
            and definition.logical_source_field.logical_field_id == "source_order_id"
        ):
            return Decimal(len(selected))
        if definition.logical_source_field is not None and (
            definition.logical_source_field.logical_field_id == "total_amount"
        ):
            return sum((order.total_amount for order in selected), start=Decimal("0"))
        if definition.logical_source_field is not None and (
            definition.logical_source_field.logical_field_id == "actual_payable_amount"
        ):
            return sum((order.actual_payable_amount for order in selected), start=Decimal("0"))
        raise ValueError("metric is not an approved order-head aggregation")

    limitations = definition.limitation_codes
    if excluded:
        limitations = (*limitations, "SALES_ORDER_STATUS_EXCLUDED_WITH_LIMITATION")
    return SalesOrderMetricAggregationV2(
        metric_id=definition.metric_id,
        definition_version=definition.definition_version,
        value=aggregate_selected(included),
        separately_reported_value=aggregate_selected(separately_reported),
        unit_code=definition.unit_code,
        included_order_ids=tuple(order.source_order_id for order in included),
        separately_reported_order_ids=tuple(order.source_order_id for order in separately_reported),
        excluded_order_ids=tuple(order.source_order_id for order in excluded),
        excluded_order_count=len(excluded),
        limitation_codes=limitations,
    )
