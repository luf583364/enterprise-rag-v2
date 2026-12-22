from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import require_authenticated
from app.api import knowledge_base_retrieval_preview as preview_api
from app.api.knowledge_base_retrieval_preview import require_preview_manager
from app.api.knowledge_bases import router
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.knowledge_base_access_guard import (
    DefaultKnowledgeBaseAccessGuard,
    ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
)
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.application.bootstrap.container import get_container
from app.application.evidence.knowledge_base_evidence_membership import (
    ExactKnowledgeBaseEvidenceMembershipVerifier,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    V2GrantBackedKnowledgeScopeRegistryProvider,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.ingestion.index_rebuild_service import CandidateIndexBuildError
from app.application.model_access.model_access_service import FrozenEmbeddingSnapshotResolver
from app.core.config import FeatureFlags, get_settings
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.domain.identity.resource_authorization import (
    AuthorizedResource,
    ResourceAuthorizationResult,
)
from app.domain.knowledge_base.access_grants import GrantCapability, ResourceType
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.ports import KnowledgeBaseDocumentAdmissionState
from app.domain.model_access.embedding_snapshots import ModelAccessEmbeddingSnapshotBindingV1
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.domain.query_routing.scope_registry_provider import source_binding_version
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.embedding import model_access_provider
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker
from app.infrastructure.model_access_secrets import ModelAccessSecretProvider
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessScope
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_authorized_knowledge_base_snapshot import FakeSnapshotSource, _record
from app.tests.test_knowledge_base_snapshot_pinning import CONTENT_HASH, FakePinnedArtifactResolver
from app.tests.test_model_access_generator import FakeClient
from app.tests.test_persistence_sqlite import _session_factory
from app.tests.test_published_embedding import provider, response
from app.tests._configuration_surface_fixtures import configuration_surface_path

URL = "/api/knowledge-bases/kb-a/retrieval-preview"
QUESTION = "4小时复训"


@pytest.fixture
def preview(monkeypatch):
    monkeypatch.setenv("FF_V2_KB_RETRIEVAL_PREVIEW_V1", "true")
    now = datetime.now(UTC)
    principal = IdentityPrincipal(
        "admin-1",
        "admin",
        "管理员",
        None,
        None,
        UserRole.ADMIN,
        False,
        "auth-session-1",
        now + timedelta(hours=1),
    )
    actor = AuthorizationContext(
        actor_id=principal.user_id,
        actor_username=principal.username,
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset(
            {
                "knowledge.kb.manage",
                "knowledge.query.execute",
                "network.external_model.use",
            }
        ),
        authorization_revision=1,
    )
    record = _record("kb-a", 1)
    snapshot_source = FakeSnapshotSource((record,))
    snapshots = AuthorizedKnowledgeBaseSnapshotService(snapshot_source)
    registry = AgentRunRegistry(
        roles={principal.role.value: RolePolicy(capabilities={"knowledge_search"})},
        sources=[
            SourceRegistration(
                source_id="source-a",
                source_type="knowledge",
                status="enabled",
                knowledge_base_ids={"kb-a"},
                document_ids={"doc-1"},
            )
        ],
    )
    runtime = RuntimeSnapshot(
        release_id="runtime-1",
        configuration_version="config-1",
        capability_registry_version="capabilities-1",
        standard_business_model_version="business-1",
        data_profile_version="profile-1",
        source_binding_version=source_binding_version(registry),
    )
    vector = InMemoryVectorStore()
    metadata = dict(
        kb_id="kb-a",
        file_id="doc-1",
        document_id="doc-1",
        file_name="培训制度.pdf",
        page=4,
        revision_id="revision-1",
        revision_content_hash=CONTENT_HASH,
        content_version_id=record.content_version.content_version_id,
        enabled=True,
    )
    vector.upsert(
        "collection-release-12",
        [
            VectorRecord(
                id="chunk-collection-release-12",
                text="普通承包商可安排4小时复训。",
                metadata=metadata,
            ),
            VectorRecord(
                id="hidden-kb", text="跨库内容4小时复训", metadata={**metadata, "kb_id": "kb-b"}
            ),
            VectorRecord(
                id="hidden-doc",
                text="未授权文档4小时复训",
                metadata={**metadata, "file_id": "doc-2", "document_id": "doc-2"},
            ),
        ],
    )
    embedder = Mock()
    embedder.embed_query.side_effect = AssertionError("preview must not send query to a model")
    vector._embedder = embedder
    artifacts = FakePinnedArtifactResolver()
    resource_store = Mock(
        resolve=Mock(
            return_value=ResourceAuthorizationResult(
                actor_id=actor.actor_id,
                authorization_revision=actor.authorization_revision,
                authorized_resources=(
                    AuthorizedResource(
                        ResourceType.KNOWLEDGE_BASE, "kb-a", (GrantCapability.QUERY,), ()
                    ),
                ),
                evaluated_at=now,
            )
        )
    )
    formal = Mock(resolve_user_authorization=Mock(return_value=actor))
    kb_registry = Mock(get=Mock(return_value=record.knowledge_base))
    provider = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=registry,
        knowledge_registry=kb_registry,
        authorization_store=resource_store,
        authorization_context_reader=formal,
    )
    identity_reader = Mock(
        get_session=Mock(
            return_value=SimpleNamespace(
                session_id=principal.session_id,
                user_id=actor.actor_id,
                expires_at=principal.expires_at,
                revoked_at=None,
            )
        ),
        get_user=Mock(return_value=SimpleNamespace(user_id=actor.actor_id, is_active=True)),
        get_primary_department=Mock(return_value=None),
    )
    guard = Mock(
        wraps=DefaultKnowledgeBaseAccessGuard(
            authorization_reader=ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
                registry_provider=provider,
                identity_reader=identity_reader,
            ),
            document_state_reader=Mock(
                inspect_document_admission_state=Mock(
                    return_value=KnowledgeBaseDocumentAdmissionState(
                        "kb-a", "doc-1", "active", "release_v1", False, "active", False
                    ),
                )
            ),
            require_identity_session=True,
        )
    )
    versions = SimpleNamespace(
        get_document_index_version=lambda *_: record.document_index_version,
        get_release=lambda *_: record.release,
    )
    retrieval = RetrievalService(
        RetrievalPlanner(InMemoryTableFactRepository(), vector, collection="unused-legacy"),
        knowledge_base_artifact_resolver=artifacts,
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
    )
    sink = Mock()
    container = SimpleNamespace(
        authorized_knowledge_base_snapshot_service=snapshots,
        knowledge_base_evidence_membership_verifier=ExactKnowledgeBaseEvidenceMembershipVerifier(
            version_reader=versions, artifact_resolver=artifacts
        ),
        scope_registry_provider=provider,
        runtime_snapshot_provider=SimpleNamespace(
            freeze=lambda context: runtime.model_copy(
                update={
                    "source_binding_version": provider.source_binding_version(
                        provider.snapshot(context)
                    )
                }
            )
        ),
        resource_authorization_runtime_service=ResourceAuthorizationRuntimeService(
            mode="enforce",
            authorization_store=resource_store,
            authorization_context_reader=formal,
        ),
        knowledge_base_version_store=versions,
        knowledge_base_candidate_artifact_reader=SimpleNamespace(
            get_document_index_artifact=lambda *_: SimpleNamespace(
                artifact_hash=record.document_index_version.artifact_hash,
                model_access_embedding_snapshot=None,
            )
        ),
        kb_registry=kb_registry,
        retrieval_service=retrieval,
        local_retrieval_preview_reranker=None,
        observability_sink=sink,
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_authenticated] = lambda: principal
    app.dependency_overrides[require_preview_manager] = lambda: actor
    app.dependency_overrides[get_container] = lambda: container
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            source=snapshot_source,
            guard=guard,
            sink=sink,
            embedder=embedder,
            container=container,
            release=record.release.release_id,
            app=app,
            actor=actor,
            record=record,
            metadata=metadata,
            vector=vector,
            artifacts=artifacts,
        )


def test_preview_recalls_only_authorized_published_fragments(preview):
    info = preview.client.get(URL)
    assert info.status_code == 200, info.json()
    assert info.json()["index_version"] == 12
    response = preview.client.post(
        URL, json={"query": QUESTION, "expected_release_id": preview.release}
    )
    assert response.status_code == 200, response.json()
    payload = response.json()
    assert payload["method"] == "local_lexical"
    assert payload["index"] == info.json()
    assert [(hit["file_name"], hit["page"], hit["preview_text"]) for hit in payload["hits"]] == [
        ("培训制度.pdf", 4, "普通承包商可安排4小时复训。")
    ]
    assert preview.source.calls == [("kb-a",), ("kb-a",)]
    assert [call.kwargs["stage"] for call in preview.guard.require_access.call_args_list] == [
        "delivery",
        "backend_read",
        "delivery",
    ]
    preview.embedder.embed_query.assert_not_called()
    audit = preview.sink.record_audit.call_args.args[0]
    assert audit.request_id == payload["request_id"] and audit.row_count == 1
    assert audit.release_id == payload["index"]["release_id"] == preview.release
    assert QUESTION not in audit.model_dump_json()


def test_preview_finds_original_fragment_from_a_chinese_question(preview):
    response = preview.client.post(
        URL,
        json={
            "query": "普通承包商如何安排复训？",
            "expected_release_id": preview.release,
        },
    )
    assert response.status_code == 200, response.json()
    assert [hit["preview_text"] for hit in response.json()["hits"]] == [
        "普通承包商可安排4小时复训。"
    ]
    preview.embedder.embed_query.assert_not_called()


def test_preview_prioritizes_local_evidence_and_collapses_repeated_passages(preview, monkeypatch):
    question = "星远装备有几个维修站点？"
    focused = "星远装备共有三个维修站点，分别位于甲地、乙地和丙地。"
    scattered = (
        "星远装备有几个部门。"
        + "设备维护应遵循安全规程。" * 30
        + "维修站点建设应严格执行审批程序。"
    )
    text = "财务报销应按时提交凭证。" * 350 + focused
    records = [
        VectorRecord(id="scattered", text=scattered, metadata={**preview.metadata, "page": 1}),
        VectorRecord(id="focused", text=text, metadata={**preview.metadata, "page": 2}),
        VectorRecord(id="duplicate", text=text + "\n", metadata={**preview.metadata, "page": 3}),
        VectorRecord(
            id="extra",
            text="星远装备的维修站点实行预约登记。",
            metadata={**preview.metadata, "page": 4},
        ),
    ]
    preview.vector._embedder = None
    preview.vector.upsert("collection-release-12", records)
    preview.vector._embedder = preview.embedder
    resolve = preview.artifacts.resolve_knowledge_base_snapshot
    monkeypatch.setattr(
        preview.artifacts,
        "resolve_knowledge_base_snapshot",
        lambda ref: replace(
            resolve(ref),
            document_chunk_ids=tuple(
                sorted(["chunk-collection-release-12", *(r.id for r in records)])
            ),
        ),
    )
    response = preview.client.post(
        URL, json={"query": question, "expected_release_id": preview.release}
    )
    assert response.status_code == 200, response.json()
    hits = response.json()["hits"]
    assert len(hits) == 2
    assert hits[0]["page"] == 2
    assert focused in hits[0]["focus_text"]
    assert hits[0]["focus_text"] in hits[0]["preview_text"]
    assert len(hits[0]["focus_text"]) <= 240
    assert len(hits[0]["preview_text"]) <= 4000
    assert all(hit["page"] != 3 for hit in hits)
    preview.embedder.embed_query.assert_not_called()


def test_preview_preserves_source_text_and_deduplicates_file_copies():
    from app.application.knowledge_base.knowledge_base_retrieval_preview import (
        best_preview_passage,
        preview_display_indices,
    )
    from app.domain.retrieval.evidence import EvidenceItem

    text = "备用信息。" * 70 + "验收资料应包括签收记录和检验单。" + "其他条款。" * 70
    _, start, end = best_preview_passage("验收资料包括什么？", text)
    assert "验收资料应包括签收记录和检验单。" in text[start:end]
    items = [
        EvidenceItem(text=value, source_type="chunk", kb_id="kb", file_id=file)
        for file, value in [
            ("pdf", text),
            ("docx", text.replace("。", "。\n")),
            ("other", "另一份资料。"),
        ]
    ]
    assert preview_display_indices(items, max_hits=8) == [0, 2]


@pytest.fixture
def hybrid_preview(preview, monkeypatch, tmp_path):
    for flag in ("KB_RETRIEVAL_PREVIEW_HYBRID_V1", "MODEL_ACCESS_V1", "NETWORK_MODES_V1"):
        monkeypatch.setenv(f"FF_V2_{flag}", "true")
    get_settings.cache_clear()
    transport = FakeClient(response([[1, 0]]))
    sample = provider(client=transport)
    binding = ModelAccessEmbeddingSnapshotBindingV1(
        model_access_snapshot_id="frozen-embedding",
        network_mode="connected",
        model_entry_id=sample._model.model_entry_id,
        model_revision=sample._model.revision,
        embedding_fingerprint=sample.fingerprint,
    )
    model_store = Mock(
        get_release=Mock(
            return_value={
                "models": [sample._model.model_dump(mode="json")],
                "purpose_bindings": [sample._binding.model_dump(mode="json")],
                "connections": [
                    {
                        **sample._connection.model_dump(mode="json"),
                        "credential_ref": "synthetic-ref",
                        "credential_revision": 1,
                    }
                ],
            }
        ),
        get_state=Mock(return_value={"disabled_connection_ids": []}),
    )
    model_service = SimpleNamespace(
        store=model_store,
        scope=ModelAccessScope("org", "fixture"),
        destinations={"recipient": sample._destination},
        current_actor=Mock(return_value=preview.actor),
    )
    assert (
        FrozenEmbeddingSnapshotResolver(
            model_store,
            model_service.scope,
            (sample._destination,),
        )
        .resolve(binding.model_access_snapshot_id, binding.network_mode)
        .binding
        == binding
    )
    monkeypatch.setattr(preview_api, "get_model_access_service", lambda *_: model_service)
    monkeypatch.setattr(model_access_provider, "GovernedHttpClient", lambda: transport)
    monkeypatch.setattr(ModelAccessSecretProvider, "get", lambda *_: "synthetic-key")
    preview.container.state_sessions = _session_factory(tmp_path / "preview-audit.db")
    index = preview.record.document_index_version.model_copy(
        update={"embedding_fingerprint": sample.fingerprint}
    )
    preview.container.knowledge_base_version_store.get_document_index_version = lambda *_: index
    preview.container.knowledge_base_candidate_artifact_reader.get_document_index_artifact = (
        lambda *_: SimpleNamespace(
            artifact_hash=index.artifact_hash,
            model_access_embedding_snapshot=binding,
        )
    )
    resolve = preview.artifacts.resolve_knowledge_base_snapshot
    monkeypatch.setattr(
        preview.artifacts,
        "resolve_knowledge_base_snapshot",
        lambda ref: replace(
            resolve(ref),
            document_chunk_ids=("chunk-collection-release-12", "vector-only"),
        ),
    )
    preview.embedder.fingerprint = sample.fingerprint
    preview.embedder.embed_documents.return_value = [[0.8, 0.6], [1.0, 0.0]]
    preview.vector.upsert(
        "collection-release-12",
        [
            VectorRecord(
                id="chunk-collection-release-12",
                text="普通承包商可安排4小时复训。",
                metadata=preview.metadata,
            ),
            VectorRecord(
                id="vector-only",
                text="外协人员再次参加安全课程，学习四个钟头。",
                metadata=preview.metadata,
            ),
        ],
    )
    preview.transport = transport
    preview.model_service = model_service
    return preview


def test_hybrid_preview_compares_pinned_rankings_and_sends_only_the_question(hybrid_preview):
    p = hybrid_preview
    comparison = p.client.get(URL).json()["comparison"]
    assert comparison["service_host"] == "model.example.test"
    question = "普通承包商如何安排复训？"
    result = p.client.post(
        URL,
        json={
            "query": question,
            "expected_release_id": p.release,
            "comparison_ref": comparison["ref"],
        },
    )
    assert result.status_code == 200, result.json()
    payload = result.json()
    assert payload["schema_version"] == "knowledge-retrieval-preview-result.v2"
    assert payload["method"] == "hybrid"
    assert payload["rerank_status"] == "unavailable"
    assert [hit["preview_text"] for hit in payload["lexical_hits"]] == [
        "普通承包商可安排4小时复训。"
    ]
    assert [
        (hit["preview_text"], hit["lexical_rank"], hit["vector_rank"]) for hit in payload["hits"]
    ] == [
        ("普通承包商可安排4小时复训。", 1, 2),
        ("外协人员再次参加安全课程，学习四个钟头。", None, 1),
    ]
    assert len(p.transport.calls) == 1
    assert p.transport.calls[0][1]["payload"]["input"] == [question]
    p.embedder.embed_query.assert_not_called()
    audit = p.sink.record_audit.call_args.args[0]
    assert audit.request_id == payload["request_id"] and audit.row_count == len(payload["hits"])
    assert audit.release_id == payload["index"]["release_id"] == p.release
    with p.container.state_sessions() as session:
        decisions = session.scalars(select(NetworkPolicyAuditRow)).all()
        assert decisions and all(row.request_id == payload["request_id"] for row in decisions)
        assert all(row.outcome == "egress_allowed" for row in decisions)


def test_hybrid_reranks_before_file_display_cap_and_keeps_original_signals(
    hybrid_preview, monkeypatch
):
    p = hybrid_preview
    resolve = p.artifacts.resolve_knowledge_base_snapshot
    monkeypatch.setattr(
        p.artifacts,
        "resolve_knowledge_base_snapshot",
        lambda ref: replace(
            resolve(ref),
            document_chunk_ids=("chunk-collection-release-12", "third-fragment", "vector-only"),
        ),
    )
    p.embedder.embed_documents.return_value = [[0.7, 0.7]]
    p.vector.upsert(
        "collection-release-12",
        [
            VectorRecord(
                id="third-fragment",
                text="普通承包商复训的适用范围是本园区，外协员工另行确认。",
                metadata=p.metadata,
            )
        ],
    )
    scored = []

    def scorer(pairs):
        scored.extend(pairs)
        return [0.99 if "本园区" in text else 0.01 for _, text in pairs]

    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=scorer,
    )
    question = "普通承包商如何安排复训？"
    result = p.client.post(
        URL,
        json={
            "query": question,
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 200, result.json()
    payload = result.json()
    assert payload["rerank_status"] == "applied"
    assert len(scored) == 3  # Same-file display cap must not discard a candidate before scoring.
    assert all(query == question for query, _ in scored)
    assert len(payload["hits"]) == 2
    assert "本园区" in payload["hits"][0]["preview_text"]
    assert payload["hits"][0]["vector_rank"] is not None
    assert payload["hits"][0]["lexical_score"] != 0.99
    assert len(p.transport.calls) == 1
    assert p.transport.calls[0][1]["payload"]["input"] == [question]
    scored.clear()
    assert (
        p.client.post(URL, json={"query": question, "expected_release_id": p.release}).status_code
        == 200
    )
    assert scored == []


def test_hybrid_display_keeps_best_hit_and_vector_hit_under_same_file_cap(
    hybrid_preview, monkeypatch
):
    p = hybrid_preview
    resolve = p.artifacts.resolve_knowledge_base_snapshot
    monkeypatch.setattr(
        p.artifacts,
        "resolve_knowledge_base_snapshot",
        lambda ref: replace(
            resolve(ref),
            document_chunk_ids=("chunk-collection-release-12", "second-lexical", "vector-only"),
        ),
    )
    first = "普通承包商可安排4小时复训。"
    second = "普通承包商可以预约复训。"
    vector = "外协人员再次参加安全课程，学习四个钟头。"
    p.embedder.embed_documents.return_value = [[-1.0, 0.0], [-1.0, 0.0], [1.0, 0.0]]
    p.vector.upsert(
        "collection-release-12",
        [
            VectorRecord(id=identifier, text=text, metadata=p.metadata)
            for identifier, text in (
                ("chunk-collection-release-12", first),
                ("second-lexical", second),
                ("vector-only", vector),
            )
        ],
    )
    scores = {first: 0.9, second: 0.8, vector: 0.7}
    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=lambda pairs: [scores[text] for _, text in pairs],
    )
    result = p.client.post(
        URL,
        json={
            "query": "普通承包商如何安排复训？",
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 200, result.json()
    payload = result.json()
    assert payload["rerank_status"] == "applied"
    assert [hit["preview_text"] for hit in payload["lexical_hits"]] == [first, second]
    assert [(hit["preview_text"], hit["vector_rank"]) for hit in payload["hits"]] == [
        (first, None),
        (vector, 1),
    ]


@pytest.mark.parametrize("invalid", [[], [float("nan"), 1.0]])
def test_hybrid_rerank_failure_is_explicit_and_keeps_fused_order(hybrid_preview, invalid):
    p = hybrid_preview
    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=lambda _: invalid,
    )
    result = p.client.post(
        URL,
        json={
            "query": QUESTION,
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 200, result.json()
    assert result.json()["rerank_status"] == "failed"
    assert result.json()["hits"][0]["lexical_rank"] == 1


def test_hybrid_rerank_respects_a_unique_declared_subject(hybrid_preview):
    p = hybrid_preview
    child = "星远（南城）设备厂成立于2023年。是星远装备股份有限公司（以下简称“星远”）的子公司。"
    parent = "星远装备股份有限公司成立于1996年。"
    p.vector.upsert(
        "collection-release-12",
        [
            VectorRecord(id="chunk-collection-release-12", text=parent, metadata=p.metadata),
            VectorRecord(id="vector-only", text=child, metadata=p.metadata),
        ],
    )
    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=lambda pairs: [float(text == child) for _, text in pairs],
    )
    result = p.client.post(
        URL,
        json={
            "query": "介绍一下星远？",
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 200, result.json()
    payload = result.json()
    assert payload["rerank_status"] == "applied"
    assert [hit["preview_text"] for hit in payload["hits"]] == [parent, child]
    assert payload["hits"][0]["focus_text"] == parent


def test_hybrid_returns_fused_results_when_rerank_runs_out_of_budget(hybrid_preview, monkeypatch):
    p = hybrid_preview
    monkeypatch.setattr(preview_api, "_timeout_seconds", 3.5)
    started, release, finished = Event(), Event(), Event()

    def slow_score(pairs):
        started.set()
        try:
            assert release.wait(7), "test must release reranker"
            return [1.0] * len(pairs)
        finally:
            finished.set()

    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=slow_score,
    )
    try:
        result = p.client.post(
            URL,
            json={
                "query": QUESTION,
                "expected_release_id": p.release,
                "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
            },
        )
        assert started.is_set() and not finished.is_set()
        assert result.status_code == 200, result.json()
        payload = result.json()
        assert payload["rerank_status"] == "failed"
        assert payload["hits"][0]["lexical_rank"] == 1
        assert any(hit["vector_rank"] for hit in payload["hits"])
    finally:
        release.set()
        assert not started.is_set() or finished.wait(2)


def test_hybrid_revocation_during_local_rerank_cannot_deliver(hybrid_preview):
    p = hybrid_preview

    def revoke(pairs):
        p.model_service.current_actor.return_value = replace(p.actor, authorization_revision=2)
        return [0.8] * len(pairs)

    p.container.local_retrieval_preview_reranker = CrossEncoderReranker(
        CrossEncoderConfig(model_path="unused"),
        scorer=revoke,
    )
    result = p.client.post(
        URL,
        json={
            "query": QUESTION,
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 403
    assert "hits" not in result.json()


@pytest.mark.parametrize(
    ("condition", "status", "code"),
    [
        ("off", 503, "KB_RETRIEVAL_PREVIEW_COMPARISON_UNAVAILABLE"),
        ("recipient_changed", 409, "KB_RETRIEVAL_PREVIEW_CHANGED"),
        ("revoked", 403, "KB_RETRIEVAL_PREVIEW_EGRESS_DENIED"),
        ("sensitive_input", 403, "KB_RETRIEVAL_PREVIEW_EGRESS_DENIED"),
        ("audit_failed", 503, "KB_RETRIEVAL_PREVIEW_UNAVAILABLE"),
    ],
)
def test_hybrid_preview_denies_before_transport_and_preserves_local(
    hybrid_preview, monkeypatch, condition, status, code
):
    p = hybrid_preview
    request = {
        "query": QUESTION,
        "expected_release_id": p.release,
        "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
    }
    if condition == "off":
        monkeypatch.setenv("FF_V2_KB_RETRIEVAL_PREVIEW_HYBRID_V1", "false")
        get_settings.cache_clear()
        assert p.client.get(URL).json()["comparison"] is None
    elif condition == "recipient_changed":
        p.model_service.store.get_release.return_value["connections"][0]["credential_revision"] = 2
    elif condition == "revoked":
        p.model_service.current_actor.return_value = replace(
            p.actor,
            capability_keys=p.actor.capability_keys - {"network.external_model.use"},
        )
    elif condition == "sensitive_input":
        request["query"] = "password=synthetic-example"
    else:
        monkeypatch.setattr(
            preview_api.SQLiteNetworkPolicyStore,
            "record_decision",
            Mock(side_effect=RuntimeError()),
        )
    rejected = p.client.post(URL, json=request)
    assert rejected.status_code == status, rejected.json()
    assert rejected.json()["detail"]["code"] == code
    assert p.transport.calls == []
    request.pop("comparison_ref")
    local = p.client.post(URL, json=request)
    assert local.status_code == 200, local.json()
    assert local.json()["method"] == "local_lexical"


def test_hybrid_preview_reports_model_error_without_a_lexical_success(hybrid_preview):
    p = hybrid_preview
    p.transport.responses = {"error": {"message": "synthetic model failure"}}
    result = p.client.post(
        URL,
        json={
            "query": QUESTION,
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 503
    assert result.json() == {"detail": {"code": "KB_RETRIEVAL_PREVIEW_EMBEDDING_UNAVAILABLE"}}


def test_hybrid_preview_reports_embedding_timeout_separately(hybrid_preview):
    from app.infrastructure.governed_http import ProviderRequestFailed

    p = hybrid_preview
    p.transport.responses = ProviderRequestFailed("MODEL_PROVIDER_TIMEOUT")
    result = p.client.post(
        URL,
        json={
            "query": QUESTION,
            "expected_release_id": p.release,
            "comparison_ref": p.client.get(URL).json()["comparison"]["ref"],
        },
    )
    assert result.status_code == 504
    assert result.json() == {"detail": {"code": "KB_RETRIEVAL_PREVIEW_TIMEOUT"}}


def test_hybrid_preview_flag_has_safe_default_and_configuration_mirrors():
    field = "kb_retrieval_preview_hybrid_v1"
    switch = f"FF_V2_{field.upper()}"
    root = Path(__file__).resolve().parents[4]
    assert FeatureFlags.model_fields[field].default is False
    assert f"{switch}=false" in (root / ".env.example").read_text(encoding="utf-8").splitlines()
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"][field] is False
    local = yaml.safe_load(
        configuration_surface_path(root, "apps/api/config/application.local.yaml").read_text(
            encoding="utf-8"
        )
    )
    values = [
        line.partition("=")[2].strip()
        for line in configuration_surface_path(root, ".env")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.startswith(f"{switch}=")
    ]
    assert len(values) == 1
    assert local["feature_flags"][field] is (values[0].lower() == "true")


def test_preview_distinguishes_no_hit_from_unavailable_or_denied(preview):
    payload = {"query": "完全无匹配项", "expected_release_id": preview.release}
    response = preview.client.post(URL, json=payload)
    assert response.status_code == 200 and response.json()["hits"] == []
    preview.guard.require_access.side_effect = KnowledgeBaseRealtimeAccessDenied(
        "KNOWLEDGE_BASE_ACCESS_REVOKED"
    )
    response = preview.client.post(URL, json=payload)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "KB_RETRIEVAL_PREVIEW_DENIED"
    assert "hits" not in response.json()


def test_preview_refuses_foreign_kb_and_changed_release_before_read(preview):
    payload = {"query": QUESTION, "expected_release_id": "older-release"}
    assert preview.client.post(URL.replace("kb-a", "kb-b"), json=payload).status_code == 403
    assert preview.source.calls == []
    response = preview.client.post(URL, json=payload)
    assert response.status_code == 409
    preview.guard.require_access.assert_not_called()
    preview.sink.record_audit.assert_not_called()


def test_preview_refuses_revocation_during_retrieval_and_audit_failure(preview):
    payload = {"query": QUESTION, "expected_release_id": preview.release}
    preview.guard.require_access.side_effect = [
        None,
        KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED"),
    ]
    revoked = preview.client.post(URL, json=payload)
    assert revoked.status_code == 403 and "hits" not in revoked.json()
    preview.guard.require_access.side_effect = None
    preview.sink.record_audit.side_effect = RuntimeError("audit write failed")
    unavailable = preview.client.post(URL, json=payload)
    assert unavailable.status_code == 503 and "hits" not in unavailable.json()


def test_preview_rejects_extra_scope_fields_and_flag_off(preview, monkeypatch):
    payload = {"query": QUESTION, "expected_release_id": preview.release}
    assert preview.client.post(URL, json={**payload, "kb_ids": ["kb-a", "kb-b"]}).status_code == 422
    assert preview.client.post(URL, json={**payload, "query": "  "}).status_code == 422
    preview.source.calls.clear()
    monkeypatch.setenv("FF_V2_KB_RETRIEVAL_PREVIEW_V1", "false")
    get_settings.cache_clear()
    assert preview.client.get(URL).status_code == 503
    assert preview.client.post(URL, json=payload).status_code == 503
    assert preview.source.calls == []


def test_preview_reports_unavailable_index_separately_from_no_hit(preview):
    preview.container.knowledge_base_candidate_artifact_reader.get_document_index_artifact = Mock(
        side_effect=CandidateIndexBuildError("DOCUMENT_INDEX_ARTIFACT_UNAVAILABLE")
    )
    response = preview.client.get(URL)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "KB_RETRIEVAL_PREVIEW_INDEX_UNAVAILABLE"


def test_preview_abandons_late_result_without_releasing_an_active_worker_slot(preview, monkeypatch):
    release_worker = Event()
    started = Event()

    def read(*_):
        started.set()
        release_worker.wait(2)
        return SimpleNamespace(artifact_hash="a" * 64, model_access_embedding_snapshot=None)

    preview.container.knowledge_base_candidate_artifact_reader.get_document_index_artifact = read
    monkeypatch.setattr(preview_api, "_timeout_seconds", 0.25)
    try:
        response = preview.client.get(URL)
        assert started.is_set()
        assert response.status_code == 504
        assert response.json()["detail"]["code"] == "KB_RETRIEVAL_PREVIEW_TIMEOUT"
        assert preview_api._slots.acquire(blocking=False)
        try:
            assert not preview_api._slots.acquire(blocking=False)
        finally:
            preview_api._slots.release()
    finally:
        release_worker.set()
