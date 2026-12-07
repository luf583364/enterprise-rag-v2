"""Strict HTTP projections for knowledge-base access administration."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.access.knowledge_base_access_admin_service import (
    KnowledgeBaseAccessControl,
)
from app.domain.knowledge_base.access_grants import (
    GrantCapability,
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
    ResourceType,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)


class KnowledgeBaseGovernanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    kb_id: str
    name: str
    owner_department_id: str | None
    classification_status: KnowledgeBaseClassificationStatus
    governance_revision: int

    @classmethod
    def from_domain(cls, value: KnowledgeBase) -> "KnowledgeBaseGovernanceResponse":
        return cls(
            kb_id=value.kb_id,
            name=value.name,
            owner_department_id=value.owner_department_id,
            classification_status=value.classification_status,
            governance_revision=value.governance_revision,
        )


class QueryGrantResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    grant_id: str
    subject_type: GrantSubjectType
    subject_id: str
    knowledge_base_id: str
    resource_type: ResourceType
    capability: GrantCapability
    status: GrantStatus
    valid_from: datetime | None
    valid_until: datetime | None
    grant_reason: str | None
    revoked_at: datetime | None
    revoked_by: str | None
    revision: int
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str

    @classmethod
    def from_domain(cls, value: KnowledgeBaseAccessGrant) -> "QueryGrantResponse":
        return cls(
            grant_id=value.grant_id,
            subject_type=value.subject_type,
            subject_id=value.subject_id,
            knowledge_base_id=value.knowledge_base_id,
            resource_type=value.resource_type,
            capability=value.capability,
            status=value.status,
            valid_from=value.valid_from,
            valid_until=value.valid_until,
            grant_reason=value.grant_reason,
            revoked_at=value.revoked_at,
            revoked_by=value.revoked_by,
            revision=value.revision,
            created_at=value.created_at,
            created_by=value.created_by,
            updated_at=value.updated_at,
            updated_by=value.updated_by,
        )


class KnowledgeBaseAccessControlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    knowledge_base: KnowledgeBaseGovernanceResponse
    grants: tuple[QueryGrantResponse, ...]

    @classmethod
    def from_domain(cls, value: KnowledgeBaseAccessControl) -> "KnowledgeBaseAccessControlResponse":
        return cls(
            knowledge_base=KnowledgeBaseGovernanceResponse.from_domain(value.knowledge_base),
            grants=tuple(QueryGrantResponse.from_domain(item) for item in value.grants),
        )


class UpdateKnowledgeBaseGovernanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_department_id: str | None = Field(default=None, max_length=64)
    classification_status: KnowledgeBaseClassificationStatus
    expected_revision: int = Field(ge=0)


class UpsertQueryGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: GrantStatus
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    grant_reason: str | None = Field(default=None, min_length=3, max_length=256)


class UpsertUserQueryGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid_from: datetime | None = None
    valid_until: datetime
    grant_reason: str = Field(min_length=3, max_length=256)

    @model_validator(mode="after")
    def _window(self) -> "UpsertUserQueryGrantRequest":
        if self.valid_from is not None and self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be later than valid_from")
        return self


class UpdateQueryGrantStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: GrantStatus
    expected_revision: int = Field(ge=0)


class ResourceAuthorizationPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: GrantSubjectType
    subject_id: str = Field(min_length=1, max_length=64)
    knowledge_base_id: str = Field(min_length=1, max_length=64)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    grant_reason: str = Field(min_length=3, max_length=256)


class ResourceAuthorizationPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    mutation: bool = False
    subject_type: GrantSubjectType
    subject_id: str
    knowledge_base_id: str
    action: GrantCapability = GrantCapability.QUERY
    current_v2_authorized: bool | None
    proposed_v2_authorized: bool | None
    affected_users: dict[str, int]
    authorization_revision: int
    evaluated_at: datetime
