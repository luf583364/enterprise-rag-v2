"""Typed Delivery -> Frontend view-model contracts."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from math import isfinite
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.delivery_v1 import ContentBindingV1
from app.domain.agent_run.execution_result import ArtifactRef, ScalarValue
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANSWER_VIEW_MODEL_V1 = "answer-view-model.v1"
CITATION_ITEM_V2 = "citation-item.v2"

BlockVisibility: TypeAlias = Literal["primary", "secondary", "details"]
StatementKind: TypeAlias = Literal[
    "fact",
    "calculation",
    "comparison",
    "inference",
    "recommendation",
]


class CitationItemV2(ContractModel):
    schema_version: Literal[CITATION_ITEM_V2] = CITATION_ITEM_V2
    citation_id: ContractId
    evidence_id: ContractId
    source_type: Literal[
        "table_fact",
        "chunk",
        "db_row",
        "analytics_snapshot",
        "temporary_attachment",
        "public_web",
    ]
    file_id: ContractId | None = None
    file_name: NonEmptyStr | None = None
    page: int | None = Field(default=None, ge=1)
    table_id: ContractId | None = None
    source_span: NonEmptyStr | None = None
    preview_text: str | None = Field(default=None, max_length=1_000)
    score: float | None = None

    @field_validator("score")
    @classmethod
    def _score_is_finite(cls, value: float | None) -> float | None:
        if value is not None and not isfinite(value):
            raise ValueError("Citation score must be finite")
        return value

    @model_validator(mode="after")
    def _source_has_required_locator(self) -> "CitationItemV2":
        if self.source_type == "temporary_attachment" and self.file_id is None:
            raise ValueError("temporary attachment Citation requires file_id locator")
        if self.source_type == "public_web" and (
            self.file_name is None or self.source_span is None
        ):
            raise ValueError("public web Citation requires title and URL locators")
        return self


class FindingItemV1(ContractModel):
    finding_id: ContractId
    text: str = Field(min_length=1, max_length=16_000)
    statement_kind: StatementKind
    claim_id: ContractId
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _finding_binding_is_unique(self) -> "FindingItemV1":
        _assert_unique(self.citation_ids, "finding Citation IDs")
        _assert_unique(self.evidence_ids, "finding Evidence IDs")
        if not self.citation_ids:
            raise ValueError("finding requires at least one Citation")
        return self


class MetricItemV1(ContractModel):
    metric_id: ContractId
    label: NonEmptyStr
    value: ScalarValue
    formatted_value: NonEmptyStr
    unit: NonEmptyStr | None = None
    trend: Literal["up", "down", "flat", "unknown"] = "unknown"
    comparison_text: str | None = Field(default=None, max_length=2_000)
    claim_id: ContractId | None = None
    calculation_id: ContractId | None = None
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _metric_is_supported(self) -> "MetricItemV1":
        if self.value is None:
            raise ValueError("metric item requires a value")
        if isinstance(self.value, float) and not isfinite(self.value):
            raise ValueError("metric value must be finite")
        _assert_unique(self.evidence_ids, "metric Evidence IDs")
        if self.claim_id is None and self.calculation_id is None:
            raise ValueError("metric item requires Claim or calculation lineage")
        return self


class DataTableColumnV1(ContractModel):
    column_id: ContractId
    label: NonEmptyStr
    value_type: Literal[
        "string",
        "integer",
        "decimal",
        "percentage",
        "currency",
        "date",
        "datetime",
        "boolean",
        "status",
    ]
    unit: NonEmptyStr | None = None
    width_hint: Literal["compact", "normal", "wide"] = "normal"


class DataTableCellV1(ContractModel):
    column_id: ContractId
    value: ScalarValue = None
    formatted_value: str | None = None
    status: Literal["supported", "missing", "conflicted", "masked"]
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)

    @model_validator(mode="after")
    def _cell_shape_matches_status(self) -> "DataTableCellV1":
        _assert_unique(self.citation_ids, "table cell Citation IDs")
        if isinstance(self.value, float) and not isfinite(self.value):
            raise ValueError("table cell float must be finite")
        if self.status == "supported" and (self.value is None or self.formatted_value is None):
            raise ValueError("supported table cell requires value and formatted_value")
        if self.status in {"missing", "conflicted"} and self.value is not None:
            raise ValueError("missing or conflicted table cell cannot carry a value")
        return self


class DataTableRowV1(ContractModel):
    row_id: ContractId
    cells: tuple[DataTableCellV1, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _cell_columns_are_unique(self) -> "DataTableRowV1":
        _assert_unique((item.column_id for item in self.cells), "table row column IDs")
        return self


class ChartSeriesV1(ContractModel):
    series_id: ContractId
    label: NonEmptyStr
    values: tuple[ScalarValue, ...]
    data_view_id: ContractId
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=2_048)

    @model_validator(mode="after")
    def _series_is_finite_and_unique(self) -> "ChartSeriesV1":
        if any(isinstance(value, float) and not isfinite(value) for value in self.values):
            raise ValueError("chart series values must be finite")
        _assert_unique(self.evidence_ids, "chart series Evidence IDs")
        return self


class LimitationItemV1(ContractModel):
    limitation_id: ContractId
    code: NonEmptyStr
    message: NonEmptyStr
    severity: Literal["info", "warning", "blocking"]


class DeliveryActionV1(ContractModel):
    action_id: ContractId
    action_type: Literal[
        "open_artifact",
        "export_pdf",
        "export_xlsx",
        "export_csv",
        "view_evidence",
    ]
    label: NonEmptyStr
    enabled: bool
    disabled_reason: NonEmptyStr | None = None
    target_artifact_id: ContractId | None = None

    @model_validator(mode="after")
    def _disabled_reason_matches_enabled(self) -> "DeliveryActionV1":
        if self.enabled == (self.disabled_reason is not None):
            raise ValueError("disabled Delivery action requires exactly one disabled_reason")
        if self.action_type.startswith("export_") and self.target_artifact_id is None:
            raise ValueError("export Delivery action requires target_artifact_id")
        return self


class BaseAnswerBlockV1(ContractModel):
    block_id: ContractId
    label: str | None = Field(default=None, max_length=512)
    order: int = Field(ge=0, le=31)
    binding: ContentBindingV1
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    visibility: BlockVisibility = "primary"

    @model_validator(mode="after")
    def _citations_are_unique(self) -> "BaseAnswerBlockV1":
        _assert_unique(self.citation_ids, "answer block Citation IDs")
        return self


class SummaryBlockV1(BaseAnswerBlockV1):
    kind: Literal["summary"] = "summary"
    headline: str | None = Field(default=None, max_length=1_000)
    body: str = Field(min_length=1, max_length=32_000)


class KeyFindingsBlockV1(BaseAnswerBlockV1):
    kind: Literal["key_findings"] = "key_findings"
    items: tuple[FindingItemV1, ...] = Field(min_length=1, max_length=12)


class MetricGridBlockV1(BaseAnswerBlockV1):
    kind: Literal["metric_grid"] = "metric_grid"
    items: tuple[MetricItemV1, ...] = Field(min_length=1, max_length=64)


class DataTableBlockV1(BaseAnswerBlockV1):
    kind: Literal["data_table"] = "data_table"
    data_view_id: ContractId
    columns: tuple[DataTableColumnV1, ...] = Field(min_length=1, max_length=256)
    rows: tuple[DataTableRowV1, ...] = Field(default_factory=tuple, max_length=200)
    row_count: int = Field(ge=0)
    preview_row_count: int = Field(ge=0, le=200)
    overflow: Literal["horizontal_scroll"] = "horizontal_scroll"
    wrap_cells: Literal[True] = True
    sticky_header: bool = True
    artifact_id: ContractId | None = None

    @model_validator(mode="after")
    def _table_is_rectangular(self) -> "DataTableBlockV1":
        _assert_unique((item.column_id for item in self.columns), "table column IDs")
        _assert_unique((item.row_id for item in self.rows), "table row IDs")
        expected = {item.column_id for item in self.columns}
        for row in self.rows:
            if {item.column_id for item in row.cells} != expected:
                raise ValueError("table row must contain exactly one cell for every column")
        if self.preview_row_count != len(self.rows):
            raise ValueError("preview_row_count must equal inline row count")
        if self.preview_row_count > self.row_count:
            raise ValueError("table preview cannot exceed total row count")
        if self.row_count > self.preview_row_count and self.artifact_id is None:
            raise ValueError("truncated table preview requires an Artifact")
        return self


class ChartBlockV1(BaseAnswerBlockV1):
    kind: Literal["chart"] = "chart"
    chart_type: Literal["line", "bar", "stacked_bar", "donut"]
    title: NonEmptyStr
    unit: NonEmptyStr | None = None
    categories: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=2_000)
    series: tuple[ChartSeriesV1, ...] = Field(min_length=1, max_length=64)
    accessible_summary: NonEmptyStr
    accessible_table_block_id: ContractId

    @model_validator(mode="after")
    def _series_match_categories(self) -> "ChartBlockV1":
        _assert_unique((item.series_id for item in self.series), "chart series IDs")
        if any(len(item.values) != len(self.categories) for item in self.series):
            raise ValueError("chart series length must match categories")
        return self


class LimitationsBlockV1(BaseAnswerBlockV1):
    kind: Literal["limitations"] = "limitations"
    items: tuple[LimitationItemV1, ...] = Field(min_length=1, max_length=64)


class CitationsBlockV1(BaseAnswerBlockV1):
    kind: Literal["citations"] = "citations"
    display: Literal["capsules", "numbered_list"] = "capsules"


class ArtifactBlockV1(BaseAnswerBlockV1):
    kind: Literal["artifact"] = "artifact"
    artifact_id: ContractId
    artifact_kind: Literal["report"] = "report"
    title: NonEmptyStr
    status: Literal["pending", "ready", "failed"]
    open_mode: Literal["drawer", "route"] = "drawer"


class ActionsBlockV1(BaseAnswerBlockV1):
    kind: Literal["actions"] = "actions"
    actions: tuple[DeliveryActionV1, ...] = Field(min_length=1, max_length=16)


class RefusalBlockV1(BaseAnswerBlockV1):
    kind: Literal["refusal"] = "refusal"
    title: NonEmptyStr
    message: NonEmptyStr
    reason_code: NonEmptyStr
    recoverable: bool
    suggested_actions: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=8)


AnswerBlockV1 = Annotated[
    SummaryBlockV1
    | KeyFindingsBlockV1
    | MetricGridBlockV1
    | DataTableBlockV1
    | ChartBlockV1
    | LimitationsBlockV1
    | CitationsBlockV1
    | ArtifactBlockV1
    | ActionsBlockV1
    | RefusalBlockV1,
    Field(discriminator="kind"),
]


class ArtifactDescriptorV1(ContractModel):
    artifact_id: ContractId
    kind: Literal["report"]
    version: NonEmptyStr
    title: NonEmptyStr
    status: Literal["pending", "ready", "failed"]
    snapshot_ref: ArtifactRef
    available_formats: tuple[Literal["html", "pdf", "xlsx", "csv"], ...] = ()
    created_at: datetime
    expires_at: datetime | None = None

    @field_validator("created_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Artifact timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _artifact_is_consistent(self) -> "ArtifactDescriptorV1":
        _assert_unique(self.available_formats, "Artifact formats")
        if self.expires_at is not None and self.expires_at <= self.created_at:
            raise ValueError("Artifact expires_at must be after created_at")
        return self


class DeliveryCapabilityV1(ContractModel):
    capability_id: NonEmptyStr
    enabled: bool
    disabled_reason: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _reason_matches_enabled(self) -> "DeliveryCapabilityV1":
        if self.enabled == (self.disabled_reason is not None):
            raise ValueError("disabled capability requires exactly one disabled_reason")
        return self


class _AnswerViewModelPayloadV1(ContractModel):
    view_model_id: ContractId
    delivery_plan_ref: ArtifactRef
    request_id: ContractId
    trace_id: ContractId
    status: Literal["ready", "partial", "refused", "failed"]
    locale: NonEmptyStr
    timezone: NonEmptyStr
    data_as_of: datetime | None = None
    blocks: tuple[AnswerBlockV1, ...] = Field(min_length=1, max_length=32)
    citations: tuple[CitationItemV2, ...] = Field(default_factory=tuple, max_length=2_048)
    artifacts: tuple[ArtifactDescriptorV1, ...] = Field(default_factory=tuple, max_length=32)
    capabilities: tuple[DeliveryCapabilityV1, ...] = Field(default_factory=tuple, max_length=32)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    created_at: datetime

    @field_validator("data_as_of", "created_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Answer View timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _view_is_closed(self) -> "_AnswerViewModelPayloadV1":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        _assert_unique((item.block_id for item in self.blocks), "answer block IDs")
        orders = tuple(item.order for item in self.blocks)
        _assert_unique(orders, "answer block order values")
        if orders != tuple(sorted(orders)):
            raise ValueError("answer blocks must be sorted by order")
        _assert_unique((item.citation_id for item in self.citations), "Citation IDs")
        _assert_unique((item.evidence_id for item in self.citations), "Citation Evidence IDs")
        _assert_unique((item.artifact_id for item in self.artifacts), "Artifact IDs")
        _assert_unique((item.capability_id for item in self.capabilities), "capability IDs")
        _assert_unique(self.reason_codes, "Answer View reason codes")
        citation_ids = {item.citation_id for item in self.citations}
        evidence_by_citation = {item.citation_id: item.evidence_id for item in self.citations}
        for block in self.blocks:
            if not set(block.citation_ids) <= citation_ids:
                raise ValueError("answer block references undeclared Citation")
            if not {evidence_by_citation[citation_id] for citation_id in block.citation_ids} <= set(
                block.binding.evidence_ids
            ):
                raise ValueError("answer block Citation is outside its Evidence binding")
            if isinstance(block, KeyFindingsBlockV1):
                for finding in block.items:
                    if finding.claim_id not in block.binding.claim_ids:
                        raise ValueError("finding Claim is outside its block binding")
                    if not set(finding.citation_ids) <= citation_ids:
                        raise ValueError("finding references undeclared Citation")
                    resolved = {
                        evidence_by_citation[citation_id] for citation_id in finding.citation_ids
                    }
                    if resolved != set(finding.evidence_ids):
                        raise ValueError(
                            "finding Citations must resolve exactly to its Evidence IDs"
                        )
                    if not resolved <= set(block.binding.evidence_ids):
                        raise ValueError("finding Evidence is outside its block binding")
        refusal_blocks = sum(item.kind == "refusal" for item in self.blocks)
        if self.status == "refused" and refusal_blocks != 1:
            raise ValueError("refused Answer View requires exactly one refusal block")
        if self.status != "refused" and refusal_blocks:
            raise ValueError("only refused Answer View may carry a refusal block")
        return self


class AnswerViewModelV1(_AnswerViewModelPayloadV1):
    schema_version: Literal[ANSWER_VIEW_MODEL_V1] = ANSWER_VIEW_MODEL_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values) -> "AnswerViewModelV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnswerViewModelPayloadV1(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "AnswerViewModelV1":
        payload = _AnswerViewModelPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Answer View Model content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.view_model_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


def _assert_unique(values: Iterable[object], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")
