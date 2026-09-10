"""Immutable standard-report definition revisions."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.reporting.request_plan_v1 import (
    REPORT_PROFILE_V1_SCHEMA_VERSION,
    ReportFamilyIdV1,
)

STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION = "standard-report-definition.v1"
REPORT_TEMPLATE_V1_SCHEMA_VERSION = "report-template.v1"

DefinitionStatusV1 = Literal["draft", "published", "retired"]
ReportGranularityV1 = Literal["day", "week", "month"]


class StandardReportDefinitionRefV1(VersionedArtifactRefV1):
    artifact_schema_version: Literal[STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION] = (
        STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION
    )


class StandardReportDefinitionV1(ContractModel):
    """One immutable definition revision; only published revisions are schedulable."""

    schema_version: Literal[STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION] = (
        STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION
    )
    definition_id: ContractId
    revision: int = Field(default=1, ge=1)
    organization_id: ContractId
    display_name: NonEmptyStr
    report_family_id: ReportFamilyIdV1
    granularity: ReportGranularityV1 = "day"
    report_profile_ref: VersionedArtifactRefV1
    template_ref: VersionedArtifactRefV1
    template_version: NonEmptyStr | None = None
    status: DefinitionStatusV1
    locale: NonEmptyStr = Field(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
    timezone: NonEmptyStr
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    created_by_actor_id: ContractId
    created_at: datetime
    published_at: datetime | None = None
    retired_at: datetime | None = None
    supersedes: StandardReportDefinitionRefV1 | None = None

    @field_validator("timezone")
    @classmethod
    def _timezone_is_registered(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("report definition timezone is invalid") from exc
        return value

    @field_validator("created_at", "published_at", "retired_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("report definition timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _definition_revision_is_closed(self) -> "StandardReportDefinitionV1":
        if self.report_profile_ref.artifact_schema_version != REPORT_PROFILE_V1_SCHEMA_VERSION:
            raise ValueError("definition requires a governed report profile")
        if self.template_ref.artifact_schema_version != REPORT_TEMPLATE_V1_SCHEMA_VERSION:
            raise ValueError("definition requires a versioned report template")
        if self.revision == 1 and self.supersedes is not None:
            raise ValueError("first definition revision cannot supersede another revision")
        if self.revision > 1 and (
            self.supersedes is None
            or self.supersedes.artifact_id != self.definition_id
            or self.supersedes.revision != self.revision - 1
        ):
            raise ValueError("definition revision must supersede its immediate predecessor")
        if self.status == "draft":
            if self.published_at is not None or self.retired_at is not None:
                raise ValueError("draft definition cannot carry publication timestamps")
        elif self.status == "published":
            if self.published_at is None or self.retired_at is not None:
                raise ValueError("published definition requires only published_at")
        elif (
            self.published_at is None
            or self.retired_at is None
            or self.retired_at < self.published_at
        ):
            raise ValueError("retired definition requires ordered publication timestamps")
        return self

    @property
    def is_schedulable(self) -> bool:
        return self.status == "published"

    def to_ref(self) -> StandardReportDefinitionRefV1:
        return StandardReportDefinitionRefV1(
            artifact_id=self.definition_id,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


__all__ = [
    "REPORT_TEMPLATE_V1_SCHEMA_VERSION",
    "STANDARD_REPORT_DEFINITION_V1_SCHEMA_VERSION",
    "DefinitionStatusV1",
    "ReportGranularityV1",
    "StandardReportDefinitionRefV1",
    "StandardReportDefinitionV1",
]
