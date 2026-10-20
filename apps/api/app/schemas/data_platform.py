"""Public semantic data requests and verified display results."""

from datetime import date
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


class LogisticsDataQueryResponseV1(SalesDataQueryResponseV1):
    schema_version: Literal["logistics-data-result.v1"] = "logistics-data-result.v1"
    rule_id: Literal["shipment_count", "delivery_quantity_total"]
