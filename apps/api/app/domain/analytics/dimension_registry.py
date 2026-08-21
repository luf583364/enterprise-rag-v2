"""Dimension registrations for the isolated Smoke Dataset."""

from __future__ import annotations

from app.domain.analytics.sales_model import (
    DimensionDefinition,
    DimensionDefinitionV2,
    LogicalFieldRefV1,
)
from app.domain.analytics.semantic_alias_registry import (
    SemanticAliasResolutionV1,
    resolve_controlled_alias,
)

UNKNOWN_CUSTOMER = "未知客户"
UNKNOWN_PRODUCT = "未知产品"
UNKNOWN_REGION = "未知区域"
UNKNOWN_BUCKET_LABELS = {
    "customer": UNKNOWN_CUSTOMER,
    "product": UNKNOWN_PRODUCT,
    "region": UNKNOWN_REGION,
}

SMOKE_DIMENSIONS: tuple[DimensionDefinition, ...] = (
    DimensionDefinition(
        dimension_id="customer",
        display_name="Customer",
        source_field="customer_name",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="product",
        display_name="Product",
        source_field="product_name",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="region",
        display_name="Region",
        source_field="region",
        grain="exact",
        status="ready",
    ),
    DimensionDefinition(
        dimension_id="time",
        display_name="Sale date",
        source_field="sale_date",
        grain="exact",
        status="ready",
    ),
)

PRODUCTION_MAPPING_CANDIDATES: tuple[DimensionDefinition, ...] = (
    DimensionDefinition(
        dimension_id="oracle_customer",
        display_name="Oracle customer (mapping pending)",
        source_field="customer_name",
        grain="normalized",
        status="pending_owner_confirmation",
    ),
    DimensionDefinition(
        dimension_id="oracle_product",
        display_name="Oracle product (mapping pending)",
        source_field="product_name",
        grain="exact",
        status="pending_owner_confirmation",
    ),
    DimensionDefinition(
        dimension_id="oracle_region",
        display_name="Oracle region (mapping pending)",
        source_field="region",
        grain="exact",
        status="pending_owner_confirmation",
    ),
)

DIMENSION_REGISTRY = SMOKE_DIMENSIONS + PRODUCTION_MAPPING_CANDIDATES


def dimension_by_id(dimension_id: str) -> DimensionDefinition:
    for definition in DIMENSION_REGISTRY:
        if definition.dimension_id == dimension_id:
            return definition
    raise KeyError(dimension_id)


def is_available_for_production(definition: DimensionDefinition) -> bool:
    return definition.status == "ready" and definition not in SMOKE_DIMENSIONS


P0_OWNER_DECISION_REF = "DA-P0-2026-08-21"


def _field(source_entity: str, logical_field_id: str) -> LogicalFieldRefV1:
    return LogicalFieldRefV1(
        source_entity=source_entity,
        logical_field_id=logical_field_id,
        definition_version="v1",
    )


def _sales_period_dimension(dimension_id: str, display_name: str) -> DimensionDefinitionV2:
    return DimensionDefinitionV2(
        dimension_id=dimension_id,
        definition_version="v1",
        display_name=display_name,
        description=f"按销售订单归期逻辑值派生的{display_name}，仅适用于销售订单头指标。",
        source_entity="sales_order",
        fact_grain="sales_order_head",
        logical_source_field=_field("sales_order", "order_date"),
        normalization="exact",
        semantic_role="period",
        time_role_id="sales_order_period",
        time_role_version="v1",
        cross_domain_resolution="not_applicable",
        availability="production_ready",
        owner_decision_ref=P0_OWNER_DECISION_REF,
        limitation_codes=(),
    )


SALES_YEAR_V1 = _sales_period_dimension("sales_year", "销售年")
SALES_QUARTER_V1 = _sales_period_dimension("sales_quarter", "销售季度")
SALES_MONTH_V1 = _sales_period_dimension("sales_month", "销售月")

SHIPMENT_LEAVE_OUT_MONTH_V1 = DimensionDefinitionV2(
    dimension_id="shipment_leave_out_month",
    definition_version="v1",
    display_name="配送出库月",
    description="按运单出库归期逻辑值派生的月份，仅适用于运单粒度的配送指标。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "leave_out_at"),
    normalization="exact",
    semantic_role="period",
    time_role_id="shipment_leave_out_period",
    time_role_version="v1",
    cross_domain_resolution="not_applicable",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

SALES_CUSTOMER_V1 = DimensionDefinitionV2(
    dimension_id="sales_customer",
    definition_version="v1",
    display_name="销售客户",
    description="销售订单头 sales_customer 逻辑值所表达的统一销售客户。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    logical_source_field=_field("sales_order", "sales_customer"),
    normalization="exact",
    semantic_role="sales_customer",
    cross_domain_resolution="exact_order_shipment_bridge_then_sales_customer",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

LOGISTICS_CUSTOMER_V1 = DimensionDefinitionV2(
    dimension_id="logistics_customer",
    definition_version="v1",
    display_name="物流客户",
    description="运单侧 logistics_customer 逻辑值；不自动等同销售客户。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "logistics_customer"),
    normalization="exact",
    semantic_role="logistics_customer",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("LOGISTICS_CUSTOMER_SOURCE_BINDING_UNPUBLISHED",),
)

PRODUCT_V1 = DimensionDefinitionV2(
    dimension_id="product",
    definition_version="v1",
    display_name="产品",
    description="销售订单商品明细产品；不得用于订单头金额的无分摊下钻。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    logical_source_field=_field("sales_order_item", "product_name"),
    normalization="exact",
    semantic_role="product",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("PRODUCT_SOURCE_BINDING_UNPUBLISHED",),
)

GOVERNED_DIMENSION_DEFINITIONS_V2 = (
    SALES_YEAR_V1,
    SALES_QUARTER_V1,
    SALES_MONTH_V1,
    SHIPMENT_LEAVE_OUT_MONTH_V1,
    SALES_CUSTOMER_V1,
    LOGISTICS_CUSTOMER_V1,
    PRODUCT_V1,
)

# The registry publishes the approved semantic vocabulary.  The first query
# slice remains narrower and the Query Catalog/compiler may select only month.
P0_FIRST_SLICE_DIMENSION_IDS = ("sales_month",)
DA7A_FIRST_SLICE_DIMENSION_IDS = ("shipment_leave_out_month",)

_DIMENSION_ALIASES = {
    "年": ("sales_year",),
    "年度": ("sales_year",),
    "季度": ("sales_quarter",),
    "月": ("sales_month", "shipment_leave_out_month"),
    "月份": ("sales_month", "shipment_leave_out_month"),
    "配送出库月": ("shipment_leave_out_month",),
    "出库月": ("shipment_leave_out_month",),
    "销售客户": ("sales_customer",),
    "物流客户": ("logistics_customer",),
    "客户": ("sales_customer", "logistics_customer"),
    "产品": ("product",),
    "时间": (
        "sales_year",
        "sales_quarter",
        "sales_month",
        "shipment_leave_out_month",
    ),
}


def governed_dimension_by_id(dimension_id: str) -> DimensionDefinitionV2:
    for definition in GOVERNED_DIMENSION_DEFINITIONS_V2:
        if definition.dimension_id == dimension_id:
            return definition
    raise KeyError(dimension_id)


def resolve_dimension_alias(alias: str) -> SemanticAliasResolutionV1:
    return resolve_controlled_alias(alias, alias_kind="dimension", aliases=_DIMENSION_ALIASES)
