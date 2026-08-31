from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.application.effective_capability_service import AuthorizationContext
from app.application.readable_knowledge_base_service import (
    ReadableKnowledgeBaseForbidden,
    ReadableKnowledgeBaseService,
    ReadableKnowledgeBaseUnavailable,
)
from app.domain.identity.models import UserStatus
from app.domain.identity.resource_authorization import (
    AuthorizedResource,
    ResourceAuthorizationResult,
    ResourceGrantSource,
    ResourceGrantSourceKind,
)
from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

NOW = datetime(2026, 8, 29, 9, 0, tzinfo=UTC)


def _actor(*capabilities: str, revision: int = 7) -> AuthorizationContext:
    return AuthorizationContext(
        actor_id="user-1",
        actor_username="viewer",
        user_status=UserStatus.ACTIVE,
        role_keys=("viewer",),
        capability_keys=frozenset(capabilities),
        authorization_revision=revision,
    )


def _authorization(
    *,
    revision: int = 7,
    resources: tuple[AuthorizedResource, ...] = (),
) -> ResourceAuthorizationResult:
    return ResourceAuthorizationResult(
        actor_id="user-1",
        authorization_revision=revision,
        authorized_resources=resources,
        evaluated_at=NOW,
    )


def _resource(kb_id: str = "kb-1") -> AuthorizedResource:
    return AuthorizedResource(
        resource_type=ResourceType.KNOWLEDGE_BASE,
        resource_id=kb_id,
        actions=(GrantCapability.QUERY,),
        sources=(
            ResourceGrantSource(
                source_kind=ResourceGrantSourceKind.DEPARTMENT_GRANT,
                grant_id="grant-1",
                subject_type="DEPARTMENT",
                subject_id="department-1",
                membership_id="membership-1",
                membership_type="PRIMARY",
            ),
        ),
    )


class _AuthorizationStore:
    def __init__(self, result: ResourceAuthorizationResult) -> None:
        self.result = result
        self.calls: list[tuple[str, datetime | None]] = []

    def resolve(self, *, actor_id: str, evaluated_at: datetime | None = None):
        self.calls.append((actor_id, evaluated_at))
        return self.result


class _Availability:
    def __init__(self, records=(), error: Exception | None = None) -> None:
        self.records = records
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    def read_authorized_release_records(self, knowledge_base_ids: tuple[str, ...]):
        self.calls.append(knowledge_base_ids)
        if self.error is not None:
            raise self.error
        return self.records


def _record(kb_id: str = "kb-1"):
    return SimpleNamespace(
        knowledge_base=SimpleNamespace(kb_id=kb_id, name="Fallback name"),
        release=SimpleNamespace(release_id="release-1", ready_at=NOW),
        profile_version=SimpleNamespace(
            name="聚丙烯质量知识库",
            description="已发布的质检标准与市场资料。",
            business_domains=("聚丙烯", "质量管理"),
            entity_types=("牌号", "检验标准"),
        ),
        content_version=SimpleNamespace(
            manifest=(
                SimpleNamespace(enabled=True),
                SimpleNamespace(enabled=False),
                SimpleNamespace(enabled=True),
            )
        ),
    )


def _service(result: ResourceAuthorizationResult, availability: _Availability):
    return ReadableKnowledgeBaseService(
        resource_authorization=_AuthorizationStore(result),
        availability=availability,
        clock=lambda: NOW,
    )


def test_catalog_intersects_capabilities_grant_and_active_release() -> None:
    availability = _Availability((_record(),))
    service = _service(_authorization(resources=(_resource(),)), availability)

    result = service.list_accessible(
        actor=_actor("knowledge.kb.read", "knowledge.query.execute")
    )

    assert [item.kb_id for item in result.knowledge_bases] == ["kb-1"]
    assert result.knowledge_bases[0].published_document_count == 2
    assert result.knowledge_bases[0].grant_sources == ("department",)
    assert availability.calls == [("kb-1",)]


def test_catalog_returns_truthful_empty_result_when_no_query_grant() -> None:
    availability = _Availability()
    result = _service(_authorization(), availability).list_accessible(
        actor=_actor("knowledge.kb.read", "knowledge.query.execute")
    )

    assert result.knowledge_bases == ()
    assert result.unavailable_count == 0
    assert availability.calls == []


def test_catalog_requires_both_read_and_query_capabilities() -> None:
    service = _service(_authorization(resources=(_resource(),)), _Availability((_record(),)))

    with pytest.raises(ReadableKnowledgeBaseForbidden):
        service.list_accessible(actor=_actor("knowledge.kb.read"))


def test_catalog_fails_closed_when_authorization_revision_is_stale() -> None:
    service = _service(
        _authorization(revision=8, resources=(_resource(),)),
        _Availability((_record(),)),
    )

    with pytest.raises(ReadableKnowledgeBaseUnavailable):
        service.list_accessible(
            actor=_actor("knowledge.kb.read", "knowledge.query.execute", revision=7)
        )


def test_catalog_omits_granted_kb_without_active_release() -> None:
    availability = _Availability(
        error=KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN")
    )
    result = _service(
        _authorization(resources=(_resource(),)), availability
    ).list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert result.knowledge_bases == ()
    assert result.unavailable_count == 1


def test_catalog_fails_closed_on_release_integrity_error() -> None:
    service = _service(
        _authorization(resources=(_resource(),)),
        _Availability(
            error=KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")
        ),
    )

    with pytest.raises(ReadableKnowledgeBaseUnavailable):
        service.list_accessible(
            actor=_actor("knowledge.kb.read", "knowledge.query.execute")
        )
