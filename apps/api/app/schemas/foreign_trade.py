"""Offline observation artifact, distinct from verified runtime analysis outputs."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TradeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TradeMonth(TradeModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    records: int = Field(ge=1)


class TradeCountry(TradeModel):
    country: str = Field(max_length=80)
    records: int = Field(ge=1)


class TradeEvidence(TradeModel):
    record_id: str = Field(min_length=1, max_length=256)
    source_index: int = Field(ge=0)
    date: date | None
    supplier: str
    product: str
    description: str = Field(max_length=2000)
    hs_code: str
    bill: str


class TradeBuyer(TradeModel):
    key: str = Field(pattern=r"^[a-f0-9]{24}$")
    name: str
    identity_basis: Literal["id", "name"]
    logistics_hint: bool
    records: int = Field(ge=1)
    first_date: date | None
    last_date: date | None
    active_months: int = Field(ge=0)
    months: tuple[TradeMonth, ...]
    supplier_count: int = Field(ge=0)
    evidence: tuple[TradeEvidence, ...] = Field(min_length=1, max_length=3)


class TradeCohort(TradeModel):
    id: Literal[
        "raw_material_candidate",
        "finished_product_candidate",
        "review_required",
        "outside_pp_default",
    ]
    label: str
    records: int = Field(ge=0)
    missing_date: int = Field(ge=0)
    missing_buyer: int = Field(ge=0)
    buyer_count: int = Field(ge=0)
    repeat_buyers: int = Field(ge=0)
    displayed_buyers: int = Field(ge=0, le=100)
    buyers: tuple[TradeBuyer, ...] = Field(max_length=100)
    months: tuple[TradeMonth, ...]
    countries: tuple[TradeCountry, ...] = Field(max_length=8)

    @model_validator(mode="after")
    def reconciles(self):
        if (
            sum(month.records for month in self.months) + self.missing_date != self.records
            or self.displayed_buyers != len(self.buyers)
            or self.displayed_buyers != min(self.buyer_count, 100)
            or self.repeat_buyers > self.buyer_count
            or self.buyer_count > self.records
            or self.missing_buyer > self.records
            or len({buyer.key for buyer in self.buyers}) != len(self.buyers)
        ):
            raise ValueError("trade observation totals do not reconcile")
        return self


class ForeignTradeSnapshot(TradeModel):
    schema_version: Literal["foreign-trade-snapshot.v1"]
    source_id: Literal["foreign_trade_local"]
    source_file: Literal["soho_pp_all_records.json"]
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    rule_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    snapshot_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    generated_at: datetime
    records: int = Field(ge=1)
    period_start: date | None
    period_end: date | None
    cohorts: tuple[TradeCohort, ...] = Field(min_length=4, max_length=4)
    limitations: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def reconciles(self):
        if (
            len({group.id for group in self.cohorts}) != 4
            or sum(group.records for group in self.cohorts) != self.records
        ):
            raise ValueError("trade partitions do not reconcile")
        return self


class ForeignTradeResponse(TradeModel):
    request_id: str
    trace_id: str
    snapshot: ForeignTradeSnapshot
