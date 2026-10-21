"""Approved, server-built product/date parameters; never physical SQL identifiers."""

from datetime import date, timedelta
from typing import Literal

from pydantic import Field, model_validator

from app.domain.db.slots import extract_slots
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ORDER_RANGE_CAPABILITY = "business_order_range_lookup"
ORDER_RANGE_QUERY_ID = "sales_product_order_range_v1"
ORDER_RANGE_PROFILE = "or-ep-operational.v1"
ORDER_RANGE_ROW_LIMIT = 100
FIELD_LABELS = {
    "product_name": "产品名称",
    "product_id": "产品ID",
    "product_code": "产品编码",
    "product_sku": "产品SKU",
    "order_date": "订单日期",
    "sale_count": "数量",
    "sale_price": "销售单价",
    "order_total": "销售订单总额",
    "deal_mode": "成交方式",
    "purchase_price": "采购单价",
    "purchase_total": "采购总额",
    "delivery_date": "交期",
}
FIELD_ALIASES = {label.casefold(): key for key, label in FIELD_LABELS.items()} | {
    "牌号": "product_name",
    "销售数量": "sale_count",
    "销售总额": "order_total",
    "订单总额": "order_total",
    "销售日期": "order_date",
}
HEADER_FIELDS = ("order_id", "order_date", "order_total")
ITEM_FIELDS = (
    "item_id",
    "order_id",
    "product_name",
    "product_id",
    "product_code",
    "product_sku",
    "sale_count",
    "sale_price",
)
CONFIRMED_FIELDS = frozenset(HEADER_FIELDS + ITEM_FIELDS)
ORDER_RANGE_LIMITATIONS = (
    "ORDER_TOTAL_INCLUDES_OTHER_PRODUCTS",
    "SALE_QUANTITY_UNIT_UNCONFIRMED",
    "SALE_CURRENCY_UNCONFIRMED",
    "DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN",
)


class OrderRangeQueryV1(ContractModel):
    schema_version: Literal["order-range-query.v1"] = "order-range-query.v1"
    goal_id: ContractId
    source_id: Literal["sales_db"] = "sales_db"
    profile_family: Literal["or-ep-operational.v1"] = ORDER_RANGE_PROFILE
    data_profile_version: ContractId
    selector_kind: Literal["product_name"] = "product_name"
    selector_value: NonEmptyStr
    period_start: date
    period_end_exclusive: date
    requested_fields: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    resolved_slot_refs: tuple[ContractId, ...]
    query_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {
            "schema_version": "order-range-query.v1",
            "source_id": "sales_db",
            "profile_family": ORDER_RANGE_PROFILE,
            "selector_kind": "product_name",
            **values,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        from app.domain.agent_run.resolver import _slot_ref

        if self.period_start >= self.period_end_exclusive:
            raise ValueError("ORDER_RANGE_PARAMETER_BINDING_INVALID")
        period = f"{self.period_start.isoformat()}:{(self.period_end_exclusive - timedelta(days=1)).isoformat()}"
        ref = _slot_ref("time_scope", period)
        if (
            ref not in self.resolved_slot_refs
            or len(set(self.requested_fields)) != len(self.requested_fields)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("ORDER_RANGE_PARAMETER_BINDING_INVALID")
        return self

    def sql_parameters(self) -> dict[str, str]:
        return {
            "product_name": self.selector_value,
            "period_start": self.period_start.isoformat(),
            "period_end_exclusive": self.period_end_exclusive.isoformat(),
        }


def build_order_range_query(*, goal, resolved, goal_ids, data_profile_version):
    from app.domain.context.requested_fields import requested_output_fields

    candidates = [
        item
        for item in resolved.goal_resolutions
        if goal_ids.get(item.candidate_id) == goal.goal_id
    ]
    slots = extract_slots(goal.standalone_query)
    if len(candidates) != 1 or not slots.is_record_range or not slots.brand_number:
        raise ValueError("ORDER_RANGE_SELECTOR_MISSING")
    candidate = candidates[0]
    if candidate.time_scope is None or candidate.missing_requirements or candidate.conflicts:
        raise ValueError("ORDER_RANGE_TIME_UNRESOLVED")
    fields = tuple(
        dict.fromkeys(
            FIELD_ALIASES.get(value, value)
            for value in requested_output_fields(goal.standalone_query)
        )
    )
    return OrderRangeQueryV1.build(
        goal_id=goal.goal_id,
        data_profile_version=data_profile_version,
        selector_value=slots.brand_number,
        period_start=candidate.time_scope.start,
        period_end_exclusive=candidate.time_scope.end + timedelta(days=1),
        requested_fields=fields
        or ("product_name", "order_date", "sale_count", "sale_price", "order_total"),
        resolved_slot_refs=goal.resolved_slot_refs,
        query_hash=canonical_sha256(goal.standalone_query),
    )
