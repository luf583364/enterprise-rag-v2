"""Approved Delivery-only transport drafts; never sealed AnswerView artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_serializer

from app.domain.agent_run.answer_view_model import (
    BaseAnswerBlockV1,
    CitationItemV2,
    CitationsBlockV1,
    DataTableColumnV1,
    DataTableRowV1,
    DeliveryCapabilityV1,
    KeyFindingsBlockV1,
    LimitationsBlockV1,
    MetricItemV1,
    RefusalBlockV1,
)
from app.domain.agent_run.answer_view_model_v2 import DataTableRowV2, MetricItemV2
from app.domain.agent_run.evidence_v2 import EvidenceSafeCitationV2
from app.domain.agent_run.execution_result import ArtifactRef, ScalarValue
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

StreamKind = Literal[
    "summary",
    "metric_grid",
    "data_table",
    "chart",
    "key_findings",
    "limitations",
    "citations",
    "refusal",
]


class BlockSlot(ContractModel):
    block_id: ContractId
    kind: StreamKind
    order: int = Field(ge=0, le=31)
    total_items: int = Field(ge=0, le=32_000)


class Begin(ContractModel):
    operation: Literal["begin"] = "begin"
    view_schema_version: Literal["answer-view-model.v1", "answer-view-model.v2"]
    expected_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    delivery_plan_ref: VersionedArtifactRefV1 | ArtifactRef
    view_revision: int | None = Field(default=None, ge=1)
    locale: NonEmptyStr
    timezone: NonEmptyStr
    data_as_of: datetime | None = None
    citations: tuple[EvidenceSafeCitationV2 | CitationItemV2, ...] = Field(max_length=2_048)
    blocks: tuple[BlockSlot, ...] = Field(min_length=1, max_length=32)
    capabilities: tuple[DeliveryCapabilityV1, ...] | None = Field(default=None, max_length=32)

    @model_serializer(mode="wrap")
    def _legacy_fields(self, handler):
        data = handler(self)
        if self.capabilities is None:
            data.pop("capabilities", None)
        return data


class SummaryHeader(BaseAnswerBlockV1):
    kind: Literal["summary"]
    headline: str | None = Field(default=None, max_length=1_000)


class MetricSlot(ContractModel):
    metric_id: ContractId
    label: NonEmptyStr
    unit: str | None = None


class MetricHeader(BaseAnswerBlockV1):
    kind: Literal["metric_grid"]
    items: tuple[MetricSlot, ...] = Field(min_length=1, max_length=64)


class TableHeader(BaseAnswerBlockV1):
    kind: Literal["data_table"]
    data_view_id: ContractId
    columns: tuple[DataTableColumnV1, ...] = Field(min_length=1, max_length=256)
    row_count: int = Field(ge=0)
    preview_row_count: int = Field(ge=0, le=200)
    overflow: Literal["horizontal_scroll"]
    wrap_cells: Literal[True]
    sticky_header: bool
    artifact_id: ContractId | None = None


class SeriesHeader(ContractModel):
    series_id: ContractId
    label: NonEmptyStr
    data_view_id: ContractId
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=2_048)
    value_type: str | None = None


class ChartHeader(BaseAnswerBlockV1):
    kind: Literal["chart"]
    chart_type: Literal["line", "bar", "stacked_bar", "donut"]
    title: NonEmptyStr
    unit: str | None = None
    categories: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=2_000)
    series: tuple[SeriesHeader, ...] = Field(min_length=1, max_length=64)
    accessible_table_block_id: ContractId


class WholeHeader(BaseAnswerBlockV1):
    kind: Literal["key_findings", "limitations", "citations", "refusal"]


Header = Annotated[
    SummaryHeader | MetricHeader | TableHeader | ChartHeader | WholeHeader,
    Field(discriminator="kind"),
]
WholeBlock = Annotated[
    KeyFindingsBlockV1 | LimitationsBlockV1 | CitationsBlockV1 | RefusalBlockV1,
    Field(discriminator="kind"),
]


class BlockStart(ContractModel):
    operation: Literal["block_start"] = "block_start"
    header: Header


class Text(ContractModel):
    operation: Literal["text"] = "text"
    block_id: ContractId
    content: str = Field(min_length=1, max_length=512)


class Metric(ContractModel):
    operation: Literal["metric"] = "metric"
    block_id: ContractId
    item: MetricItemV2 | MetricItemV1


class Row(ContractModel):
    operation: Literal["row"] = "row"
    block_id: ContractId
    row: DataTableRowV2 | DataTableRowV1


class PeriodValue(ContractModel):
    series_id: ContractId
    value: ScalarValue


class ChartPeriod(ContractModel):
    operation: Literal["chart_period"] = "chart_period"
    block_id: ContractId
    index: int = Field(ge=0, le=1_999)
    values: tuple[PeriodValue, ...] = Field(min_length=1, max_length=64)


class Block(ContractModel):
    operation: Literal["block"] = "block"
    block: WholeBlock


class BlockEnd(ContractModel):
    operation: Literal["block_end"] = "block_end"
    block_id: ContractId
    received_items: int = Field(ge=0, le=32_000)
    # The interpretation is withheld until all chart values have arrived.
    accessible_summary: str | None = Field(default=None, max_length=32_000)


DeliveryPayload = Annotated[
    Begin | BlockStart | Text | Metric | Row | ChartPeriod | Block | BlockEnd,
    Field(discriminator="operation"),
]
