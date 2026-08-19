from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import require_authenticated_or_api_key
from app.api.knowledge_base_releases import (
    get_knowledge_base_operations_service,
    router,
)
from app.application.index_rebuild_service import KnowledgeBaseCandidateIndexBuildResult
from app.application.knowledge_base_operations_service import (
    KnowledgeBaseFirstReleaseProfile,
    KnowledgeBaseLegacyImportResult,
    KnowledgeBaseOperationsService,
    KnowledgeBaseProfileIndexBuildOperationRequest,
    KnowledgeBasePublishOperationRequest,
    KnowledgeBaseReleaseValidationResult,
)
from app.domain.knowledge_base.baseline import BaselineImportItemV1, BaselineImportPlanV1
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.index_registry import (
    DocumentIndexArtifactInspectionV1,
    KnowledgeBaseDocumentIndexVersion,
    KnowledgeBaseTableFactIndexVersion,
    TableFactIndexArtifactInspectionV1,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseProfileDraft,
    KnowledgeBaseProfileIndexVersion,
    KnowledgeBaseProfileVersion,
    KnowledgeBaseRelease,
)

NOW = datetime(2026, 8, 18, tzinfo=UTC)
LATER = NOW + timedelta(days=360, hours=4)


def _content(version: int) -> KnowledgeBaseContentVersion:
    return KnowledgeBaseContentVersion(
        content_version_id=f"content-{version}",
        kb_id="kb-a",
        version=version,
        status="ready",
        manifest=(
            ContentVersionManifestItem(
                document_id="doc-a",
                revision_id=f"revision-{version}",
                revision_number=version,
                content_hash="a" * 64,
                display_name="制度.pdf",
                enabled=True,
            ),
        ),
        created_at=NOW,
        retain_until=LATER,
    )


def _release(
    *,
    release_id: str,
    content_version_id: str,
    profile_version_id: str = "profile-1",
    profile_index_version_id: str = "profile-index-1",
) -> KnowledgeBaseRelease:
    return KnowledgeBaseRelease(
        release_id=release_id,
        kb_id="kb-a",
        release_number=1 if release_id == "release-1" else 2,
        status="ready",
        content_version_id=content_version_id,
        document_index_version_id=f"document-index-{release_id}",
        table_fact_index_version_id=f"table-index-{release_id}",
        profile_version_id=profile_version_id,
        profile_index_version_id=profile_index_version_id,
        created_at=NOW,
        ready_at=NOW,
        retain_until=LATER,
    )


def _candidate_indexes(
    content: KnowledgeBaseContentVersion,
) -> KnowledgeBaseCandidateIndexBuildResult:
    document_hash = "b" * 64
    table_hash = "c" * 64
    return KnowledgeBaseCandidateIndexBuildResult(
        document_index_version=KnowledgeBaseDocumentIndexVersion(
            document_index_version_id="document-index-new",
            kb_id="kb-a",
            content_version_id=content.content_version_id,
            version=content.version,
            status="ready",
            content_manifest_hash=content.manifest_hash,
            artifact_hash=document_hash,
            embedding_fingerprint="fake-embedding-v1",
            chunk_count=1,
            created_at=NOW,
            ready_at=NOW,
            retain_until=LATER,
        ),
        table_fact_index_version=KnowledgeBaseTableFactIndexVersion(
            table_fact_index_version_id="table-index-new",
            kb_id="kb-a",
            content_version_id=content.content_version_id,
            version=content.version,
            status="ready",
            content_manifest_hash=content.manifest_hash,
            artifact_hash=table_hash,
            fact_count=0,
            created_at=NOW,
            ready_at=NOW,
            retain_until=LATER,
        ),
        document_artifact=DocumentIndexArtifactInspectionV1(
            kb_id="kb-a",
            content_version_id=content.content_version_id,
            content_manifest_hash=content.manifest_hash,
            artifact_hash=document_hash,
            chunk_count=1,
            embedded_chunk_count=1,
            chunk_ids=("chunk-a",),
            document_ids=("doc-a",),
            smoke_document_ids=("doc-a",),
        ),
        table_fact_artifact=TableFactIndexArtifactInspectionV1(
            kb_id="kb-a",
            content_version_id=content.content_version_id,
            content_manifest_hash=content.manifest_hash,
            artifact_hash=table_hash,
            fact_count=0,
            document_ids=(),
        ),
    )


class _ReleaseReader:
    def __init__(
        self,
        contents: tuple[KnowledgeBaseContentVersion, ...],
        *,
        revisions: tuple[DocumentRevision, ...] = (),
        documents: tuple[KnowledgeBaseDocument, ...] = (),
        indexes: tuple[KnowledgeBaseDocumentIndexVersion, ...] = (),
    ) -> None:
        self.contents = {item.content_version_id: item for item in contents}
        self.revisions = {item.revision_id: item for item in revisions}
        self.documents = {item.document_id: item for item in documents}
        self.indexes = {item.document_index_version_id: item for item in indexes}

    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion:
        assert kb_id == "kb-a"
        return self.contents[content_version_id]

    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None:
        assert kb_id == "kb-a"
        return self.revisions.get(revision_id)

    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None:
        assert kb_id == "kb-a"
        return self.documents.get(document_id)

    def get_document_index_version(
        self, kb_id: str, document_index_version_id: str
    ) -> KnowledgeBaseDocumentIndexVersion | None:
        assert kb_id == "kb-a"
        return self.indexes.get(document_index_version_id)


class _DocumentArtifactReader:
    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts
        self.calls: list[tuple[str, str]] = []

    def get_document_chunk_counts(
        self,
        kb_id: str,
        document_index_version_id: str,
    ) -> dict[str, int]:
        self.calls.append((kb_id, document_index_version_id))
        return dict(self.counts)


class _PublishHarness(KnowledgeBaseOperationsService):
    def __init__(
        self,
        *,
        knowledge_base: KnowledgeBase,
        content: KnowledgeBaseContentVersion,
        active_release: KnowledgeBaseRelease | None,
        active_content: KnowledgeBaseContentVersion | None = None,
    ) -> None:
        self.knowledge_base = knowledge_base
        self.content = content
        self.active_release = active_release
        self.calls: list[str] = []
        contents = tuple(item for item in (content, active_content) if item is not None)
        self._releases = _ReleaseReader(contents)
        self._document_artifact_reader = None

    def _read_publish_state(self, *_: object, **__: object):
        return self.knowledge_base, self.content, self.active_release

    def create_profile_draft(self, request: object, **_: object) -> KnowledgeBaseProfileDraft:
        self.calls.append("profile-draft")
        return KnowledgeBaseProfileDraft(
            profile_draft_id="draft-1",
            kb_id="kb-a",
            name=request.name,
            description=request.description,
            routing_terms=request.routing_terms,
            business_domains=request.business_domains,
            entity_types=request.entity_types,
            created_at=NOW,
            created_by="admin-1",
        )

    def publish_profile_version(self, *_: object, **__: object) -> KnowledgeBaseProfileVersion:
        self.calls.append("profile-version")
        return KnowledgeBaseProfileVersion(
            profile_version_id="profile-1",
            kb_id="kb-a",
            version=1,
            name="企业制度",
            description="企业制度与流程",
            routing_terms=("制度",),
            business_domains=("管理",),
            entity_types=("制度",),
            approved_by="admin-1",
            approved_at=NOW,
            retain_until=LATER,
        )

    def build_profile_index(
        self, request: KnowledgeBaseProfileIndexBuildOperationRequest, **_: object
    ) -> KnowledgeBaseProfileIndexVersion:
        self.calls.append("profile-index")
        return KnowledgeBaseProfileIndexVersion(
            profile_index_version_id="profile-index-1",
            version=1,
            status="ready",
            members=request.members,
            artifact_hash="d" * 64,
            embedding_fingerprint="fake-embedding-v1",
            created_at=NOW,
            ready_at=NOW,
            retain_until=LATER,
        )

    def build_candidate_indexes(
        self, *_: object, **__: object
    ) -> KnowledgeBaseCandidateIndexBuildResult:
        self.calls.append("candidate-indexes")
        return _candidate_indexes(self.content)

    def build_release_candidate(self, request: object, **_: object) -> KnowledgeBaseRelease:
        self.calls.append("release")
        return _release(
            release_id="release-new",
            content_version_id=request.content_version_id,
            profile_version_id=request.profile_version_id,
            profile_index_version_id=request.profile_index_version_id,
        )

    def validate_release(self, *_: object, **__: object) -> KnowledgeBaseReleaseValidationResult:
        self.calls.append("validate")
        return KnowledgeBaseReleaseValidationResult(
            kb_id="kb-a",
            release_id="release-new",
            status="valid",
        )

    def switch_release(self, **kwargs: object) -> KnowledgeBaseActivationEvent:
        self.calls.append("activate")
        return KnowledgeBaseActivationEvent(
            activation_event_id="event-1",
            kb_id="kb-a",
            action="activate",
            previous_release_id=kwargs["expected_active_release_id"],
            release_id="release-new",
            expected_row_version=kwargs["expected_row_version"],
            resulting_row_version=kwargs["expected_row_version"] + 1,
            actor_id="admin-1",
            reason=kwargs["reason"],
            occurred_at=NOW,
            retain_until=LATER,
        )


def _first_release_harness() -> _PublishHarness:
    return _PublishHarness(
        knowledge_base=KnowledgeBase(
            kb_id="kb-a",
            name="企业制度",
            collection_name="kb_kb-a",
        ),
        content=_content(1),
        active_release=None,
    )


def _profile() -> KnowledgeBaseFirstReleaseProfile:
    return KnowledgeBaseFirstReleaseProfile(
        name="企业制度",
        description="企业制度与流程",
        routing_terms=("制度",),
        business_domains=("管理",),
        entity_types=("制度",),
        human_confirmed=True,
    )


class _LegacyBaselineImporter:
    def __init__(self, plan: BaselineImportPlanV1) -> None:
        self.plan = plan
        self.applied: list[tuple[str, str]] = []

    def inspect(self, kb_id: str) -> BaselineImportPlanV1:
        assert kb_id == self.plan.kb_id
        return self.plan

    def apply(
        self,
        plan: BaselineImportPlanV1,
        *,
        expected_plan_hash: str,
    ) -> KnowledgeBaseContentVersion:
        self.applied.append((plan.kb_id, expected_plan_hash))
        return KnowledgeBaseContentVersion(
            content_version_id=plan.content_version_id,
            kb_id=plan.kb_id,
            version=1,
            status="ready",
            manifest=tuple(
                ContentVersionManifestItem(
                    document_id=item.document_id,
                    revision_id=item.revision_id,
                    revision_number=1,
                    content_hash=item.content_hash,
                    display_name=item.display_name,
                    enabled=True,
                )
                for item in plan.items
            ),
            created_at=NOW,
            retain_until=LATER,
        )


class _LegacyImportHarness(KnowledgeBaseOperationsService):
    def __init__(self, importer: _LegacyBaselineImporter) -> None:
        self._legacy_baseline_importer = importer

    def _authorize(self, **_: object) -> None:
        return None


def _legacy_plan() -> BaselineImportPlanV1:
    return BaselineImportPlanV1(
        kb_id="kb-a",
        expected_kb_row_version=0,
        inspected_at=NOW,
        items=(
            BaselineImportItemV1(
                job_id="legacy-job-a",
                document_id="legacy-doc-a",
                display_name="制度.pdf",
                media_type="application/pdf",
                content_hash="a" * 64,
                byte_size=321,
                source_updated_at=NOW,
            ),
        ),
    )


def test_legacy_import_preview_then_apply_reuses_exact_verified_plan() -> None:
    importer = _LegacyBaselineImporter(_legacy_plan())
    service = _LegacyImportHarness(importer)

    preview = service.get_legacy_import_preview("kb-a", actor_id="admin-1", role="admin")
    result = service.import_legacy_files(
        "kb-a",
        expected_plan_hash=preview.plan_hash or "",
        actor_id="admin-1",
        role="admin",
    )

    assert preview.status == "ready"
    assert preview.document_count == 1
    assert preview.total_bytes == 321
    assert preview.plan_hash == importer.plan.plan_hash
    assert result == KnowledgeBaseLegacyImportResult(
        kb_id="kb-a",
        content_version_id=importer.plan.content_version_id,
        document_count=1,
        plan_hash=importer.plan.plan_hash,
        status="ready",
    )
    assert importer.applied == [("kb-a", importer.plan.plan_hash)]


def test_legacy_import_http_contract_never_exposes_raw_paths() -> None:
    service = _LegacyImportHarness(_LegacyBaselineImporter(_legacy_plan()))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_knowledge_base_operations_service] = lambda: service
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1",
        role="admin",
        credential_kind="auth_session",
        session_id="session-admin",
    )

    with TestClient(app) as client:
        preview = client.get("/api/admin/knowledge-base-operations/kb/kb-a/legacy-import/preview")
        imported = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/legacy-import",
            json={"expected_plan_hash": preview.json()["plan_hash"]},
        )

    assert preview.status_code == 200
    assert imported.status_code == 200
    assert imported.json()["document_count"] == 1
    assert "path" not in preview.text.lower()
    assert "storage_ref" not in imported.text


def test_first_release_requires_profile_then_runs_one_publish_chain() -> None:
    service = _first_release_harness()
    readiness = service.get_publish_readiness("kb-a", actor_id="admin-1", role="admin")
    assert readiness.status == "profile_required"

    request = KnowledgeBasePublishOperationRequest(
        kb_id="kb-a",
        expected_active_release_id=None,
        expected_row_version=0,
        reason="owner confirmed",
        first_release_profile=_profile(),
    )
    result = service.publish_pending_content(
        request,
        actor_id="admin-1",
        role="admin",
        credential_kind="auth_session",
        auth_session_id="session-admin",
    )

    assert result.release.release_id == "release-new"
    assert result.activation_event.resulting_row_version == 1
    assert service.calls == [
        "profile-draft",
        "profile-version",
        "profile-index",
        "candidate-indexes",
        "release",
        "validate",
        "activate",
    ]


def test_update_reuses_active_profile_and_only_builds_new_content_release() -> None:
    active_content = _content(1)
    active_release = _release(release_id="release-1", content_version_id="content-1")
    service = _PublishHarness(
        knowledge_base=KnowledgeBase(
            kb_id="kb-a",
            name="企业制度",
            collection_name="kb_kb-a",
            active_release_id="release-1",
            row_version=3,
            migration_state="release_v1",
        ),
        content=_content(2),
        active_release=active_release,
        active_content=active_content,
    )

    readiness = service.get_publish_readiness("kb-a", actor_id="admin-1", role="admin")
    assert readiness.status == "ready"
    result = service.publish_pending_content(
        KnowledgeBasePublishOperationRequest(
            kb_id="kb-a",
            expected_active_release_id="release-1",
            expected_row_version=3,
            reason="publish update",
        ),
        actor_id="admin-1",
        role="admin",
        credential_kind="auth_session",
        auth_session_id="session-admin",
    )

    assert result.profile_version_id == "profile-1"
    assert result.profile_index_version_id == "profile-index-1"
    assert service.calls == ["candidate-indexes", "release", "validate", "activate"]


def test_publish_api_uses_authenticated_actor_and_returns_safe_result() -> None:
    service = _first_release_harness()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_knowledge_base_operations_service] = lambda: service
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1",
        role="admin",
        credential_kind="auth_session",
        session_id="session-admin",
    )

    with TestClient(app) as client:
        readiness = client.get("/api/admin/knowledge-base-operations/kb/kb-a/publish-readiness")
        published = client.post(
            "/api/admin/knowledge-base-operations/kb/kb-a/publish",
            json={
                "expected_active_release_id": None,
                "expected_row_version": 0,
                "reason": "owner confirmed",
                "first_release_profile": {
                    "name": "企业制度",
                    "description": "企业制度与流程",
                    "routing_terms": ["制度"],
                    "business_domains": ["管理"],
                    "entity_types": ["制度"],
                    "human_confirmed": True,
                },
            },
        )

    assert readiness.status_code == 200
    assert readiness.json()["status"] == "profile_required"
    assert published.status_code == 200
    assert published.json()["release"]["release_id"] == "release-new"
    assert "backend_ref" not in published.text
    assert "collection" not in published.text


def test_active_document_catalog_projects_release_files_without_physical_references() -> None:
    content = _content(1)
    release = _release(release_id="release-1", content_version_id=content.content_version_id)
    item = content.manifest[0]
    revision = DocumentRevision(
        revision_id=item.revision_id,
        document_id=item.document_id,
        kb_id="kb-a",
        revision_number=item.revision_number,
        content_hash=item.content_hash,
        byte_size=321,
        media_type="application/pdf",
        storage_ref="server-private/revision-a",
        created_at=NOW,
        retain_until=LATER,
    )
    document = KnowledgeBaseDocument(
        document_id=item.document_id,
        kb_id="kb-a",
        created_at=NOW,
    )
    document_index = KnowledgeBaseDocumentIndexVersion(
        document_index_version_id=release.document_index_version_id,
        kb_id="kb-a",
        content_version_id=content.content_version_id,
        version=1,
        status="ready",
        content_manifest_hash=content.manifest_hash,
        artifact_hash="b" * 64,
        embedding_fingerprint="fake-embedding-v1",
        chunk_count=7,
        created_at=NOW,
        ready_at=NOW,
        retain_until=LATER,
    )
    service = _PublishHarness(
        knowledge_base=KnowledgeBase(
            kb_id="kb-a",
            name="Knowledge",
            collection_name="kb_kb-a",
            active_release_id=release.release_id,
            row_version=1,
            migration_state="release_v1",
        ),
        content=content,
        active_release=release,
        active_content=content,
    )
    service._releases = _ReleaseReader(
        (content,),
        revisions=(revision,),
        documents=(document,),
        indexes=(document_index,),
    )
    artifact_reader = _DocumentArtifactReader({"doc-a": 7})
    service._document_artifact_reader = artifact_reader

    catalog = service.get_document_catalog("kb-a", actor_id="admin-1", role="admin")

    assert catalog.document_count == 1
    assert catalog.chunk_count == 7
    assert catalog.active_release_id == "release-1"
    assert catalog.documents[0].model_dump(mode="json") == {
        "schema_version": "knowledge-base-document-catalog-item.v1",
        "document_id": "doc-a",
        "revision_id": "revision-1",
        "revision_number": 1,
        "display_name": "制度.pdf",
        "media_type": "application/pdf",
        "byte_size": 321,
        "content_hash": "a" * 64,
        "enabled": True,
        "status": "active",
        "chunk_count": 7,
        "created_at": NOW.isoformat().replace("+00:00", "Z"),
    }
    assert artifact_reader.calls == [("kb-a", release.document_index_version_id)]
    serialized = catalog.model_dump_json()
    assert "storage_ref" not in serialized
    assert "backend_ref" not in serialized
    assert "collection" not in serialized


def test_document_catalog_http_endpoint_returns_current_release_projection() -> None:
    content = _content(1)
    release = _release(release_id="release-1", content_version_id=content.content_version_id)
    item = content.manifest[0]
    service = _PublishHarness(
        knowledge_base=KnowledgeBase(
            kb_id="kb-a",
            name="Knowledge",
            collection_name="kb_kb-a",
            active_release_id=release.release_id,
            row_version=1,
            migration_state="release_v1",
        ),
        content=content,
        active_release=release,
        active_content=content,
    )
    service._releases = _ReleaseReader(
        (content,),
        revisions=(
            DocumentRevision(
                revision_id=item.revision_id,
                document_id=item.document_id,
                kb_id="kb-a",
                revision_number=item.revision_number,
                content_hash=item.content_hash,
                byte_size=321,
                media_type="application/pdf",
                storage_ref="server-private/revision-a",
                created_at=NOW,
                retain_until=LATER,
            ),
        ),
        documents=(
            KnowledgeBaseDocument(document_id=item.document_id, kb_id="kb-a", created_at=NOW),
        ),
        indexes=(
            KnowledgeBaseDocumentIndexVersion(
                document_index_version_id=release.document_index_version_id,
                kb_id="kb-a",
                content_version_id=content.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=content.manifest_hash,
                artifact_hash="b" * 64,
                embedding_fingerprint="fake-embedding-v1",
                chunk_count=7,
                created_at=NOW,
                ready_at=NOW,
                retain_until=LATER,
            ),
        ),
    )
    service._document_artifact_reader = _DocumentArtifactReader({"doc-a": 7})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_knowledge_base_operations_service] = lambda: service
    app.dependency_overrides[require_authenticated_or_api_key] = lambda: SimpleNamespace(
        user_id="admin-1",
        role="admin",
        credential_kind="auth_session",
        session_id="session-admin",
    )

    with TestClient(app) as client:
        response = client.get("/api/admin/knowledge-base-operations/kb/kb-a/documents")

    assert response.status_code == 200
    assert response.json()["document_count"] == 1
    assert response.json()["documents"][0]["chunk_count"] == 7
    assert response.json()["documents"][0]["display_name"] == "制度.pdf"


def test_document_catalog_does_not_assign_active_chunk_count_to_pending_revision() -> None:
    active_content = _content(1)
    pending_content = _content(2)
    release = _release(
        release_id="release-1",
        content_version_id=active_content.content_version_id,
    )
    active_item = active_content.manifest[0]
    pending_item = pending_content.manifest[0]
    service = _PublishHarness(
        knowledge_base=KnowledgeBase(
            kb_id="kb-a",
            name="Knowledge",
            collection_name="kb_kb-a",
            active_release_id=release.release_id,
            row_version=1,
            migration_state="release_v1",
        ),
        content=pending_content,
        active_release=release,
        active_content=active_content,
    )
    service._releases = _ReleaseReader(
        (active_content, pending_content),
        revisions=(
            DocumentRevision(
                revision_id=active_item.revision_id,
                document_id=active_item.document_id,
                kb_id="kb-a",
                revision_number=active_item.revision_number,
                content_hash=active_item.content_hash,
                byte_size=111,
                media_type="application/pdf",
                storage_ref="server-private/revision-1",
                created_at=NOW,
                retain_until=LATER,
            ),
            DocumentRevision(
                revision_id=pending_item.revision_id,
                document_id=pending_item.document_id,
                kb_id="kb-a",
                revision_number=pending_item.revision_number,
                content_hash=pending_item.content_hash,
                byte_size=222,
                media_type="application/pdf",
                storage_ref="server-private/revision-2",
                created_at=NOW,
                retain_until=LATER,
            ),
        ),
        documents=(
            KnowledgeBaseDocument(
                document_id=active_item.document_id,
                kb_id="kb-a",
                created_at=NOW,
            ),
        ),
        indexes=(
            KnowledgeBaseDocumentIndexVersion(
                document_index_version_id=release.document_index_version_id,
                kb_id="kb-a",
                content_version_id=active_content.content_version_id,
                version=1,
                status="ready",
                content_manifest_hash=active_content.manifest_hash,
                artifact_hash="b" * 64,
                embedding_fingerprint="fake-embedding-v1",
                chunk_count=7,
                created_at=NOW,
                ready_at=NOW,
                retain_until=LATER,
            ),
        ),
    )
    service._document_artifact_reader = _DocumentArtifactReader({"doc-a": 7})

    catalog = service.get_document_catalog("kb-a", actor_id="admin-1", role="admin")

    assert catalog.chunk_count is None
    assert catalog.documents[0].status == "pending_activation"
    assert catalog.documents[0].chunk_count is None
