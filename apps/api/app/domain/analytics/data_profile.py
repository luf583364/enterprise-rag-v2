"""Versioned, provider-neutral DataProfile artifacts for governed analytics.

The contracts describe observations about approved source bindings.  They do
not contain connection details, physical table names, SQL, or credentials.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_serializer, model_validator

from app.domain.agent_run.versioned_refs import (
    COMPOSITE_DATA_PROFILE_V1_SCHEMA_VERSION,
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION = SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION
COMPOSITE_DATA_PROFILE_SCHEMA_VERSION = COMPOSITE_DATA_PROFILE_V1_SCHEMA_VERSION
OR_EP_OPERATIONAL_PROFILE_FAMILY = "or-ep-operational.v1"
LF_VALIDATION_PROFILE_FAMILY = "lf-validation.v1"
LF_ACCEPTANCE_PROFILE_FAMILY = "lf-acceptance.v1"
SQLITE_VALIDATION_PROFILE_FAMILY = "sqlite-validation.v1"
CROSS_SOURCE_NOT_ATOMIC = "CROSS_SOURCE_NOT_ATOMIC"
LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE = "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE"


class LfPeriodCoverageV1(ContractModel):
    """Inclusive calendar months verified against the actor's published profile."""

    requested_first_month: date
    requested_last_month: date
    covered_first_month: date
    covered_last_month: date

    @model_validator(mode="after")
    def _outside_coverage(self):
        months = (
            self.requested_first_month,
            self.requested_last_month,
            self.covered_first_month,
            self.covered_last_month,
        )
        if any(month.day != 1 for month in months):
            raise ValueError("coverage bounds must be calendar months")
        if (
            self.requested_first_month > self.requested_last_month
            or self.covered_first_month > self.covered_last_month
        ):
            raise ValueError("coverage bounds must be ordered")
        if (
            self.covered_first_month <= self.requested_first_month
            and self.requested_last_month <= self.covered_last_month
        ):
            raise ValueError("requested period falls inside coverage")
        return self


class OptionalLfPeriodCoverage(ContractModel):
    period_coverage: LfPeriodCoverageV1 | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_coverage(self, handler):
        # Existing sealed results/statuses must keep their original canonical hashes.
        fields = handler(self)
        if self.period_coverage is None:
            fields.pop("period_coverage", None)
        return fields


Sha256 = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{64}$"),
]
ProfileFamily = Literal[
    "or-ep-operational.v1",
    "lf-validation.v1",
    "lf-acceptance.v1",
    "sqlite-validation.v1",
]
SourceSystem = Literal[
    "or-sales-operational",
    "ep-logistics-operational",
    "lf-sales-validation",
    "lf-logistics-validation",
    "sales_lf_2024_2025",
    "logistics_lf_2024_2025",
    "sqlite-validation",
]


def _require_aware(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value


class DateRangeObservationV1(ContractModel):
    """Observed range for one governed semantic time role."""

    time_role_id: ContractId
    range_start: datetime
    range_end: datetime
    non_null_row_count: int = Field(ge=0)

    @field_validator("range_start", "range_end")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _require_aware(value, "date range timestamp")

    @model_validator(mode="after")
    def _range_is_ordered(self) -> "DateRangeObservationV1":
        if self.range_end < self.range_start:
            raise ValueError("date range end cannot precede start")
        return self


class KeyUniquenessObservationV1(ContractModel):
    """Observed key quality; an observation is not a permanent source promise."""

    semantic_key_id: ContractId
    observed_row_count: int = Field(ge=0)
    distinct_key_count: int = Field(ge=0)
    null_key_count: int = Field(ge=0)
    duplicate_key_count: int = Field(ge=0)
    is_unique: bool
    is_non_null: bool

    @model_validator(mode="after")
    def _counts_and_claims_agree(self) -> "KeyUniquenessObservationV1":
        if self.distinct_key_count > self.observed_row_count:
            raise ValueError("distinct key count cannot exceed observed rows")
        if self.null_key_count > self.observed_row_count:
            raise ValueError("null key count cannot exceed observed rows")
        if self.is_unique and self.duplicate_key_count != 0:
            raise ValueError("unique key observation cannot report duplicates")
        if self.is_non_null and self.null_key_count != 0:
            raise ValueError("non-null key observation cannot report null keys")
        return self


class DataQualityObservationV1(ContractModel):
    """One numeric, source-observed quality signal retained without float loss."""

    quality_metric_id: ContractId
    value: Decimal
    unit: Literal["count", "ratio"]
    status: Literal["pass", "warning", "fail", "unconfirmed"]
    limitation_code: NonEmptyStr | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _reject_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("data quality Decimal values must not use float")
        return value

    @field_validator("value")
    @classmethod
    def _value_is_finite_and_bounded(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError("data quality value must be finite and non-negative")
        return value

    @model_validator(mode="after")
    def _limitation_matches_status(self) -> "DataQualityObservationV1":
        limited = self.status in {"warning", "fail", "unconfirmed"}
        if limited != (self.limitation_code is not None):
            raise ValueError("non-pass quality status requires exactly one limitation code")
        if self.unit == "ratio" and self.value > 1:
            raise ValueError("quality ratio cannot exceed one")
        return self


class _SingleSourceDataProfilePayloadV1(ContractModel):
    profile_id: ContractId
    revision: int = Field(ge=1)
    profile_version: NonEmptyStr
    profile_family: ProfileFamily
    source_system: SourceSystem
    source_role: Literal["sales", "logistics", "compatibility"]
    source_binding_version: NonEmptyStr
    schema_fingerprint: Sha256
    content_fingerprint: Sha256
    source_observed_at: datetime
    data_as_of: datetime
    row_count: int = Field(ge=0)
    date_ranges: tuple[DateRangeObservationV1, ...] = Field(min_length=1)
    key_uniqueness: tuple[KeyUniquenessObservationV1, ...] = Field(min_length=1)
    data_quality: tuple[DataQualityObservationV1, ...] = Field(min_length=1)
    limitations: tuple[NonEmptyStr, ...]

    @field_validator("source_observed_at", "data_as_of")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _require_aware(value, "source observation timestamp")

    @model_validator(mode="after")
    def _profile_is_closed(self) -> "_SingleSourceDataProfilePayloadV1":
        expected_family_and_role = {
            "or-sales-operational": (OR_EP_OPERATIONAL_PROFILE_FAMILY, "sales"),
            "ep-logistics-operational": (OR_EP_OPERATIONAL_PROFILE_FAMILY, "logistics"),
            "lf-sales-validation": (LF_VALIDATION_PROFILE_FAMILY, "sales"),
            "lf-logistics-validation": (LF_VALIDATION_PROFILE_FAMILY, "logistics"),
            "sales_lf_2024_2025": (LF_ACCEPTANCE_PROFILE_FAMILY, "sales"),
            "logistics_lf_2024_2025": (LF_ACCEPTANCE_PROFILE_FAMILY, "logistics"),
            "sqlite-validation": (SQLITE_VALIDATION_PROFILE_FAMILY, "compatibility"),
        }[self.source_system]
        if (self.profile_family, self.source_role) != expected_family_and_role:
            raise ValueError("source system, profile family, and source role must agree")
        if self.data_as_of > self.source_observed_at:
            raise ValueError("data_as_of cannot follow source observation time")
        if any(item.non_null_row_count > self.row_count for item in self.date_ranges):
            raise ValueError("date range row count cannot exceed profile row count")
        if any(item.observed_row_count != self.row_count for item in self.key_uniqueness):
            raise ValueError("key observations must cover the complete profile row count")
        if len({item.time_role_id for item in self.date_ranges}) != len(self.date_ranges):
            raise ValueError("date range time roles must be unique")
        if len({item.semantic_key_id for item in self.key_uniqueness}) != len(self.key_uniqueness):
            raise ValueError("semantic key observations must be unique")
        if len({item.quality_metric_id for item in self.data_quality}) != len(self.data_quality):
            raise ValueError("data quality metric ids must be unique")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("profile limitations must be unique")
        quality_limitations = {
            item.limitation_code for item in self.data_quality if item.limitation_code is not None
        }
        if not quality_limitations <= set(self.limitations):
            raise ValueError("quality limitations must be declared by the profile")
        return self


class SingleSourceDataProfileV1(_SingleSourceDataProfilePayloadV1):
    """Self-verifying artifact for one source observation."""

    schema_version: Literal[SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION] = (
        SINGLE_SOURCE_DATA_PROFILE_SCHEMA_VERSION
    )
    content_hash: Sha256

    @classmethod
    def create(cls, **values: object) -> "SingleSourceDataProfileV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _SingleSourceDataProfilePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SingleSourceDataProfileV1":
        payload = _SingleSourceDataProfilePayloadV1(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("single-source DataProfile content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.profile_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _CompositeDataProfilePayloadV1(ContractModel):
    profile_id: ContractId
    revision: int = Field(ge=1)
    profile_version: NonEmptyStr
    profile_family: ProfileFamily
    composite_kind: Literal["or-ep-operational"] = "or-ep-operational"
    members: tuple[SingleSourceDataProfileV1, SingleSourceDataProfileV1]
    atomic_snapshot: Literal[False] = False
    limitations: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _composite_is_closed(self) -> "_CompositeDataProfilePayloadV1":
        families = {member.profile_family for member in self.members}
        if families != {self.profile_family}:
            raise ValueError("composite members must belong to exactly one profile family")
        if self.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY:
            raise ValueError("OR+EP composite requires the operational profile family")
        if {member.source_system for member in self.members} != {
            "or-sales-operational",
            "ep-logistics-operational",
        }:
            raise ValueError("OR+EP composite requires exactly one OR and one EP source profile")
        if len({member.profile_id for member in self.members}) != len(self.members):
            raise ValueError("composite member profile ids must be unique")
        if CROSS_SOURCE_NOT_ATOMIC not in self.limitations:
            raise ValueError("cross-source composite must declare non-atomic snapshot limitation")
        if len(self.limitations) != len(set(self.limitations)):
            raise ValueError("composite limitations must be unique")
        return self


class CompositeDataProfileV1(_CompositeDataProfilePayloadV1):
    """Explicit OR+EP profile; member observations are never merged into one timestamp."""

    schema_version: Literal[COMPOSITE_DATA_PROFILE_SCHEMA_VERSION] = (
        COMPOSITE_DATA_PROFILE_SCHEMA_VERSION
    )
    content_hash: Sha256

    @classmethod
    def create(cls, **values: object) -> "CompositeDataProfileV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _CompositeDataProfilePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "CompositeDataProfileV1":
        payload = _CompositeDataProfilePayloadV1(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("composite DataProfile content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.profile_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )
