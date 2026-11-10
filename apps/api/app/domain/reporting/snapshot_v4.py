"""Immutable, provider-neutral contract for governed day/week/month reports."""

from __future__ import annotations

from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, StrictInt, field_validator, model_validator

from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.agent_run.claims_v3 import VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
from app.domain.agent_run.delivery_v2 import DELIVERY_PLAN_V2
from app.domain.agent_run.evidence_v2 import EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION
from app.domain.agent_run.evidence_v3 import EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import DimensionRefV2, MetricRefV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.reporting.snapshot_v3 import CreatorProvenanceV3
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1
from app.domain.reporting.request_plan_v1 import REPORT_PROFILE_V1_SCHEMA_VERSION
from app.domain.reporting.report_period_policy import previous_natural_period_start

REPORT_SNAPSHOT_V4_SCHEMA_VERSION = "report-snapshot.v4"
REPORT_SNAPSHOT_REQUEST_ASSOCIATION_V1_SCHEMA_VERSION = "report-snapshot-request-association.v1"
ReportGranularityV4 = Literal["day", "week", "month"]
ReportPeriodModeV4 = Literal["completed", "current_to_date", "exact"]
ReportQualityV4 = Literal["complete", "limited"]
ReportFamilyV4 = Literal["sales_standard_v1", "logistics_standard_v1", "ad_hoc"]

__all__ = [
    "REPORT_SNAPSHOT_V4_SCHEMA_VERSION",
    "REPORT_SNAPSHOT_REQUEST_ASSOCIATION_V1_SCHEMA_VERSION",
    "EffectiveReportSettingsV4",
    "ReportGranularityV4",
    "ReportFamilyV4",
    "ReportPeriodModeV4",
    "ReportQualityV4",
    "ReportPresentationKpiV4",
    "ReportPresentationSnapshotV4",
    "ReportPresentationTableV4",
    "ReportingComparisonWindowV4",
    "ReportingPeriodV4",
    "ReportingWindowV4",
    "ReportSnapshotSummaryV4",
    "ReportSnapshotRequestAssociationV1",
    "ReportSnapshotV4",
]


class ReportingWindowV4(ContractModel):
    """One exact half-open window in the report's effective timezone."""

    start_at: datetime
    end_at_exclusive: datetime

    @field_validator("start_at", "end_at_exclusive")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Report Snapshot v4 windows must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _window_is_ordered(self) -> "ReportingWindowV4":
        if self.end_at_exclusive <= self.start_at:
            raise ValueError("Report Snapshot v4 window end must be after start")
        return self


class ReportingComparisonWindowV4(ContractModel):
    comparison_id: ContractId
    comparison_kind: Literal["previous_period", "year_over_year"]
    window: ReportingWindowV4


class ReportingPeriodV4(ContractModel):
    granularity: ReportGranularityV4
    period_mode: ReportPeriodModeV4
    period_label: NonEmptyStr
    timezone: NonEmptyStr
    primary_window: ReportingWindowV4
    comparison_windows: tuple[ReportingComparisonWindowV4, ...] = Field(
        default_factory=tuple,
        max_length=4,
    )

    @model_validator(mode="after")
    def _period_is_unambiguous(self) -> "ReportingPeriodV4":
        try:
            timezone = ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Report Snapshot v4 timezone is invalid") from exc
        boundaries = (
            self.primary_window.start_at,
            self.primary_window.end_at_exclusive,
            *(
                boundary
                for comparison in self.comparison_windows
                for boundary in (
                    comparison.window.start_at,
                    comparison.window.end_at_exclusive,
                )
            ),
        )
        for boundary in boundaries:
            if boundary.astimezone(timezone).utcoffset() != boundary.utcoffset():
                raise ValueError("Report Snapshot v4 window timezone mismatch")
        ids = tuple(item.comparison_id for item in self.comparison_windows)
        kinds = tuple(item.comparison_kind for item in self.comparison_windows)
        _require_unique(ids, "comparison window id")
        _require_unique(kinds, "comparison window kind")
        primary = self.primary_window
        primary_duration = primary.end_at_exclusive - primary.start_at
        for comparison in self.comparison_windows:
            window = comparison.window
            if max(primary.start_at, window.start_at) < min(
                primary.end_at_exclusive,
                window.end_at_exclusive,
            ):
                raise ValueError("Report Snapshot v4 comparison windows cannot overlap primary")
            if self.period_mode == "current_to_date" and (
                window.end_at_exclusive - window.start_at != primary_duration
            ):
                raise ValueError(
                    "Report Snapshot v4 current-to-date comparisons require equal elapsed windows"
                )
            if (
                self.period_mode == "current_to_date"
                and comparison.comparison_kind == "previous_period"
            ):
                expected_start = datetime.combine(
                    previous_natural_period_start(
                        self.granularity,
                        primary.start_at.astimezone(timezone).date(),
                    ),
                    time.min,
                    tzinfo=timezone,
                )
                if window.start_at != expected_start:
                    raise ValueError(
                        "Report Snapshot v4 previous-period comparison must start at "
                        "the prior natural period"
                    )
        windows = tuple(item.window for item in self.comparison_windows)
        for index, left in enumerate(windows):
            for right in windows[index + 1 :]:
                if max(left.start_at, right.start_at) < min(
                    left.end_at_exclusive,
                    right.end_at_exclusive,
                ):
                    raise ValueError("Report Snapshot v4 comparison windows cannot overlap")
        return self


class EffectiveReportSettingsV4(ContractModel):
    locale: NonEmptyStr
    timezone: NonEmptyStr
    currency: str = Field(pattern=r"^[A-Z]{3}$")

    @field_validator("timezone")
    @classmethod
    def _timezone_is_valid(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Report Snapshot v4 effective timezone is invalid") from exc
        return value


ReportPresentationCellV4 = str | StrictInt | bool | None


class ReportPresentationKpiV4(ContractModel):
    """One verified display value frozen by Delivery after closure validation."""

    metric_id: ContractId
    label: NonEmptyStr
    raw_decimal_string: str | None = None
    display_value: NonEmptyStr
    unit: str | None = None
    comparison_value: str | None = None
    comparison_rate: str | None = None
    status: Literal["ready", "limited"] = "ready"


class ReportPresentationTableV4(ContractModel):
    """A bounded, already-verified table projection; rows are presentation values."""

    table_id: ContractId
    title: NonEmptyStr
    columns: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    rows: tuple[tuple[ReportPresentationCellV4, ...], ...] = Field(
        default_factory=tuple,
        max_length=100_000,
    )
    total_rows: int = Field(ge=0)
    is_detail: bool = False
    render_warning: str | None = None

    @model_validator(mode="after")
    def _row_widths_match_columns(self) -> "ReportPresentationTableV4":
        if self.total_rows != len(self.rows):
            raise ValueError("Report Snapshot v4 presentation table row count mismatch")
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("Report Snapshot v4 presentation table row width mismatch")
        return self


class ReportPresentationSnapshotV4(ContractModel):
    """Content-hashed Delivery projection used for snapshot-only recovery."""

    narratives: tuple[ReportNarrativeSnapshotV1, ...] = Field(min_length=1, max_length=64)
    kpis: tuple[ReportPresentationKpiV4, ...] = Field(min_length=1, max_length=32)
    tables: tuple[ReportPresentationTableV4, ...] = Field(default_factory=tuple, max_length=64)
    citation_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _identity_is_closed(self) -> "ReportPresentationSnapshotV4":
        _require_unique(tuple(item.narrative_id for item in self.narratives), "narrative id")
        _require_unique(tuple(item.metric_id for item in self.kpis), "presentation metric id")
        _require_unique(tuple(item.table_id for item in self.tables), "presentation table id")
        _require_unique(self.citation_ids, "presentation citation id")
        used_citations = tuple(
            dict.fromkeys(
                citation_id
                for narrative in self.narratives
                for citation_id in narrative.citation_ids
            )
        )
        if used_citations != self.citation_ids:
            raise ValueError("Report Snapshot v4 presentation citation closure mismatch")
        return self


class _ReportSnapshotPayloadV4(ContractModel):
    report_snapshot_id: ContractId
    revision: int = Field(default=1, ge=1)
    report_family: ReportFamilyV4
    report_profile_ref: VersionedArtifactRefV1
    reporting_period: ReportingPeriodV4
    effective_settings: EffectiveReportSettingsV4
    quality: ReportQualityV4
    presentation_snapshot: ReportPresentationSnapshotV4
    creator_provenance: CreatorProvenanceV3
    request_ref: RequestRef
    runtime_ref: RuntimeLineageRefV1
    source_report_snapshot_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        default_factory=tuple,
        max_length=8,
    )
    analysis_output_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=8)
    verified_analysis_snapshot_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        min_length=1,
        max_length=8,
    )
    citation_catalog_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=8)
    delivery_plan_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=8)
    metric_definition_versions: tuple[MetricRefV2, ...] = Field(min_length=1, max_length=32)
    dimension_definition_versions: tuple[DimensionRefV2, ...] = Field(min_length=1, max_length=32)
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    source_binding_versions: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    limitations: tuple[AnalysisLimitationV1, ...] = Field(default_factory=tuple, max_length=64)
    data_as_of: datetime
    frozen_at: datetime
    supersedes: VersionedArtifactRefV1 | None = None

    @field_validator("data_as_of", "frozen_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Report Snapshot v4 timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _audit_closure_is_valid(self) -> "_ReportSnapshotPayloadV4":
        if self.report_profile_ref.artifact_schema_version != REPORT_PROFILE_V1_SCHEMA_VERSION:
            raise ValueError(
                f"Report Snapshot v4 profile ref requires {REPORT_PROFILE_V1_SCHEMA_VERSION}"
            )
        if self.reporting_period.timezone != self.effective_settings.timezone:
            raise ValueError("Report Snapshot v4 effective/reporting timezone mismatch")
        if self.creator_provenance.actor_ref != self.request_ref.actor_id:
            raise ValueError("Report Snapshot v4 creator actor mismatch")
        if self.frozen_at != self.creator_provenance.created_at:
            raise ValueError("Report Snapshot v4 freeze time must equal creator provenance")
        if self.data_profile_refs != self.runtime_ref.runtime_data_profile_refs:
            raise ValueError("Report Snapshot v4 DataProfile lineage mismatch")
        if self.source_binding_versions != self.runtime_ref.source_binding_versions:
            raise ValueError("Report Snapshot v4 source binding lineage mismatch")
        if self.quality == "limited" and not self.limitations:
            raise ValueError("Report Snapshot v4 limited quality requires limitations")
        metric_ids = tuple(item.metric_id for item in self.metric_definition_versions)
        presentation_metric_ids = tuple(item.metric_id for item in self.presentation_snapshot.kpis)
        if set(metric_ids) != set(presentation_metric_ids):
            raise ValueError("Report Snapshot v4 presentation metric definition mismatch")
        if self.reporting_period.period_mode == "current_to_date":
            if self.data_as_of != self.reporting_period.primary_window.end_at_exclusive:
                raise ValueError("Report Snapshot v4 current-to-date window must end at data_as_of")
        elif self.data_as_of < self.reporting_period.primary_window.end_at_exclusive:
            raise ValueError("Report Snapshot v4 data_as_of cannot predate the primary window")
        ref_groups = (
            self.analysis_output_refs,
            self.verified_analysis_snapshot_refs,
            self.citation_catalog_refs,
            self.delivery_plan_refs,
        )
        if len({len(group) for group in ref_groups}) != 1:
            raise ValueError("Report Snapshot v4 layer refs must be non-empty and aligned")
        expected_schemas = (
            (self.analysis_output_refs, ANALYSIS_OUTPUT_ENVELOPE_V2, "AnalysisOutput"),
            (
                self.verified_analysis_snapshot_refs,
                VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
                "VerifiedSnapshot",
            ),
            (
                self.citation_catalog_refs,
                (
                    EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
                    EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION,
                ),
                "Citation",
            ),
            (self.delivery_plan_refs, DELIVERY_PLAN_V2, "Delivery"),
        )
        for refs, expected_schema, label in expected_schemas:
            allowed = expected_schema if isinstance(expected_schema, tuple) else (expected_schema,)
            if any(item.artifact_schema_version not in allowed for item in refs):
                raise ValueError(f"Report Snapshot v4 {label} refs require {' or '.join(allowed)}")
        for label, refs in (
            ("source report snapshot", self.source_report_snapshot_refs),
            ("AnalysisOutput", self.analysis_output_refs),
            ("VerifiedSnapshot", self.verified_analysis_snapshot_refs),
            ("Citation", self.citation_catalog_refs),
            ("Delivery", self.delivery_plan_refs),
            ("DataProfile", self.data_profile_refs),
        ):
            _require_unique(tuple(item.ref_hash for item in refs), f"{label} ref")
        _require_unique(tuple(item.metric_id for item in self.metric_definition_versions), "metric")
        _require_unique(
            tuple(item.dimension_id for item in self.dimension_definition_versions),
            "dimension",
        )
        _require_unique(tuple(item.code for item in self.limitations), "limitation code")
        if self.revision == 1 and self.supersedes is not None:
            raise ValueError("Report Snapshot v4 revision 1 cannot supersede another snapshot")
        if self.revision > 1:
            if self.supersedes is None:
                raise ValueError("Report Snapshot v4 later revisions require supersedes")
            if self.supersedes.artifact_schema_version != REPORT_SNAPSHOT_V4_SCHEMA_VERSION:
                raise ValueError("Report Snapshot v4 can only supersede Report Snapshot v4")
            if self.supersedes.revision != self.revision - 1:
                raise ValueError("Report Snapshot v4 supersedes must reference the prior revision")
            if self.supersedes.artifact_id != self.report_snapshot_id:
                raise ValueError("Report Snapshot v4 revisions must retain report_snapshot_id")
        return self


class ReportSnapshotSummaryV4(ContractModel):
    """Allowlisted client projection; internal lineage hashes remain server-side."""

    schema_version: Literal["report-snapshot-summary.v4"] = "report-snapshot-summary.v4"
    report_snapshot_id: ContractId
    revision: int = Field(ge=1)
    report_family: ReportFamilyV4
    reporting_period: ReportingPeriodV4
    effective_settings: EffectiveReportSettingsV4
    quality: ReportQualityV4
    limitation_codes: tuple[NonEmptyStr, ...]
    data_as_of: datetime
    frozen_at: datetime


class ReportSnapshotRequestAssociationV1(ContractModel):
    """Durable proof that one actor request resolves to one exact V4 revision."""

    schema_version: Literal[REPORT_SNAPSHOT_REQUEST_ASSOCIATION_V1_SCHEMA_VERSION] = (
        REPORT_SNAPSHOT_REQUEST_ASSOCIATION_V1_SCHEMA_VERSION
    )
    request_id: ContractId
    actor_id: ContractId
    report_snapshot_ref: VersionedArtifactRefV1
    associated_at: datetime

    @field_validator("associated_at")
    @classmethod
    def _associated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report request association time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _snapshot_ref_is_v4(self) -> "ReportSnapshotRequestAssociationV1":
        if self.report_snapshot_ref.artifact_schema_version != REPORT_SNAPSHOT_V4_SCHEMA_VERSION:
            raise ValueError("report request association requires a V4 snapshot ref")
        return self


class ReportSnapshotV4(_ReportSnapshotPayloadV4):
    schema_version: Literal[REPORT_SNAPSHOT_V4_SCHEMA_VERSION] = REPORT_SNAPSHOT_V4_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def freeze(cls, **values: object) -> "ReportSnapshotV4":
        payload = _ReportSnapshotPayloadV4.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "ReportSnapshotV4":
        payload = _ReportSnapshotPayloadV4.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Report Snapshot v4 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.report_snapshot_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def to_summary(self) -> ReportSnapshotSummaryV4:
        return ReportSnapshotSummaryV4(
            report_snapshot_id=self.report_snapshot_id,
            revision=self.revision,
            report_family=self.report_family,
            reporting_period=self.reporting_period,
            effective_settings=self.effective_settings,
            quality=self.quality,
            limitation_codes=tuple(item.code for item in self.limitations),
            data_as_of=self.data_as_of,
            frozen_at=self.frozen_at,
        )


def _require_unique(values: tuple[str, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"Report Snapshot v4 {label}s must be unique")
