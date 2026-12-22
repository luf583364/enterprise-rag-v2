from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseForbidden,
    ReadableKnowledgeBaseService,
    ReadableKnowledgeBaseUnavailable,
)
from app.application.access.resource_authorization_runtime_service import RuntimeAuthorizationMode
from app.domain.identity.models import UserStatus
from app.domain.identity.resource_authorization import (
    AuthorizedResource,
    ResourceAuthorizationComparison,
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


def _resource(
    kb_id: str = "kb-1",
    source_kind: ResourceGrantSourceKind = ResourceGrantSourceKind.DEPARTMENT_GRANT,
) -> AuthorizedResource:
    return AuthorizedResource(
        resource_type=ResourceType.KNOWLEDGE_BASE,
        resource_id=kb_id,
        actions=(GrantCapability.QUERY,),
        sources=(
            ResourceGrantSource(
                source_kind=source_kind,
                grant_id="grant-1",
                subject_type="DEPARTMENT",
                subject_id="department-1",
                membership_id="membership-1",
                membership_type="PRIMARY",
            ),
        ),
    )


class _AuthorizationStore:
    def __init__(
        self,
        result: ResourceAuthorizationResult,
        *,
        v1_knowledge_base_ids: tuple[str, ...] = (),
    ) -> None:
        self.result = result
        self.v1_knowledge_base_ids = v1_knowledge_base_ids
        self.resolve_calls: list[tuple[str, datetime | None]] = []
        self.compare_calls: list[tuple[str, datetime | None]] = []

    def resolve(self, *, actor_id: str, evaluated_at: datetime | None = None):
        self.resolve_calls.append((actor_id, evaluated_at))
        return self.result

    def compare_v1_and_v2(self, *, actor_id: str, evaluated_at: datetime | None = None):
        self.compare_calls.append((actor_id, evaluated_at))
        return ResourceAuthorizationComparison(
            actor_id=actor_id,
            v1_knowledge_base_ids=self.v1_knowledge_base_ids,
            v2=self.result,
            differences=(),
        )


class _Availability:
    def __init__(
        self,
        records=(),
        error: Exception | None = None,
        *,
        published_release_ids: tuple[str, ...] = (),
    ) -> None:
        self.records = records
        self.error = error
        self.published_release_ids = published_release_ids
        self.calls: list[tuple[str, ...]] = []

    def list_published_release_ids(self) -> tuple[str, ...]:
        if self.error is not None:
            raise self.error
        return self.published_release_ids

    def read_authorized_release_records(self, knowledge_base_ids: tuple[str, ...]):
        self.calls.append(knowledge_base_ids)
        if self.error is not None:
            raise self.error
        return tuple(
            record for record in self.records if record.knowledge_base.kb_id in knowledge_base_ids
        )


def _record(kb_id: str = "kb-1"):
    return SimpleNamespace(
        tombstoned_manifest_documents=(),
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
                SimpleNamespace(enabled=True, document_id="kept"),
                SimpleNamespace(enabled=False, document_id="disabled"),
                SimpleNamespace(enabled=True, document_id="deleted-document"),
            )
        ),
    )


def _service(
    result: ResourceAuthorizationResult,
    availability: _Availability,
    *,
    mode: RuntimeAuthorizationMode = "enforce",
    v1_knowledge_base_ids: tuple[str, ...] = (),
    platform_manager_all_published: bool = False,
):
    return ReadableKnowledgeBaseService(
        resource_authorization=_AuthorizationStore(
            result,
            v1_knowledge_base_ids=v1_knowledge_base_ids,
        ),
        availability=availability,
        authorization_mode=mode,
        platform_manager_all_published=platform_manager_all_published,
        clock=lambda: NOW,
    )


def test_catalog_intersects_capabilities_grant_and_active_release() -> None:
    availability = _Availability((_record(),))
    service = _service(_authorization(resources=(_resource(),)), availability)

    result = service.list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert [item.kb_id for item in result.knowledge_bases] == ["kb-1"]
    assert result.knowledge_bases[0].published_document_count == 2
    assert result.knowledge_bases[0].grant_sources == ("department",)
    assert result.catalog_visibility == "granted"
    assert availability.calls == [("kb-1",)]


@pytest.mark.parametrize("manager", [False, True])
def test_catalog_omits_unusable_release_until_clean_manifest_is_active(manager):
    stale, ready = _record(), _record("kb-2")
    stale.tombstoned_manifest_documents = ("deleted-document", "kept")
    availability = _Availability((stale, ready), published_release_ids=("kb-1", "kb-2"))
    service = _service(
        _authorization(resources=(_resource(), _resource("kb-2"))),
        availability,
        platform_manager_all_published=manager,
    )
    actor = _actor("knowledge.kb.read", "knowledge.query.execute", "system.platform.manage")
    result = service.list_accessible(actor=actor)
    assert [kb.kb_id for kb in result.knowledge_bases] == ["kb-2"]
    assert result.unavailable_count == 1
    stale.tombstoned_manifest_documents = ("deleted-document",)
    partial = service.list_accessible(actor=actor)
    assert {kb.kb_id: kb.published_document_count for kb in partial.knowledge_bases} == {
        "kb-1": 1,
        "kb-2": 2,
    }
    stale.tombstoned_manifest_documents = ()
    stale.release.release_id = "release-2"
    restored = service.list_accessible(actor=actor)
    assert [kb.active_release_id for kb in restored.knowledge_bases] == ["release-2", "release-1"]
    assert restored.unavailable_count == 0


def test_catalog_labels_canonical_organization_grant_without_calling_it_department() -> None:
    availability = _Availability((_record(),))
    resource = _resource(source_kind=ResourceGrantSourceKind.ORGANIZATION_GRANT)
    service = _service(_authorization(resources=(resource,)), availability)

    result = service.list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert result.knowledge_bases[0].grant_sources == ("organization",)


def test_platform_manager_catalog_lists_all_valid_published_releases_without_query_grants() -> None:
    availability = _Availability(
        (_record("kb-1"), _record("kb-2")),
        published_release_ids=("kb-1", "kb-2"),
    )
    result = _service(
        _authorization(),
        availability,
        platform_manager_all_published=True,
    ).list_accessible(
        actor=_actor(
            "knowledge.kb.read",
            "knowledge.query.execute",
            "system.platform.manage",
        )
    )

    assert [item.kb_id for item in result.knowledge_bases] == ["kb-1", "kb-2"]
    assert result.catalog_visibility == "platform_manager"
    assert result.authorization_revision == 7
    assert availability.calls == [("kb-1",), ("kb-2",)]


def test_platform_catalog_flag_does_not_expand_an_ordinary_user_query_scope() -> None:
    availability = _Availability((_record("kb-1"),), published_release_ids=("kb-1",))
    result = _service(
        _authorization(),
        availability,
        platform_manager_all_published=True,
    ).list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert result.knowledge_bases == ()
    assert result.catalog_visibility == "granted"
    assert availability.calls == []


def test_catalog_returns_truthful_empty_result_when_no_query_grant() -> None:
    availability = _Availability()
    result = _service(_authorization(), availability).list_accessible(
        actor=_actor("knowledge.kb.read", "knowledge.query.execute")
    )

    assert result.knowledge_bases == ()
    assert result.unavailable_count == 0
    assert availability.calls == []


@pytest.mark.parametrize("mode", ("legacy", "shadow"))
def test_catalog_uses_v1_truth_in_legacy_and_shadow_modes(
    mode: RuntimeAuthorizationMode,
) -> None:
    availability = _Availability((_record("policy-v2"),))
    result = _service(
        _authorization(),
        availability,
        mode=mode,
        v1_knowledge_base_ids=("policy-v2",),
    ).list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert [item.kb_id for item in result.knowledge_bases] == ["policy-v2"]
    assert result.knowledge_bases[0].grant_sources == ()
    assert result.authorization_revalidate_at is None
    assert availability.calls == [("policy-v2",)]


def test_catalog_uses_v2_truth_in_enforce_mode() -> None:
    availability = _Availability()
    result = _service(
        _authorization(),
        availability,
        mode="enforce",
        v1_knowledge_base_ids=("policy-v2",),
    ).list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))

    assert result.knowledge_bases == ()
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


def test_catalog_fails_closed_when_shadow_comparison_revision_is_stale() -> None:
    service = _service(
        _authorization(revision=8),
        _Availability((_record("policy-v2"),)),
        mode="shadow",
        v1_knowledge_base_ids=("policy-v2",),
    )

    with pytest.raises(ReadableKnowledgeBaseUnavailable):
        service.list_accessible(
            actor=_actor("knowledge.kb.read", "knowledge.query.execute", revision=7)
        )


def test_catalog_omits_granted_kb_without_active_release() -> None:
    availability = _Availability(
        error=KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN")
    )
    result = _service(_authorization(resources=(_resource(),)), availability).list_accessible(
        actor=_actor("knowledge.kb.read", "knowledge.query.execute")
    )

    assert result.knowledge_bases == ()
    assert result.unavailable_count == 1


def test_catalog_fails_closed_on_release_integrity_error() -> None:
    service = _service(
        _authorization(resources=(_resource(),)),
        _Availability(error=KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_SNAPSHOT_RELEASE_INVALID")),
    )

    with pytest.raises(ReadableKnowledgeBaseUnavailable):
        service.list_accessible(actor=_actor("knowledge.kb.read", "knowledge.query.execute"))
