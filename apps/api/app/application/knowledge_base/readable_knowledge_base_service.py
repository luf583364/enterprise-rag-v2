"""Read-only catalog of runtime-authorized, active knowledge-base releases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotSource,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.resource_authorization_runtime_service import RuntimeAuthorizationMode
from app.domain.authorization.capabilities import PLATFORM_MANAGEMENT_CAPABILITY
from app.domain.identity.models import UserStatus
from app.domain.identity.ports import ResourceAuthorizationStorePort
from app.domain.identity.resource_authorization import ResourceGrantSourceKind
from app.domain.knowledge_base.eligibility import includes_deleted_documents
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

GrantSourceLabel = Literal["organization", "department", "direct_user"]
CatalogVisibility = Literal["granted", "platform_manager"]

_OMIT_UNAVAILABLE_CODES = frozenset(
    {
        "KNOWLEDGE_BASE_SNAPSHOT_KB_UNAVAILABLE",
        "KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN",
        "KNOWLEDGE_BASE_SNAPSHOT_RELEASE_NOT_READY",
    }
)


class ReadableKnowledgeBaseForbidden(PermissionError):
    pass


class ReadableKnowledgeBaseUnavailable(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ReadableKnowledgeBase:
    kb_id: str
    name: str
    description: str
    business_domains: tuple[str, ...]
    entity_types: tuple[str, ...]
    active_release_id: str
    release_ready_at: datetime
    published_document_count: int
    grant_sources: tuple[GrantSourceLabel, ...]


@dataclass(frozen=True, slots=True)
class ReadableKnowledgeBaseCatalog:
    actor_id: str
    authorization_revision: int
    evaluated_at: datetime
    authorization_revalidate_at: datetime | None
    catalog_visibility: CatalogVisibility
    knowledge_bases: tuple[ReadableKnowledgeBase, ...]
    unavailable_count: int


class ReadableKnowledgeBaseService:
    """Intersect runtime-effective QUERY scope, capabilities, and Active Releases."""

    def __init__(
        self,
        *,
        resource_authorization: ResourceAuthorizationStorePort,
        availability: AuthorizedKnowledgeBaseSnapshotSource,
        authorization_mode: RuntimeAuthorizationMode,
        platform_manager_all_published: bool = False,
        clock=None,
    ) -> None:
        if authorization_mode not in {"legacy", "shadow", "enforce"}:
            raise ValueError("invalid_resource_authorization_runtime_mode")
        self._resource_authorization = resource_authorization
        self._availability = availability
        self._authorization_mode = authorization_mode
        self._platform_manager_all_published = platform_manager_all_published
        self._clock = clock or (lambda: datetime.now(UTC))

    def list_accessible(
        self,
        *,
        actor: AuthorizationContext,
    ) -> ReadableKnowledgeBaseCatalog:
        self._require_reader(actor)
        evaluated_at = self._clock()
        platform_manager_catalog = self._platform_manager_all_published and actor.has_capability(
            PLATFORM_MANAGEMENT_CAPABILITY
        )
        if platform_manager_catalog:
            try:
                effective_knowledge_base_ids = self._availability.list_published_release_ids()
            except KnowledgeBaseSnapshotError as exc:
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_SNAPSHOT_UNAVAILABLE"
                ) from exc
            except Exception as exc:
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_SNAPSHOT_UNAVAILABLE"
                ) from exc
            authorization_revision = actor.authorization_revision
            authorization_revalidate_at = None
            source_labels: dict[str, tuple[GrantSourceLabel, ...]] = {}
        else:
            try:
                if self._authorization_mode == "enforce":
                    authorization = self._resource_authorization.resolve(
                        actor_id=actor.actor_id,
                        evaluated_at=evaluated_at,
                    )
                    effective_knowledge_base_ids = authorization.knowledge_base_ids()
                else:
                    comparison = self._resource_authorization.compare_v1_and_v2(
                        actor_id=actor.actor_id,
                        evaluated_at=evaluated_at,
                    )
                    authorization = comparison.v2
                    effective_knowledge_base_ids = comparison.v1_knowledge_base_ids
            except Exception as exc:
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_AUTHORIZATION_UNAVAILABLE"
                ) from exc
            if (
                authorization.actor_id != actor.actor_id
                or authorization.authorization_revision != actor.authorization_revision
            ):
                raise ReadableKnowledgeBaseUnavailable("KNOWLEDGE_BASE_READ_AUTHORIZATION_STALE")

            source_labels = {
                resource.resource_id: tuple(
                    sorted({_source_label(source.source_kind) for source in resource.sources})
                )
                for resource in authorization.authorized_resources
                if resource.resource_id in authorization.knowledge_base_ids()
            }
            authorization_revision = authorization.authorization_revision
            authorization_revalidate_at = (
                authorization.authorization_revalidate_at
                if self._authorization_mode == "enforce"
                else None
            )
        visible: list[ReadableKnowledgeBase] = []
        unavailable_count = 0
        for kb_id in effective_knowledge_base_ids:
            try:
                records = self._availability.read_authorized_release_records((kb_id,))
            except KnowledgeBaseSnapshotError as exc:
                if exc.code in _OMIT_UNAVAILABLE_CODES:
                    unavailable_count += 1
                    continue
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_SNAPSHOT_UNAVAILABLE"
                ) from exc
            except Exception as exc:
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_SNAPSHOT_UNAVAILABLE"
                ) from exc
            if len(records) != 1 or records[0].knowledge_base.kb_id != kb_id:
                raise ReadableKnowledgeBaseUnavailable(
                    "KNOWLEDGE_BASE_READ_SNAPSHOT_SCOPE_MISMATCH"
                )
            record = records[0]
            if record.release.ready_at is None or includes_deleted_documents(
                record.tombstoned_manifest_documents
            ):
                unavailable_count += 1
                continue
            visible.append(
                ReadableKnowledgeBase(
                    kb_id=kb_id,
                    name=record.profile_version.name or record.knowledge_base.name,
                    description=record.profile_version.description,
                    business_domains=record.profile_version.business_domains,
                    entity_types=record.profile_version.entity_types,
                    active_release_id=record.release.release_id,
                    release_ready_at=record.release.ready_at,
                    published_document_count=sum(
                        1 for item in record.content_version.manifest if item.enabled
                    ),
                    grant_sources=source_labels.get(kb_id, ()),
                )
            )

        return ReadableKnowledgeBaseCatalog(
            actor_id=actor.actor_id,
            authorization_revision=authorization_revision,
            evaluated_at=evaluated_at,
            authorization_revalidate_at=authorization_revalidate_at,
            catalog_visibility=("platform_manager" if platform_manager_catalog else "granted"),
            knowledge_bases=tuple(visible),
            unavailable_count=unavailable_count,
        )

    @staticmethod
    def _require_reader(actor: AuthorizationContext) -> None:
        if (
            actor.credential_kind != "auth_session"
            or actor.user_status is not UserStatus.ACTIVE
            or not actor.has_capability("knowledge.kb.read")
            or not actor.has_capability("knowledge.query.execute")
        ):
            raise ReadableKnowledgeBaseForbidden("read/query capability required")


def _source_label(source_kind: ResourceGrantSourceKind) -> GrantSourceLabel:
    if source_kind is ResourceGrantSourceKind.ORGANIZATION_GRANT:
        return "organization"
    if source_kind is ResourceGrantSourceKind.DIRECT_USER_GRANT:
        return "direct_user"
    return "department"
