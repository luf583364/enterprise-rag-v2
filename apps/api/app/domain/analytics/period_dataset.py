"""Authorized aggregate observations for one complete business period."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID, LF_SALES_SOURCE_ID
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    PeriodDataQueryV1,
    RuntimeSnapshot,
)
from app.domain.query_routing.hashing import canonical_sha256

# Each published rule has its own grants and fixed aggregate columns.
PERIOD_RULES = {
    "period_sales_volume": ("销售量（按牌号）", LF_SALES_SOURCE_ID, "sales_order", "t"),
    "period_sales_amount": ("销售额", LF_SALES_SOURCE_ID, "sales_order", "CNY"),
    "period_sales_orders": ("销售订单数", LF_SALES_SOURCE_ID, "sales_order", "count"),
    "period_sales_payable": ("实际应付金额", LF_SALES_SOURCE_ID, "sales_order", "CNY"),
    "period_logistics_overview": (
        "发货票数与配送量",
        LF_LOGISTICS_SOURCE_ID,
        "logistics_shipment",
        "t",
    ),
}
PERIOD_METRIC_RULES = {
    "period_sales_amount": ("sales_amount_total",),
    "period_sales_orders": ("sales_order_count",),
    "period_sales_payable": ("sales_actual_payable_total",),
    "period_logistics_overview": ("shipment_count", "delivery_quantity_total"),
}


class PeriodOutsideCoverage(ValueError):
    pass


Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
NumberText = Annotated[str, StringConstraints(pattern=r"^-?(0|[1-9][0-9]{0,29})(\.[0-9]{1,8})?$")]
Grade = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


PERIOD_PATH = "/v1/metrics/period/query"


class PeriodSelection(ContractModel):
    query: PeriodDataQueryV1
    source_id: ContractId
    binding: ContractId
    organization_id: ContractId
    actor_id: ContractId
    workspace: Literal["business"]
    authorization_revision: int = Field(ge=0)
    rule_revision: int = Field(ge=0)
    entities: tuple[ContractId, ...] = Field(max_length=128)
    row_policies: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    field_policies: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    timezone: ContractId
    runtime: RuntimeSnapshot
    profile_version: ContractId
    source_binding_version: ContractId


class PeriodProviderRequest(ContractModel):
    schema_version: Literal["period-query.v1"]
    request_id: ContractId
    trace_id: ContractId
    node_id: ContractId
    selection: PeriodSelection
    selection_hash: Hash
    expires_at: AwareDatetime
    known_hash: Hash | None
    known_version: ContractId | None


class PeriodDelegation(ContractModel):
    iss: Literal["dhe"] = "dhe"
    aud: Literal["business-period-provider"] = "business-period-provider"
    body_hash: Hash
    certificate_sha256: Hash
    issued_at: AwareDatetime
    expires_at: AwareDatetime


def publication_scope(selection):
    # All dates of one rule may share a publication only inside this exact scope.
    query = selection["query"]
    return canonical_sha256(
        {
            **selection,
            "query": {
                name: query[name]
                for name in ("schema_version", "rule_id", "rule_version", "definition_hash")
            },
        }
    )


class PeriodObservation(ContractModel):
    grade: Grade | None = None
    value: NumberText
    shipments: int | None = Field(default=None, strict=True, ge=1, le=10**16)


class PeriodBucket(ContractModel):
    start: date
    rows: tuple[PeriodObservation, ...] = Field(max_length=2048)


class PeriodDataset(ContractModel):
    unit: Literal["t", "CNY", "count"]
    buckets: tuple[PeriodBucket, ...] = Field(min_length=1, max_length=24)

    def normalized(self, query: PeriodDataQueryV1):
        if self.unit != PERIOD_RULES[query.rule_id][3]:
            raise ValueError("period_unit_mismatch")
        cursor = query.period_start
        buckets = []
        for bucket in sorted(self.buckets, key=lambda item: item.start):
            if bucket.start != cursor or cursor >= query.period_end_exclusive:
                raise ValueError("period_coverage_mismatch")
            if query.granularity == "month":
                cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            else:
                cursor += timedelta(days=1)
            volume = query.rule_id == "period_sales_volume"
            logistics = query.rule_id == "period_logistics_overview"
            grades = {row.grade for row in bucket.rows}
            if len(grades) != len(bucket.rows) or (not volume and len(bucket.rows) > 1):
                raise ValueError("duplicate_period_observation")
            rows = []
            for row in sorted(bucket.rows, key=lambda item: item.grade or ""):
                value = Decimal(row.value)
                if (
                    (row.grade is not None) != volume
                    or (row.shipments is not None) != logistics
                    or self.unit in {"t", "count"}
                    and value < 0
                    or self.unit == "count"
                    and value != value.to_integral_value()
                ):
                    raise ValueError("period_observation_mismatch")
                amount = format(value, "f")
                if "." in amount:
                    amount = amount.rstrip("0").rstrip(".")
                rows.append(row.model_copy(update={"value": amount if value else "0"}))
            buckets.append(bucket.model_copy(update={"rows": tuple(rows)}))
        if cursor != query.period_end_exclusive:
            raise ValueError("period_coverage_incomplete")
        return self.model_copy(update={"buckets": tuple(buckets)})


class PeriodReceipt(ContractModel):
    schema_version: Literal["period-receipt.v1"]
    request_id: ContractId
    receipt_id: ContractId
    selection_hash: Hash
    data_version: ContractId
    data_as_of: AwareDatetime
    content_hash: Hash
    outcome: Literal["full", "unchanged"]
    data: PeriodDataset | None = None

    def evidence(self, request, selection_hash, request_id, previous):
        if self.request_id != request_id or self.selection_hash != selection_hash:
            raise ValueError("period_receipt_mismatch")
        if self.outcome == "unchanged":
            if (
                self.data is not None
                or previous is None
                or previous.content_hash != self.content_hash
                or previous.data_version != self.data_version
            ):
                raise ValueError("period_conditional_mismatch")
            data = previous.data
        else:
            if self.data is None:
                raise ValueError("period_data_missing")
            data = self.data
        data = data.normalized(request)
        if canonical_sha256(data) != self.content_hash:
            raise ValueError("period_content_mismatch")
        return data


class StoredPeriodSnapshot(ContractModel):
    data_as_of: AwareDatetime
    data: PeriodDataset
    content_hash: Hash
    data_version: ContractId
    created_at: AwareDatetime
    verified_at: AwareDatetime
