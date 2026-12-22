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


def _shipment_period_dimension(dimension_id: str, display_name: str) -> DimensionDefinitionV2:
    return DimensionDefinitionV2(
        dimension_id=dimension_id,
        definition_version="v1",
        display_name=display_name,
        description=f"按运单出库归期逻辑值派生的{display_name}，仅适用于运单粒度的配送指标。",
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


SHIPMENT_LEAVE_OUT_YEAR_V1 = _shipment_period_dimension("shipment_leave_out_year", "配送出库年")
SHIPMENT_LEAVE_OUT_QUARTER_V1 = _shipment_period_dimension(
    "shipment_leave_out_quarter", "配送出库季度"
)
SHIPMENT_LEAVE_OUT_MONTH_V1 = _shipment_period_dimension("shipment_leave_out_month", "配送出库月")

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

CUSTOMER_SALES_REGION_V1 = DimensionDefinitionV2(
    dimension_id="customer_sales_region",
    definition_version="v1",
    display_name="客户所属销售区域",
    description="按销售订单对应客户的有效销售区域归属统计，历史归属需要对应期间的来源绑定。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    logical_source_field=_field("sales_order", "customer_sales_region"),
    normalization="exact",
    semantic_role="customer_sales_region",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref="2026-12-09-report-agent-work-modes",
    limitation_codes=("CUSTOMER_SALES_REGION_BINDING_UNPUBLISHED",),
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

SELLER_V1 = DimensionDefinitionV2(
    dimension_id="seller",
    definition_version="v1",
    display_name="销售方（映射未发布）",
    description="销售订单头 seller 逻辑维度；物理映射发布前不可执行。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    logical_source_field=_field("sales_order", "seller"),
    normalization="exact",
    semantic_role="seller",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SELLER_SOURCE_BINDING_UNPUBLISHED",),
)

ORDER_TYPE_V1 = DimensionDefinitionV2(
    dimension_id="order_type",
    definition_version="v1",
    display_name="订单类型（映射未发布）",
    description="销售订单头 order_type 逻辑维度；物理映射与值语义发布前不可执行。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    logical_source_field=_field("sales_order", "order_type"),
    normalization="exact",
    semantic_role="order_type",
    cross_domain_resolution="not_applicable",
    availability="pending_owner_confirmation",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("ORDER_TYPE_SOURCE_BINDING_AND_SEMANTICS_UNCONFIRMED",),
)

ORDER_STATUS_V1 = DimensionDefinitionV2(
    dimension_id="order_status",
    definition_version="v1",
    display_name="销售订单状态码",
    description="销售订单头原始状态码；已确认 4、5 与单列 7，未知代码仅按数值展示。",
    source_entity="sales_order",
    fact_grain="sales_order_head",
    logical_source_field=_field("sales_order", "order_status"),
    normalization="exact",
    semantic_role="status",
    cross_domain_resolution="not_applicable",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

PRODUCER_V1 = DimensionDefinitionV2(
    dimension_id="producer",
    definition_version="v1",
    display_name="生产商（映射未发布）",
    description="销售商品明细 producer 逻辑维度；明细源绑定发布前不可执行。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    logical_source_field=_field("sales_order_item", "producer"),
    normalization="exact",
    semantic_role="producer",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("PRODUCER_SOURCE_BINDING_UNPUBLISHED",),
)

SALES_CATEGORY_V1 = DimensionDefinitionV2(
    dimension_id="sales_category",
    definition_version="v1",
    display_name="销售产品类别（映射未发布）",
    description="销售商品明细 category；不与物流类别自动合并。",
    source_entity="sales_order_item",
    fact_grain="sales_order_item",
    logical_source_field=_field("sales_order_item", "category"),
    normalization="exact",
    semantic_role="category",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SALES_CATEGORY_SOURCE_BINDING_UNPUBLISHED",),
)

SHIPMENT_CATEGORY_V1 = DimensionDefinitionV2(
    dimension_id="shipment_category",
    definition_version="v1",
    display_name="物流产品类别（映射未发布）",
    description="物流运单 category；不与销售类别自动合并。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "category"),
    normalization="exact",
    semantic_role="category",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SHIPMENT_CATEGORY_SOURCE_BINDING_UNPUBLISHED",),
)

SHIPMENT_PRODUCT_V1 = DimensionDefinitionV2(
    dimension_id="shipment_product",
    definition_version="v1",
    display_name="物流产品（映射未发布）",
    description="物流运单 product_name；不与销售商品明细自动等同。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "product_name"),
    normalization="exact",
    semantic_role="product",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("SHIPMENT_PRODUCT_SOURCE_BINDING_UNPUBLISHED",),
)

CARRIER_V1 = DimensionDefinitionV2(
    dimension_id="carrier",
    definition_version="v1",
    display_name="承运商（映射未发布）",
    description="物流运单 carrier 逻辑维度；物理映射发布前不可执行。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "carrier"),
    normalization="exact",
    semantic_role="carrier",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("CARRIER_SOURCE_BINDING_UNPUBLISHED",),
)

ORIGIN_CITY_V1 = DimensionDefinitionV2(
    dimension_id="origin_city",
    definition_version="v1",
    display_name="始发城市（映射未发布）",
    description="物流运单 origin_city 的安全城市级投影；详细地址不进入该维度。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "origin_city"),
    normalization="exact",
    semantic_role="city",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("ORIGIN_CITY_SOURCE_BINDING_UNPUBLISHED",),
)

DESTINATION_CITY_V1 = DimensionDefinitionV2(
    dimension_id="destination_city",
    definition_version="v1",
    display_name="目的城市（映射未发布）",
    description="物流运单 destination_city 的安全城市级投影；详细地址不进入该维度。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "destination_city"),
    normalization="exact",
    semantic_role="city",
    cross_domain_resolution="not_applicable",
    availability="disabled",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=("DESTINATION_CITY_SOURCE_BINDING_UNPUBLISHED",),
)

SHIPMENT_STATUS_V1 = DimensionDefinitionV2(
    dimension_id="shipment_status",
    definition_version="v1",
    display_name="物流任务状态码",
    description="物流运单原始状态码；状态 5、6、7、8 有效，9 作废，-1 锁定。",
    source_entity="logistics_shipment",
    fact_grain="logistics_shipment",
    logical_source_field=_field("logistics_shipment", "state"),
    normalization="exact",
    semantic_role="status",
    cross_domain_resolution="not_applicable",
    availability="production_ready",
    owner_decision_ref=P0_OWNER_DECISION_REF,
    limitation_codes=(),
)

GOVERNED_DIMENSION_DEFINITIONS_V2 = (
    SALES_YEAR_V1,
    SALES_QUARTER_V1,
    SALES_MONTH_V1,
    SHIPMENT_LEAVE_OUT_YEAR_V1,
    SHIPMENT_LEAVE_OUT_QUARTER_V1,
    SHIPMENT_LEAVE_OUT_MONTH_V1,
    SALES_CUSTOMER_V1,
    CUSTOMER_SALES_REGION_V1,
    LOGISTICS_CUSTOMER_V1,
    PRODUCT_V1,
    SELLER_V1,
    ORDER_TYPE_V1,
    ORDER_STATUS_V1,
    PRODUCER_V1,
    SALES_CATEGORY_V1,
    SHIPMENT_CATEGORY_V1,
    SHIPMENT_PRODUCT_V1,
    CARRIER_V1,
    ORIGIN_CITY_V1,
    DESTINATION_CITY_V1,
    SHIPMENT_STATUS_V1,
)

# The registry publishes the approved semantic vocabulary.  The first query
# slice remains narrower and the Query Catalog/compiler may select only month.
P0_FIRST_SLICE_DIMENSION_IDS = ("sales_month",)
DA7A_FIRST_SLICE_DIMENSION_IDS = ("shipment_leave_out_month",)

_DIMENSION_ALIASES = {
    "年": ("sales_year", "shipment_leave_out_year"),
    "年度": ("sales_year", "shipment_leave_out_year"),
    "季度": ("sales_quarter", "shipment_leave_out_quarter"),
    "月": ("sales_month", "shipment_leave_out_month"),
    "月份": ("sales_month", "shipment_leave_out_month"),
    "配送出库月": ("shipment_leave_out_month",),
    "出库月": ("shipment_leave_out_month",),
    "配送出库年": ("shipment_leave_out_year",),
    "配送出库季度": ("shipment_leave_out_quarter",),
    "销售客户": ("sales_customer",),
    "客户所属销售区域": ("customer_sales_region",),
    "客户销售区域": ("customer_sales_region",),
    "物流客户": ("logistics_customer",),
    "客户": ("sales_customer", "logistics_customer"),
    "销售方": ("seller",),
    "生产商": ("producer",),
    "类别": ("sales_category", "shipment_category"),
    "产品类别": ("sales_category", "shipment_category"),
    "产品": ("product", "shipment_product"),
    "产品名称": ("product", "shipment_product"),
    "订单类型": ("order_type",),
    "订单状态": ("order_status",),
    "承运商": ("carrier",),
    "始发城市": ("origin_city",),
    "目的城市": ("destination_city",),
    "物流状态": ("shipment_status",),
    "时间": (
        "sales_year",
        "sales_quarter",
        "sales_month",
        "shipment_leave_out_year",
        "shipment_leave_out_quarter",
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


def validate_governed_dimension_registry_closure() -> None:
    """Reject duplicate or dangling dimension vocabulary at process/test time."""

    by_key = {
        (item.dimension_id, item.definition_version): item
        for item in GOVERNED_DIMENSION_DEFINITIONS_V2
    }
    if len(by_key) != len(GOVERNED_DIMENSION_DEFINITIONS_V2):
        raise ValueError("governed dimension ids and versions must be unique")
    registered_ids = {item.dimension_id for item in GOVERNED_DIMENSION_DEFINITIONS_V2}
    dangling = {
        candidate
        for candidates in _DIMENSION_ALIASES.values()
        for candidate in candidates
        if candidate not in registered_ids
    }
    if dangling:
        raise ValueError(f"dimension aliases reference unregistered ids: {sorted(dangling)}")
