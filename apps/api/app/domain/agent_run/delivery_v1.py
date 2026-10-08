"""Framework-neutral Delivery planning contracts."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.execution_result import ArtifactRef, RequestRef
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

DELIVERY_REQUEST_V1 = "delivery-request.v1"
CITATION_CATALOG_V1 = "citation-catalog.v1"
DELIVERY_PLAN_REQUEST_V1 = "delivery-plan-request.v1"
DELIVERY_PLAN_V1 = "delivery-plan.v1"
DELIVERY_PLAN_RESULT_V1 = "delivery-plan-result.v1"
DELIVERY_STATE_PROJECTION_V1 = "delivery-state-projection.v1"

DeliverySurface: TypeAlias = Literal["chat", "artifact", "report_preview", "export"]
DeliveryFormat: TypeAlias = Literal["view_model", "html", "pdf", "xlsx", "csv"]
SectionKind: TypeAlias = Literal[
    "summary",
    "key_findings",
    "metric_grid",
    "data_table",
    "chart",
    "limitations",
    "citations",
    "artifact",
    "actions",
    "refusal",
]


class DeliveryRequestV1(ContractModel):
    schema_version: Literal[DELIVERY_REQUEST_V1] = DELIVERY_REQUEST_V1
    delivery_request_id: ContractId
    request_ref: RequestRef
    surface: DeliverySurface
    format: DeliveryFormat
    detail_level: Literal["concise", "standard", "detailed"]
    locale: NonEmptyStr
    timezone: NonEmptyStr
    max_inline_rows: int = Field(default=50, ge=1, le=200)
    max_inline_blocks: int = Field(default=16, ge=1, le=32)
    requested_at: datetime

    @field_validator("requested_at")
    @classmethod
    def _requested_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delivery requested_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _surface_matches_format(self) -> "DeliveryRequestV1":
        if self.surface == "chat" and self.format != "view_model":
            raise ValueError("chat Delivery surface requires view_model format")
        if self.surface == "export" and self.format == "view_model":
            raise ValueError("export Delivery surface requires an export format")
        return self


class CitationCatalogItemV1(ContractModel):
    evidence_id: ContractId
    citation_id: ContractId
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

    @model_validator(mode="after")
    def _source_has_required_locator(self) -> "CitationCatalogItemV1":
        if self.source_type == "temporary_attachment" and self.file_id is None:
            raise ValueError("temporary attachment Citation requires file_id locator")
        if self.source_type == "public_web" and (
            self.file_name is None or self.source_span is None
        ):
            raise ValueError("public web Citation requires title and URL locators")
        return self


class CitationCatalogV1(ContractModel):
    schema_version: Literal[CITATION_CATALOG_V1] = CITATION_CATALOG_V1
    evidence_bundle_ref: ArtifactRef
    items: tuple[CitationCatalogItemV1, ...] = Field(default_factory=tuple, max_length=2_048)

    @model_validator(mode="after")
    def _catalog_is_bijective(self) -> "CitationCatalogV1":
        _assert_unique((item.evidence_id for item in self.items), "Citation Evidence IDs")
        _assert_unique((item.citation_id for item in self.items), "Citation IDs")
        return self


class ContentBindingV1(ContractModel):
    claim_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    data_view_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    comparison_matrix_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    calculation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=256)
    limitation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    evidence_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)

    @model_validator(mode="after")
    def _bindings_are_unique(self) -> "ContentBindingV1":
        for values, label in (
            (self.claim_ids, "Claim"),
            (self.data_view_ids, "data view"),
            (self.comparison_matrix_ids, "comparison matrix"),
            (self.calculation_ids, "calculation"),
            (self.limitation_ids, "limitation"),
            (self.evidence_ids, "Evidence"),
        ):
            _assert_unique(values, f"content binding {label} IDs")
        return self

    @property
    def is_empty(self) -> bool:
        return not any(
            (
                self.claim_ids,
                self.data_view_ids,
                self.comparison_matrix_ids,
                self.calculation_ids,
                self.limitation_ids,
                self.evidence_ids,
            )
        )


class SummaryOptionsV1(ContractModel):
    kind: Literal["summary"] = "summary"
    max_claims: int = Field(default=4, ge=1, le=8)
    show_data_as_of: bool = True


class KeyFindingsOptionsV1(ContractModel):
    kind: Literal["key_findings"] = "key_findings"
    max_items: int = Field(default=8, ge=1, le=12)
    group_by: Literal["none", "statement_kind", "subject"] = "none"


class MetricGridOptionsV1(ContractModel):
    kind: Literal["metric_grid"] = "metric_grid"
    columns: int = Field(default=3, ge=1, le=4)
    show_unit: bool = True


class DataTableOptionsV1(ContractModel):
    kind: Literal["data_table"] = "data_table"
    max_inline_rows: int = Field(default=50, ge=1, le=200)
    overflow: Literal["horizontal_scroll"] = "horizontal_scroll"
    wrap_cells: Literal[True] = True
    sticky_header: bool = True
    progressive_reveal: bool = True


class ChartOptionsV1(ContractModel):
    kind: Literal["chart"] = "chart"
    chart_type: Literal["line", "bar", "stacked_bar", "donut"]
    accessible_table_required: Literal[True] = True
    legend: bool = True


class LimitationsOptionsV1(ContractModel):
    kind: Literal["limitations"] = "limitations"
    initially_expanded: bool = True


class CitationsOptionsV1(ContractModel):
    kind: Literal["citations"] = "citations"
    display: Literal["capsules", "numbered_list"] = "capsules"


class ArtifactOptionsV1(ContractModel):
    kind: Literal["artifact"] = "artifact"
    artifact_kind: Literal["report"] = "report"
    open_mode: Literal["drawer", "route"] = "drawer"


class ActionOptionsV1(ContractModel):
    kind: Literal["actions"] = "actions"
    allowed_actions: tuple[
        Literal[
            "open_artifact",
            "export_pdf",
            "export_xlsx",
            "export_csv",
            "view_evidence",
        ],
        ...,
    ] = ()

    @model_validator(mode="after")
    def _actions_are_unique(self) -> "ActionOptionsV1":
        _assert_unique(self.allowed_actions, "allowed Delivery actions")
        return self


class RefusalOptionsV1(ContractModel):
    kind: Literal["refusal"] = "refusal"
    recoverable: bool = False


DeliverySectionOptionsV1 = Annotated[
    SummaryOptionsV1
    | KeyFindingsOptionsV1
    | MetricGridOptionsV1
    | DataTableOptionsV1
    | ChartOptionsV1
    | LimitationsOptionsV1
    | CitationsOptionsV1
    | ArtifactOptionsV1
    | ActionOptionsV1
    | RefusalOptionsV1,
    Field(discriminator="kind"),
]


class DeliverySectionSpecV1(ContractModel):
    section_id: ContractId
    kind: SectionKind
    label_key: NonEmptyStr
    order: int = Field(ge=0, le=31)
    binding: ContentBindingV1
    options: DeliverySectionOptionsV1

    @model_validator(mode="after")
    def _option_and_binding_match_section(self) -> "DeliverySectionSpecV1":
        if self.options.kind != self.kind:
            raise ValueError("Delivery section options kind mismatch")
        if self.kind not in {"actions", "refusal"} and self.binding.is_empty:
            raise ValueError("content Delivery section requires a non-empty binding")
        return self


class ArtifactPolicyV1(ContractModel):
    max_inline_bytes: int = Field(default=262_144, ge=1, le=1_048_576)
    large_payload_mode: Literal["artifact_ref"] = "artifact_ref"
    report_open_mode: Literal["drawer", "route"] = "drawer"


class _DeliveryPlanPayloadV1(ContractModel):
    delivery_plan_id: ContractId
    analysis_output_ref: ArtifactRef
    analysis_output_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_ref: RequestRef
    surface: DeliverySurface
    format: DeliveryFormat
    detail_level: Literal["concise", "standard", "detailed"]
    locale: NonEmptyStr
    timezone: NonEmptyStr
    sections: tuple[DeliverySectionSpecV1, ...] = Field(min_length=1, max_length=32)
    citation_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=2_048)
    artifact_policy: ArtifactPolicyV1 = Field(default_factory=ArtifactPolicyV1)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delivery plan created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _plan_is_closed(self) -> "_DeliveryPlanPayloadV1":
        if self.analysis_output_hash != self.analysis_output_ref.artifact_hash:
            raise ValueError("Delivery plan Analysis output ref/hash mismatch")
        _assert_unique((item.section_id for item in self.sections), "Delivery section IDs")
        orders = tuple(item.order for item in self.sections)
        _assert_unique(orders, "Delivery section order values")
        if orders != tuple(sorted(orders)):
            raise ValueError("Delivery sections must be sorted by order")
        _assert_unique(self.citation_ids, "Delivery plan Citation IDs")
        return self


class DeliveryPlanV1(_DeliveryPlanPayloadV1):
    schema_version: Literal[DELIVERY_PLAN_V1] = DELIVERY_PLAN_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values) -> "DeliveryPlanV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DeliveryPlanPayloadV1(**values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "DeliveryPlanV1":
        payload = _DeliveryPlanPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Delivery plan content hash mismatch")
        return self

    def to_ref(self) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=self.delivery_plan_id,
            revision=1,
            artifact_hash=self.content_hash,
        )


class DeliveryPlanRequestV1(ContractModel):
    schema_version: Literal[DELIVERY_PLAN_REQUEST_V1] = DELIVERY_PLAN_REQUEST_V1
    idempotency_key: NonEmptyStr
    analysis_output: AnalysisOutputEnvelopeV1
    analysis_output_ref: ArtifactRef
    delivery_request: DeliveryRequestV1
    citation_catalog: CitationCatalogV1

    @model_validator(mode="after")
    def _request_lineage_matches(self) -> "DeliveryPlanRequestV1":
        if self.analysis_output.to_ref() != self.analysis_output_ref:
            raise ValueError("Delivery plan request Analysis output ref mismatch")
        if self.analysis_output.request_ref != self.delivery_request.request_ref:
            raise ValueError("Delivery request lineage mismatch")
        if self.analysis_output.verified_snapshot_ref is None:
            raise ValueError("Delivery plan request requires deliverable Analysis output")
        if self.delivery_request.requested_at < self.analysis_output.produced_at:
            raise ValueError("Delivery request cannot precede Analysis output")
        grant = self.analysis_output.scope_grant_ref
        if not grant.issued_at <= self.delivery_request.requested_at < grant.expires_at:
            raise ValueError("Delivery plan request requires an active ScopeGrant")
        return self


class DeliveryPlanResultV1(ContractModel):
    schema_version: Literal[DELIVERY_PLAN_RESULT_V1] = DELIVERY_PLAN_RESULT_V1
    result_id: ContractId
    outcome: Literal["planned", "planned_degraded", "not_deliverable", "refused"]
    plan: DeliveryPlanV1 | None = None
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _outcome_matches_plan(self) -> "DeliveryPlanResultV1":
        planned = self.outcome in {"planned", "planned_degraded"}
        if planned != (self.plan is not None):
            raise ValueError("planned Delivery result requires exactly one plan")
        _assert_unique(self.reason_codes, "Delivery result reason codes")
        return self


class DeliveryStateProjectionV1(ContractModel):
    schema_version: Literal[DELIVERY_STATE_PROJECTION_V1] = DELIVERY_STATE_PROJECTION_V1
    idempotency_key: NonEmptyStr
    delivery_plan_ref: ArtifactRef | None = None
    outcome: Literal["planned", "planned_degraded", "not_deliverable", "refused"]
    section_count: int = Field(ge=0, le=32)
    next_action: Literal["project_frontend", "project_frontend_degraded", "refuse"]
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _projection_matches_outcome(self) -> "DeliveryStateProjectionV1":
        expected = {
            "planned": "project_frontend",
            "planned_degraded": "project_frontend_degraded",
            "not_deliverable": "refuse",
            "refused": "refuse",
        }[self.outcome]
        if self.next_action != expected:
            raise ValueError("Delivery projection next_action mismatch")
        planned = self.outcome in {"planned", "planned_degraded"}
        if planned != (self.delivery_plan_ref is not None):
            raise ValueError("planned Delivery projection requires exactly one plan ref")
        if planned != (self.section_count > 0):
            raise ValueError("planned Delivery projection requires sections")
        _assert_unique(self.reason_codes, "Delivery projection reason codes")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)


def _assert_unique(values: Iterable[object], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")
