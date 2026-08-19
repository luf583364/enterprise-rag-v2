"""P0 knowledge-base governance and query-grant contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class GrantSubjectType(str, Enum):
    DEPARTMENT = "DEPARTMENT"
    ORGANIZATION = "ORGANIZATION"


class GrantCapability(str, Enum):
    QUERY = "QUERY"


class GrantStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


@dataclass(frozen=True, slots=True)
class KnowledgeBaseAccessGrant:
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
