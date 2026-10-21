"""Resource Authorization V2 contracts.

Batch 4 used these types for administration diagnostics. Batch 5 may consume
them only through the explicit runtime-mode boundary that builds ScopeGrant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType


class ResourceGrantSourceKind(str, Enum):
    ORGANIZATION_GRANT = "ORGANIZATION_GRANT"
    DEPARTMENT_GRANT = "DEPARTMENT_GRANT"
    DIRECT_USER_GRANT = "DIRECT_USER_GRANT"
    SUPER_ADMIN_ROLE = "SUPER_ADMIN_ROLE"


class ResourceAuthorizationDifferenceKind(str, Enum):
    SAME = "SAME"
    V2_ONLY = "V2_ONLY"
    LEGACY_ONLY = "LEGACY_ONLY"


@dataclass(frozen=True, slots=True)
class ResourceGrantSource:
    source_kind: ResourceGrantSourceKind
    grant_id: str
    subject_type: str
    subject_id: str
    membership_id: str | None = None
    membership_type: str | None = None


@dataclass(frozen=True, slots=True)
class AuthorizedResource:
    resource_type: ResourceType
    resource_id: str
    actions: tuple[GrantCapability, ...]
    sources: tuple[ResourceGrantSource, ...]


@dataclass(frozen=True, slots=True)
class ResourceAuthorizationResult:
    actor_id: str
    authorization_revision: int
    authorized_resources: tuple[AuthorizedResource, ...]
    evaluated_at: datetime
    authorization_revalidate_at: datetime | None = None

    def knowledge_base_ids(self) -> tuple[str, ...]:
        return tuple(
            resource.resource_id
            for resource in self.authorized_resources
            if resource.resource_type is ResourceType.KNOWLEDGE_BASE
            and GrantCapability.QUERY in resource.actions
        )

    def database_source_ids(self) -> tuple[str, ...]:
        return tuple(
            resource.resource_id
            for resource in self.authorized_resources
            if resource.resource_type is ResourceType.DATABASE_SOURCE
            and GrantCapability.QUERY in resource.actions
        )

    def data_query_rule_ids(self) -> tuple[str, ...]:
        return tuple(
            resource.resource_id
            for resource in self.authorized_resources
            if resource.resource_type is ResourceType.DATA_QUERY_RULE
            and GrantCapability.QUERY in resource.actions
        )


@dataclass(frozen=True, slots=True)
class ResourceAuthorizationDifference:
    resource_id: str
    kind: ResourceAuthorizationDifferenceKind
    v2_sources: tuple[ResourceGrantSource, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class ResourceAuthorizationComparison:
    actor_id: str
    v1_knowledge_base_ids: tuple[str, ...]
    v2: ResourceAuthorizationResult
    differences: tuple[ResourceAuthorizationDifference, ...]


@dataclass(frozen=True, slots=True)
class ResourceAuthorizationPreview:
    subject_type: str
    subject_id: str
    knowledge_base_id: str
    current_v2_authorized: bool | None
    proposed_v2_authorized: bool | None
    affected_users: dict[str, int]
    authorization_revision: int
    evaluated_at: datetime


def allows_query_with_capability(
    result: ResourceAuthorizationResult,
    *,
    kb_id: str,
    has_knowledge_query_execute: bool,
) -> bool:
    """Explicitly compose functional capability with a V2 resource action.

    This helper is diagnostic only in Batch 4. Runtime ScopeGrant keeps V1.
    """

    return bool(has_knowledge_query_execute and kb_id in result.knowledge_base_ids())
