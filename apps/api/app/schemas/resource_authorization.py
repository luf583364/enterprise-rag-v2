"""Strict server-owned HTTP projections for Resource Authorization V2 shadow data."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.domain.identity.resource_authorization import (
    ResourceAuthorizationComparison,
    ResourceAuthorizationDifference,
    ResourceAuthorizationResult,
    ResourceGrantSource,
)
from app.domain.authorization.access_review import (
    AccessReviewFinding,
    AccessReviewReport,
    CutoverReadiness,
)
from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType


class ResourceGrantSourceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    source_kind: str
    grant_id: str
    subject_type: str
    subject_id: str
    membership_id: str | None
    membership_type: str | None

    @classmethod
    def from_domain(cls, source: ResourceGrantSource) -> "ResourceGrantSourceResponse":
        return cls(
            source_kind=source.source_kind,
            grant_id=source.grant_id,
            subject_type=source.subject_type,
            subject_id=source.subject_id,
            membership_id=source.membership_id,
            membership_type=source.membership_type,
        )


class AuthorizedResourceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    resource_type: ResourceType
    resource_id: str
    actions: tuple[GrantCapability, ...]
    sources: tuple[ResourceGrantSourceResponse, ...]


class ResourceAuthorizationResultResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    actor_id: str
    authorization_revision: int
    authorized_resources: tuple[AuthorizedResourceResponse, ...]
    evaluated_at: datetime

    @classmethod
    def from_domain(
        cls, value: ResourceAuthorizationResult
    ) -> "ResourceAuthorizationResultResponse":
        return cls(
            actor_id=value.actor_id,
            authorization_revision=value.authorization_revision,
            authorized_resources=tuple(
                AuthorizedResourceResponse(
                    resource_type=resource.resource_type,
                    resource_id=resource.resource_id,
                    actions=resource.actions,
                    sources=tuple(
                        ResourceGrantSourceResponse.from_domain(source)
                        for source in resource.sources
                    ),
                )
                for resource in value.authorized_resources
            ),
            evaluated_at=value.evaluated_at,
        )


class ResourceAuthorizationDifferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    resource_id: str
    kind: str
    v2_sources: tuple[ResourceGrantSourceResponse, ...]
    reason: str

    @classmethod
    def from_domain(
        cls, value: ResourceAuthorizationDifference
    ) -> "ResourceAuthorizationDifferenceResponse":
        return cls(
            resource_id=value.resource_id,
            kind=value.kind,
            v2_sources=tuple(
                ResourceGrantSourceResponse.from_domain(source) for source in value.v2_sources
            ),
            reason=value.reason,
        )


class ResourceAuthorizationComparisonResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor_id: str
    v1_knowledge_base_ids: tuple[str, ...]
    v2: ResourceAuthorizationResultResponse
    differences: tuple[ResourceAuthorizationDifferenceResponse, ...]

    @classmethod
    def from_domain(
        cls, value: ResourceAuthorizationComparison
    ) -> "ResourceAuthorizationComparisonResponse":
        return cls(
            actor_id=value.actor_id,
            v1_knowledge_base_ids=value.v1_knowledge_base_ids,
            v2=ResourceAuthorizationResultResponse.from_domain(value.v2),
            differences=tuple(
                ResourceAuthorizationDifferenceResponse.from_domain(item)
                for item in value.differences
            ),
        )


class AccessReviewFindingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    code: str
    severity: str
    category: str
    subject_id: str | None
    resource_id: str | None
    summary: str
    evidence: tuple[str, ...]
    recommended_action: str

    @classmethod
    def from_domain(cls, value: AccessReviewFinding) -> "AccessReviewFindingResponse":
        return cls(
            code=value.code,
            severity=value.severity.value,
            category=value.category.value,
            subject_id=value.subject_id,
            resource_id=value.resource_id,
            summary=value.summary,
            evidence=value.evidence,
            recommended_action=value.recommended_action,
        )


class AccessReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluated_at: datetime
    evaluated_revision: int
    summary: dict[str, int]
    findings: tuple[AccessReviewFindingResponse, ...]

    @classmethod
    def from_domain(cls, value: AccessReviewReport) -> "AccessReviewResponse":
        return cls(
            evaluated_at=value.evaluated_at,
            evaluated_revision=value.evaluated_revision,
            summary={
                severity: sum(item.severity.value == severity for item in value.findings)
                for severity in ("BLOCKER", "HIGH", "WARNING", "INFO")
            },
            findings=tuple(
                AccessReviewFindingResponse.from_domain(item) for item in value.findings
            ),
        )


class CutoverReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    runtime_mode: str
    evaluated_at: datetime
    evaluated_revision: int
    blocker_codes: tuple[str, ...]
    high_impact_count: int
    unexpected_count: int

    @classmethod
    def from_domain(cls, value: CutoverReadiness) -> "CutoverReadinessResponse":
        return cls(
            status=value.status,
            runtime_mode=value.runtime_mode,
            evaluated_at=value.evaluated_at,
            evaluated_revision=value.evaluated_revision,
            blocker_codes=value.blocker_codes,
            high_impact_count=value.high_impact_count,
            unexpected_count=value.unexpected_count,
        )
