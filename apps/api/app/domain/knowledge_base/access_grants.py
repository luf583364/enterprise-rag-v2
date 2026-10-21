"""P0 knowledge-base governance and query-grant contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class GrantSubjectType(str, Enum):
    DEPARTMENT = "DEPARTMENT"
    ORGANIZATION = "ORGANIZATION"
    USER = "USER"


class GrantCapability(str, Enum):
    """Compatibility column name for the first Resource Authorization action."""

    QUERY = "QUERY"


class ResourceType(str, Enum):
    KNOWLEDGE_BASE = "KNOWLEDGE_BASE"
    DATABASE_SOURCE = "DATABASE_SOURCE"
    DATA_QUERY_RULE = "DATA_QUERY_RULE"


class GrantStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    REVOKED = "REVOKED"


@dataclass(frozen=True, slots=True)
class KnowledgeBaseAccessGrant:
    grant_id: str
    subject_type: GrantSubjectType
    subject_id: str
    knowledge_base_id: str | None
    capability: GrantCapability
    status: GrantStatus
    revision: int
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str
    resource_type: ResourceType = ResourceType.KNOWLEDGE_BASE
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    grant_reason: str | None = None
    revoked_at: datetime | None = None
    revoked_by: str | None = None
    database_source_id: str | None = None
    query_rule_id: str | None = None

    @property
    def resource_id(self) -> str:
        value = (
            self.knowledge_base_id
            if self.resource_type is ResourceType.KNOWLEDGE_BASE
            else self.database_source_id
            if self.resource_type is ResourceType.DATABASE_SOURCE
            else self.query_rule_id
        )
        if not value:
            raise ValueError("resource_id_required")
        return value

    @property
    def action(self) -> GrantCapability:
        """V2 terminology without changing the V1 database/API compatibility field."""

        return self.capability


class KnowledgeBaseGovernanceError(ValueError):
    """Typed, safe persistence-boundary failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class KnowledgeBaseNotFoundError(KnowledgeBaseGovernanceError):
    def __init__(self) -> None:
        super().__init__("knowledge_base_not_found")


class KnowledgeBaseGovernanceRevisionConflictError(KnowledgeBaseGovernanceError):
    def __init__(self) -> None:
        super().__init__("knowledge_base_governance_revision_conflict")


class KnowledgeBaseGovernanceValidationError(KnowledgeBaseGovernanceError):
    pass


class KnowledgeBaseGrantNotFoundError(KnowledgeBaseGovernanceError):
    def __init__(self) -> None:
        super().__init__("knowledge_base_grant_not_found")


class KnowledgeBaseGrantRevisionConflictError(KnowledgeBaseGovernanceError):
    def __init__(self) -> None:
        super().__init__("knowledge_base_grant_revision_conflict")


class KnowledgeBaseGrantSubjectError(KnowledgeBaseGovernanceError):
    def __init__(self) -> None:
        super().__init__("knowledge_base_grant_subject_invalid")
