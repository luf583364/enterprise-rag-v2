"""Report Snapshot v3: immutable provenance over one governed V2 report."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output import AnalysisLimitationV1
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveV2,
    DimensionRefV2,
    MetricRefV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2

REPORT_SNAPSHOT_V3_SCHEMA_VERSION = "report-snapshot.v3"

FixedReportKindV3 = Literal[
    "fixed_sales_monthly",
    "fixed_sales_logistics_parallel",
]

FIXED_SALES_MONTHLY_METRIC_IDS = frozenset(
    {
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    }
)
FIXED_LOGISTICS_METRIC_IDS = frozenset(
    {
        "shipment_count",
        "delivery_quantity_total",
    }
)
FIXED_REPORT_METRIC_IDS = FIXED_SALES_MONTHLY_METRIC_IDS | FIXED_LOGISTICS_METRIC_IDS

__all__ = [
    "FIXED_LOGISTICS_METRIC_IDS",
    "FIXED_REPORT_METRIC_IDS",
    "FIXED_SALES_MONTHLY_METRIC_IDS",
    "REPORT_SNAPSHOT_V3_SCHEMA_VERSION",
    "CreatorProvenanceV3",
    "HistoricalReportSnapshotV3AuthorizationV1",
    "HistoricalScopeGrantRefV1",
    "FixedReportKindV3",
    "ReportSnapshotV3",
    "ReportingPeriodV3",
    "is_historical_v3_authorization_payload",
    "require_fixed_report_dimension_set",
    "require_fixed_report_metric_set",
]


class ReportingPeriodV3(ContractModel):
    """Explicit full-month report period; never inferred from data_as_of."""

    period_type: Literal["month"] = "month"
    period_start: date
    period_end: date
    timezone: NonEmptyStr
    period_label: NonEmptyStr
    source_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _is_one_complete_month(self) -> "ReportingPeriodV3":
        if self.period_start.day != 1:
            raise ValueError("Report Snapshot v3 requires a complete calendar month")
        expected_end = date(
            self.period_start.year,
            self.period_start.month,
            monthrange(self.period_start.year, self.period_start.month)[1],
        )
        if self.period_end != expected_end:
            raise ValueError("Report Snapshot v3 requires a complete calendar month")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Report Snapshot v3 timezone is invalid") from exc
        _require_unique(
            tuple(item.artifact_hash for item in self.source_refs),
            "period source ref",
        )
        return self


class CreatorProvenanceV3(ContractModel):
    """Server-owned actor and role provenance at the instant of freezing."""

    actor_ref: ContractId
    role_id: NonEmptyStr
    role_version: NonEmptyStr
    authorization_ref: ScopeGrantRef
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Report Snapshot v3 creator timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _authorization_is_active(self) -> "CreatorProvenanceV3":
        if not (
            self.authorization_ref.issued_at <= self.created_at < self.authorization_ref.expires_at
        ):
            raise ValueError("Report Snapshot v3 creator authorization is not active")
        return self


class HistoricalScopeGrantRefV1(ContractModel):
    """Read-only ScopeGrant shape embedded by the first ReportSnapshotV3 writer."""

    grant_id: ContractId
    grant_version: NonEmptyStr
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_outcome: Literal["full", "partial"]
    issued_at: datetime
    expires_at: datetime

    @field_validator("issued_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("historical ScopeGrant timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _expiry_is_ordered(self) -> "HistoricalScopeGrantRefV1":
        if self.expires_at <= self.issued_at:
            raise ValueError("historical ScopeGrant expires_at must be after issued_at")
        return self


class HistoricalCreatorProvenanceV3(CreatorProvenanceV3):
    """Creator provenance before authorization revision revalidation was added."""

    authorization_ref: HistoricalScopeGrantRefV1


class _ReportSnapshotPayloadV3(ContractModel):
    report_snapshot_id: ContractId
    revision: int = Field(default=1, ge=1)
    report_kind: FixedReportKindV3
    reporting_period: ReportingPeriodV3
    creator_provenance: CreatorProvenanceV3
    base_snapshot_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=8)
    verified_analysis_snapshot_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        min_length=1,
        max_length=8,
    )
    metric_definition_versions: tuple[MetricRefV2, ...] = Field(min_length=1, max_length=16)
    dimension_definition_versions: tuple[DimensionRefV2, ...] = Field(
        min_length=1,
        max_length=16,
    )
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1)
    data_as_of: datetime
    limitations: tuple[AnalysisLimitationV1, ...] = Field(default_factory=tuple, max_length=64)
    base_snapshots: tuple[ReportSnapshotV2, ...] = Field(min_length=1, max_length=8)
    frozen_at: datetime

    @field_validator("data_as_of", "frozen_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Report Snapshot v3 timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _frozen_closure_is_valid(self) -> "_ReportSnapshotPayloadV3":
        resolved_bases = tuple(
            ReportSnapshotV2.model_validate(item.model_dump()) for item in self.base_snapshots
        )
        _require_common_provenance(resolved_bases)
        if self.base_snapshot_refs != tuple(item.to_ref() for item in resolved_bases):
            raise ValueError("Report Snapshot v3 base snapshot refs mismatch")
        if self.verified_analysis_snapshot_refs != tuple(
            item.verified_analysis_snapshot_ref for item in resolved_bases
        ):
            raise ValueError("Report Snapshot v3 Verified Analysis refs mismatch")
        if self.data_profile_refs != _union_artifact_refs(
            tuple(ref for item in resolved_bases for ref in item.data_profile_refs)
        ):
            raise ValueError("Report Snapshot v3 DataProfile refs mismatch")
        _require_frozen_data_as_of(
            report_kind=self.report_kind,
            frozen=self.data_as_of,
            source_values=tuple(item.data_as_of for item in resolved_bases),
            timezone=self.reporting_period.timezone,
        )
        if any(
            self.reporting_period.timezone != item.answer_view.timezone for item in resolved_bases
        ):
            raise ValueError("Report Snapshot v3 reporting timezone mismatch")
        if any(
            self.creator_provenance.actor_ref != item.request_ref.actor_id
            for item in resolved_bases
        ):
            raise ValueError("Report Snapshot v3 creator actor mismatch")
        if self.frozen_at != self.creator_provenance.created_at:
            raise ValueError("Report Snapshot v3 freeze time must equal creator provenance")
        if any(self.frozen_at < item.frozen_at for item in resolved_bases):
            raise ValueError("Report Snapshot v3 cannot predate its base snapshot")
        _require_unique(
            tuple(item.artifact_hash for item in self.base_snapshot_refs),
            "base snapshot ref",
        )
        _require_unique(
            tuple(item.artifact_hash for item in self.verified_analysis_snapshot_refs),
            "Verified Analysis ref",
        )
        metric_ids = tuple(item.metric_id for item in self.metric_definition_versions)
        dimension_ids = tuple(item.dimension_id for item in self.dimension_definition_versions)
        _require_unique(metric_ids, "metric definition")
        _require_unique(dimension_ids, "dimension definition")
        _require_unique(
            tuple(item.code for item in self.limitations),
            "limitation code",
        )
        require_fixed_report_metric_set(self.report_kind, frozenset(metric_ids))
        require_fixed_report_dimension_set(self.report_kind, frozenset(dimension_ids))
        return self


class ReportSnapshotV3(_ReportSnapshotPayloadV3):
    """Pure, serializable V3 freeze; it owns no persistence or delivery effect."""

    schema_version: Literal[REPORT_SNAPSHOT_V3_SCHEMA_VERSION] = REPORT_SNAPSHOT_V3_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def freeze(
        cls,
        *,
        report_snapshot_id: str,
        report_kind: FixedReportKindV3,
        reporting_period: ReportingPeriodV3,
        creator_provenance: CreatorProvenanceV3,
        base_snapshots: tuple[ReportSnapshotV2, ...],
        analysis_outputs: tuple[AnalysisOutputEnvelopeV2, ...],
        verified_analysis_snapshots: tuple[VerifiedAnalysisSnapshotV3, ...],
        analysis_directives: tuple[AnalysisDirectiveV2, ...],
        revision: int = 1,
    ) -> "ReportSnapshotV3":
        """Freeze only values already closed by the V2 report and Analysis output."""

        counts = {
            len(base_snapshots),
            len(analysis_outputs),
            len(verified_analysis_snapshots),
            len(analysis_directives),
        }
        if counts == {0} or len(counts) != 1:
            raise ValueError("Report Snapshot v3 source tuples must be non-empty and aligned")
        resolved_bases = tuple(
            ReportSnapshotV2.model_validate(item.model_dump()) for item in base_snapshots
        )
        resolved_outputs = tuple(
            AnalysisOutputEnvelopeV2.model_validate(item.model_dump()) for item in analysis_outputs
        )
        resolved_verified = tuple(
            VerifiedAnalysisSnapshotV3.model_validate(item.model_dump())
            for item in verified_analysis_snapshots
        )
        resolved_directives = tuple(
            AnalysisDirectiveV2.model_validate(item.model_dump()) for item in analysis_directives
        )
        for base, output, verified, directive in zip(
            resolved_bases,
            resolved_outputs,
            resolved_verified,
            resolved_directives,
            strict=True,
        ):
            _require_source_closure(
                base=base,
                output=output,
                verified=verified,
                directive=directive,
                creator=creator_provenance,
                period=reporting_period,
            )
        _require_common_provenance(resolved_bases)
        if reporting_period.source_refs != tuple(item.to_ref() for item in resolved_directives):
            raise ValueError("Report Snapshot v3 reporting period sources mismatch")
        data_as_of = _resolve_report_data_as_of(
            report_kind=report_kind,
            source_values=tuple(item.data_as_of for item in resolved_outputs),
            timezone=reporting_period.timezone,
        )

        metric_versions = _union_metric_refs(
            tuple(
                ref
                for item in resolved_directives
                for ref in item.metric_refs
                if ref.metric_id in FIXED_REPORT_METRIC_IDS
            )
        )
        dimension_versions = _union_dimension_refs(
            tuple(
                ref
                for item in resolved_directives
                for ref in item.dimension_refs
                if ref.dimension_id in {"sales_month", "shipment_leave_out_month"}
            )
        )
        require_fixed_report_metric_set(
            report_kind,
            frozenset(item.metric_id for item in metric_versions),
        )
        require_fixed_report_dimension_set(
            report_kind,
            frozenset(item.dimension_id for item in dimension_versions),
        )
        limitations = _union_limitations(
            tuple(item for output in resolved_outputs for item in output.limitations)
        )
        data_profile_refs = _union_artifact_refs(
            tuple(ref for item in resolved_bases for ref in item.data_profile_refs)
        )

        payload = _ReportSnapshotPayloadV3(
            report_snapshot_id=report_snapshot_id,
            revision=revision,
            report_kind=report_kind,
            reporting_period=reporting_period,
            creator_provenance=creator_provenance,
            base_snapshot_refs=tuple(item.to_ref() for item in resolved_bases),
            verified_analysis_snapshot_refs=tuple(item.to_ref() for item in resolved_verified),
            metric_definition_versions=metric_versions,
            dimension_definition_versions=dimension_versions,
            data_profile_refs=data_profile_refs,
            data_as_of=data_as_of,
            limitations=limitations,
            base_snapshots=resolved_bases,
            frozen_at=creator_provenance.created_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @classmethod
    def freeze_published(
        cls,
        *,
        report_snapshot_id: str,
        report_kind: FixedReportKindV3,
        reporting_period: ReportingPeriodV3,
        creator_provenance: CreatorProvenanceV3,
        base_snapshots: tuple[ReportSnapshotV2, ...],
        metric_definition_versions: tuple[MetricRefV2, ...],
        dimension_definition_versions: tuple[DimensionRefV2, ...],
        limitations: tuple[AnalysisLimitationV1, ...] = (),
        revision: int = 1,
    ) -> "ReportSnapshotV3":
        """Freeze an already-published V2 set without re-opening source artifacts."""

        resolved_bases = tuple(
            ReportSnapshotV2.model_validate(item.model_dump()) for item in base_snapshots
        )
        if not resolved_bases:
            raise ValueError("Report Snapshot v3 requires at least one published base")
        _require_common_provenance(resolved_bases)
        if reporting_period.source_refs != tuple(
            item.analysis_directive_ref for item in resolved_bases
        ):
            raise ValueError("Report Snapshot v3 reporting period sources mismatch")
        metrics = _union_metric_refs(metric_definition_versions)
        dimensions = _union_dimension_refs(dimension_definition_versions)
        require_fixed_report_metric_set(
            report_kind,
            frozenset(item.metric_id for item in metrics),
        )
        require_fixed_report_dimension_set(
            report_kind,
            frozenset(item.dimension_id for item in dimensions),
        )
        payload = _ReportSnapshotPayloadV3(
            report_snapshot_id=report_snapshot_id,
            revision=revision,
            report_kind=report_kind,
            reporting_period=reporting_period,
            creator_provenance=creator_provenance,
            base_snapshot_refs=tuple(item.to_ref() for item in resolved_bases),
            verified_analysis_snapshot_refs=tuple(
                item.verified_analysis_snapshot_ref for item in resolved_bases
            ),
            metric_definition_versions=metrics,
            dimension_definition_versions=dimensions,
            data_profile_refs=_union_artifact_refs(
                tuple(ref for item in resolved_bases for ref in item.data_profile_refs)
            ),
            data_as_of=_resolve_report_data_as_of(
                report_kind=report_kind,
                source_values=tuple(item.data_as_of for item in resolved_bases),
                timezone=reporting_period.timezone,
            ),
            limitations=_union_limitations(limitations),
            base_snapshots=resolved_bases,
            frozen_at=creator_provenance.created_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "ReportSnapshotV3":
        payload = _ReportSnapshotPayloadV3.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Report Snapshot v3 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.report_snapshot_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    # Compatibility-only read properties for the existing report access,
    # audit and download services. They are intentionally not model fields and
    # therefore do not change the frozen V3 payload or its content hash.
    @property
    def report_id(self) -> str:
        return self.report_snapshot_id

    @property
    def report_type(self) -> str:
        return "sales_summary" if self.report_kind == "fixed_sales_monthly" else "analysis_result"

    @property
    def period_type(self) -> str:
        return "month"

    @property
    def period_start(self) -> date:
        return self.reporting_period.period_start

    @property
    def period_end(self) -> date:
        return self.reporting_period.period_end

    @property
    def created_at(self) -> datetime:
        return self.creator_provenance.created_at

    @property
    def created_by(self) -> str:
        return self.creator_provenance.actor_ref

    @property
    def created_by_role(self) -> str:
        return self.creator_provenance.role_id

    @property
    def release_id(self) -> None:
        return None


class _HistoricalReportSnapshotPayloadV3AuthorizationV1(_ReportSnapshotPayloadV3):
    creator_provenance: HistoricalCreatorProvenanceV3


class HistoricalReportSnapshotV3AuthorizationV1(ReportSnapshotV3):
    """Read-only V3 variant frozen before ScopeGrant authorization revision fields."""

    creator_provenance: HistoricalCreatorProvenanceV3

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "HistoricalReportSnapshotV3AuthorizationV1":
        payload = _HistoricalReportSnapshotPayloadV3AuthorizationV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("historical Report Snapshot v3 content hash mismatch")
        return self


def is_historical_v3_authorization_payload(value: object) -> bool:
    """Return true only for the exact pre-revision authorization reference shape."""

    if not isinstance(value, dict):
        return False
    creator = value.get("creator_provenance")
    if not isinstance(creator, dict):
        return False
    authorization_ref = creator.get("authorization_ref")
    if not isinstance(authorization_ref, dict):
        return False
    return (
        "authorization_revision" not in authorization_ref
        and "authorization_revalidate_at" not in authorization_ref
    )


def require_fixed_report_metric_set(
    report_kind: FixedReportKindV3,
    metric_ids: frozenset[str],
) -> None:
    """Reject arbitrary metrics and incomplete cross-domain report profiles."""

    if not metric_ids or not metric_ids <= FIXED_REPORT_METRIC_IDS:
        raise ValueError("Report Snapshot v3 contains an unapproved metric set")
    expected = (
        FIXED_SALES_MONTHLY_METRIC_IDS
        if report_kind == "fixed_sales_monthly"
        else FIXED_REPORT_METRIC_IDS
    )
    if metric_ids != expected:
        raise ValueError("Fixed report requires its exact approved metric set")


def require_fixed_report_dimension_set(
    report_kind: FixedReportKindV3,
    dimension_ids: frozenset[str],
) -> None:
    expected = (
        frozenset({"sales_month"})
        if report_kind == "fixed_sales_monthly"
        else frozenset({"sales_month", "shipment_leave_out_month"})
    )
    if dimension_ids != expected:
        raise ValueError("Fixed report requires its exact approved dimension set")


def _require_period_matches_directive(
    period: ReportingPeriodV3,
    directive: AnalysisDirectiveV2,
) -> None:
    try:
        start_text, end_text = directive.time_scope.split("/", maxsplit=1)
        directive_start = date.fromisoformat(start_text)
        directive_end = date.fromisoformat(end_text)
    except (AttributeError, ValueError) as exc:
        raise ValueError("Report Snapshot v3 Directive period is invalid") from exc
    if directive_start != period.period_start or directive_end not in {
        period.period_end,
        date.fromordinal(period.period_end.toordinal() + 1),
    }:
        raise ValueError("Report Snapshot v3 period does not match Analysis Directive")


def _require_source_closure(
    *,
    base: ReportSnapshotV2,
    output: AnalysisOutputEnvelopeV2,
    verified: VerifiedAnalysisSnapshotV3,
    directive: AnalysisDirectiveV2,
    creator: CreatorProvenanceV3,
    period: ReportingPeriodV3,
) -> None:
    if base.analysis_output_ref != output.to_ref():
        raise ValueError("Report Snapshot v3 Analysis output ref mismatch")
    if base.verified_analysis_snapshot_ref != verified.to_ref():
        raise ValueError("Report Snapshot v3 Verified Analysis ref mismatch")
    if output.verified_snapshot != verified:
        raise ValueError("Report Snapshot v3 embedded Verified Analysis mismatch")
    if output.verified_snapshot_ref != verified.to_ref():
        raise ValueError("Report Snapshot v3 Analysis/Verified ref mismatch")
    if output.runtime_ref != base.runtime_ref:
        raise ValueError("Report Snapshot v3 runtime lineage mismatch")
    if output.scope_grant_ref != creator.authorization_ref:
        raise ValueError("Report Snapshot v3 creator authorization mismatch")
    if base.analysis_directive_ref != directive.to_ref():
        raise ValueError("Report Snapshot v3 Analysis Directive ref mismatch")
    if verified.analysis_input.directive != directive:
        raise ValueError("Report Snapshot v3 Analysis Directive content mismatch")
    if directive.to_ref() not in period.source_refs:
        raise ValueError("Report Snapshot v3 reporting period source mismatch")
    _require_period_matches_directive(period, directive)


def _require_common_provenance(bases: tuple[ReportSnapshotV2, ...]) -> None:
    first = bases[0]
    for item in bases[1:]:
        if item.request_ref != first.request_ref:
            raise ValueError("Report Snapshot v3 sources require one request provenance")
        if (
            item.runtime_ref.release_id != first.runtime_ref.release_id
            or item.runtime_ref.capability_registry_version
            != first.runtime_ref.capability_registry_version
            or item.runtime_ref.policy_snapshot_version != first.runtime_ref.policy_snapshot_version
        ):
            raise ValueError("Report Snapshot v3 sources require common runtime provenance")
        if (
            item.answer_view.locale != first.answer_view.locale
            or item.answer_view.timezone != first.answer_view.timezone
        ):
            raise ValueError("Report Snapshot v3 sources require common presentation provenance")


def _union_metric_refs(values: tuple[MetricRefV2, ...]) -> tuple[MetricRefV2, ...]:
    by_id: dict[str, MetricRefV2] = {}
    for item in values:
        existing = by_id.get(item.metric_id)
        if existing is not None and existing != item:
            raise ValueError("Report Snapshot v3 metric versions conflict")
        by_id[item.metric_id] = item
    return tuple(by_id[key] for key in sorted(by_id))


def _union_dimension_refs(
    values: tuple[DimensionRefV2, ...],
) -> tuple[DimensionRefV2, ...]:
    by_id: dict[str, DimensionRefV2] = {}
    for item in values:
        existing = by_id.get(item.dimension_id)
        if existing is not None and existing != item:
            raise ValueError("Report Snapshot v3 dimension versions conflict")
        by_id[item.dimension_id] = item
    return tuple(by_id[key] for key in sorted(by_id))


def _union_artifact_refs(
    values: tuple[VersionedArtifactRefV1, ...],
) -> tuple[VersionedArtifactRefV1, ...]:
    by_id: dict[tuple[str, str], VersionedArtifactRefV1] = {}
    for item in values:
        key = (item.artifact_schema_version, item.artifact_id)
        existing = by_id.get(key)
        if existing is not None and existing != item:
            raise ValueError("Report Snapshot v3 DataProfile versions conflict")
        by_id[key] = item
    return tuple(by_id[key] for key in sorted(by_id))


def _union_limitations(
    values: tuple[AnalysisLimitationV1, ...],
) -> tuple[AnalysisLimitationV1, ...]:
    grouped: dict[str, list[AnalysisLimitationV1]] = {}
    for item in values:
        grouped.setdefault(item.code, []).append(item)
    result: list[AnalysisLimitationV1] = []
    for code in sorted(grouped):
        items = grouped[code]
        first = items[0]
        if any(
            item.message != first.message or item.severity != first.severity for item in items[1:]
        ):
            raise ValueError("Report Snapshot v3 limitations conflict")
        related_claim_ids = tuple(
            sorted({value for item in items for value in item.related_claim_ids})
        )
        related_data_view_ids = tuple(
            sorted({value for item in items for value in item.related_data_view_ids})
        )
        evidence_ids = tuple(sorted({value for item in items for value in item.evidence_ids}))
        limitation_id = (
            "report-limitation-"
            + canonical_sha256(
                {
                    "code": code,
                    "message": first.message,
                    "severity": first.severity,
                    "related_claim_ids": related_claim_ids,
                    "related_data_view_ids": related_data_view_ids,
                    "evidence_ids": evidence_ids,
                }
            )[:24]
        )
        result.append(
            AnalysisLimitationV1(
                limitation_id=limitation_id,
                code=code,
                message=first.message,
                severity=first.severity,
                related_claim_ids=related_claim_ids,
                related_data_view_ids=related_data_view_ids,
                evidence_ids=evidence_ids,
            )
        )
    return tuple(result)


def _resolve_report_data_as_of(
    *,
    report_kind: FixedReportKindV3,
    source_values: tuple[datetime | None, ...],
    timezone: str,
) -> datetime:
    if not source_values or any(item is None for item in source_values):
        raise ValueError("Report Snapshot v3 requires data_as_of")
    resolved = tuple(item for item in source_values if item is not None)
    if report_kind == "fixed_sales_monthly":
        if len(set(resolved)) != 1:
            raise ValueError("Sales report sources require exact data_as_of")
        return resolved[0]
    zone = ZoneInfo(timezone)
    local_dates = {item.astimezone(zone).date() for item in resolved}
    if len(local_dates) != 1:
        raise ValueError("Parallel report sources require one local data_as_of date")
    local_date = next(iter(local_dates))
    return datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        tzinfo=zone,
    )


def _require_frozen_data_as_of(
    *,
    report_kind: FixedReportKindV3,
    frozen: datetime,
    source_values: tuple[datetime, ...],
    timezone: str,
) -> None:
    expected = _resolve_report_data_as_of(
        report_kind=report_kind,
        source_values=source_values,
        timezone=timezone,
    )
    if frozen != expected:
        raise ValueError("Report Snapshot v3 data_as_of mismatch")


def _require_unique(values: tuple[str, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"Report Snapshot v3 {label} values must be unique")
