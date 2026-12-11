"""Public semantic data requests and verified display results."""

from datetime import date, datetime
from typing import Literal
from pydantic import Field

from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.query_routing.query_envelope import (
    ContractModel,
    LogisticsDataQueryV1,
    SalesDataQueryV1,
)

SalesDataQueryRequestV1 = SalesDataQueryV1
LogisticsDataQueryRequestV1 = LogisticsDataQueryV1


class SalesPublicationStatusV1(ContractModel):
    enabled: bool
    data_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    refreshed_at: datetime | None = None


class SalesDataQueryResponseV1(ContractModel):
    schema_version: Literal["sales-data-result.v1"] = "sales-data-result.v1"
    request_id: str
    trace_id: str
    rule_id: str
    rule_version: Literal["1"] = "1"
    definition_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    period_start: date
    period_end_exclusive: date
    granularity: Literal["month"] = "month"
    source_id: str
    answer_view: AnswerViewModelV2


class PeriodDisplayRow(ContractModel):
    label: str
    cells: tuple[str, ...]
    bar_percent: int | None = Field(default=None, ge=0, le=100)


class PeriodDataResultV1(ContractModel):
    schema_version: Literal["period-data-result.v1"] = "period-data-result.v1"
    request_id: str
    trace_id: str
    rule_id: str
    definition_hash: str
    source_id: str
    period_start: date
    period_end_exclusive: date
    granularity: Literal["day", "week", "month"]
    content_hash: str
    data_version: str
    receipt_id: str
    data_as_of: datetime
    verified_at: datetime
    expires_at: datetime
    snapshot_state: Literal["created", "reused", "updated"]
    title: str
    summary: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[PeriodDisplayRow, ...]


class LogisticsDataQueryResponseV1(SalesDataQueryResponseV1):
    schema_version: Literal["logistics-data-result.v1"] = "logistics-data-result.v1"
    rule_id: Literal["shipment_count", "delivery_quantity_total"]
