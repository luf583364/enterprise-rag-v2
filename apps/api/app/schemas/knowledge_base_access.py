"""Strict HTTP projections for knowledge-base access administration."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.application.knowledge_base_access_admin_service import (
    KnowledgeBaseAccessControl,
)
from app.domain.knowledge_base.access_grants import (
    GrantCapability,
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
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
    capability: GrantCapability
    status: GrantStatus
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
            capability=value.capability,
            status=value.status,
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


class UpdateQueryGrantStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: GrantStatus
    expected_revision: int = Field(ge=0)
