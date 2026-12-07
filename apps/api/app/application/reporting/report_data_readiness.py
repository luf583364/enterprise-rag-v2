"""Bounded readiness contract for scheduled governed reports."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Literal, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import (
    DATA_PROFILE_ARTIFACT_SCHEMA_VERSIONS,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.analytics.source_binding import SOURCE_BINDING_V2_SCHEMA_VERSION
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1


class ReportDataBindingV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str
    actor_id: str | None = None
    department_ids: tuple[str, ...]
    source_id: str
    source_binding_version: str
    data_profile_version: str
    release_id: str
    authorization_revision: int
    data_profile_ref: VersionedArtifactRefV1
    source_binding_ref: VersionedArtifactRefV1
    release_ref: RuntimeLineageRefV1

    @field_validator("department_ids")
    @classmethod
    def _departments_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value:
            raise ValueError("department IDs must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _exact_artifacts_match_release(self) -> "ReportDataBindingV1":
        if self.data_profile_ref.artifact_schema_version not in (
            DATA_PROFILE_ARTIFACT_SCHEMA_VERSIONS
        ):
            raise ValueError("readiness requires an exact DataProfile ref")
        if self.source_binding_ref.artifact_schema_version != SOURCE_BINDING_V2_SCHEMA_VERSION:
            raise ValueError("readiness requires an exact SourceBinding ref")
        if self.release_ref.release_id != self.release_id:
            raise ValueError("readiness release ref differs from the data binding")
        if self.release_ref.runtime_data_profile_refs != (self.data_profile_ref,):
            raise ValueError("readiness DataProfile ref differs from the release closure")
        if self.release_ref.source_binding_versions != (self.source_binding_version,):
            raise ValueError("readiness SourceBinding version differs from the release closure")
        return self


class ReportDataReadinessRequestV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    binding: ReportDataBindingV1
    nominal_period: ReportingPeriodRequestV1
    timezone: str
    deadline_at: datetime
    checked_at: datetime
    attempt: int = Field(ge=1, le=5)

    @field_validator("deadline_at", "checked_at")
    @classmethod
    def _times_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("readiness timestamps must be timezone-aware")
        return value

    @field_validator("timezone")
    @classmethod
    def _timezone_is_registered(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("readiness timezone is invalid") from exc
        return value

    @model_validator(mode="after")
    def _deadline_is_future(self) -> "ReportDataReadinessRequestV1":
        if self.deadline_at <= self.checked_at:
            raise ValueError("readiness deadline must follow checked_at")
        return self


class ReportDataReadinessDecisionV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready", "not_ready", "failed"]
    binding: ReportDataBindingV1
    checked_at: datetime
    data_as_of: datetime | None = None
    reason_code: str | None = None

    @field_validator("checked_at", "data_as_of")
    @classmethod
    def _times_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("readiness timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _outcome_is_closed(self) -> "ReportDataReadinessDecisionV1":
        if self.status == "ready":
            if self.data_as_of is None or self.reason_code is not None:
                raise ValueError("ready decision requires only data_as_of")
        elif self.data_as_of is not None or self.reason_code is None:
            raise ValueError("unready decision requires only a reason code")
        return self


class ReportDataReadinessPort(Protocol):
    def check(self, request: ReportDataReadinessRequestV1) -> ReportDataReadinessDecisionV1: ...


def validate_readiness_decision(
    request: ReportDataReadinessRequestV1,
    decision: ReportDataReadinessDecisionV1,
) -> ReportDataReadinessDecisionV1:
    if decision.binding != request.binding:
        raise ValueError("readiness decision changed the governed data binding")
    if decision.checked_at < request.checked_at:
        raise ValueError("readiness decision predates its request")
    if decision.status == "ready" and decision.data_as_of > decision.checked_at:
        raise ValueError("data_as_of cannot be in the future")
    if decision.status == "ready":
        period_end_exclusive = datetime.combine(
            request.nominal_period.period_end + timedelta(days=1),
            time.min,
            tzinfo=ZoneInfo(request.timezone),
        )
        if decision.data_as_of < period_end_exclusive:
            raise ValueError("data_as_of does not cover the nominal period end")
    return decision


__all__ = [
    "ReportDataBindingV1",
    "ReportDataReadinessDecisionV1",
    "ReportDataReadinessPort",
    "ReportDataReadinessRequestV1",
    "validate_readiness_decision",
]
