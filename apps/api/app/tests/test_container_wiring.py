"""P2 wrap-up: persistence-backend selection + V1 embedding env-name reuse."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.application.bootstrap.container import (
    Container,
    build_entity_registry_admin_service,
    build_entity_registry_runtime,
    build_entity_execution_filter_runtime,
    build_persistence_repos,
    build_query_understanding_runtime,
    build_route_plan_clarification_runtime,
    select_query_understanding_runtime,
    validate_query_routing_runtime_dependencies,
)
from app.application.data_services.entity_registry_service import (
    EntityDraftChange,
    EntityRegistryService,
)
from app.application.data_services.entity_registry_approval_catalog import (
    DenyAllEntityRegistryFields,
)
from app.domain.entity_registry.models import EntityAlias, EntitySourceBinding
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
    V2GrantBackedKnowledgeScopeRegistryProvider,
)
from app.application.query_routing.versioned_scope_registry_provider import (
    VersionedEntityScopeRegistryProvider,
)
from app.application.execution.entity_execution_filter_compiler import EntityExecutionFilterCompiler
from app.core.config import FeatureFlags, Settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.table_facts.models import ApprovedMapping, TableSchemaMappingCandidate
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.infrastructure.persistence.sqlite_repos import SqliteMappingRegistry
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    SqliteEntityRegistryStore,
)
from app.infrastructure.persistence.sqlite_knowledge_base_change_store import (
    SqliteKnowledgeBaseChangeStore,
)
from app.application.knowledge_base.knowledge_base_change_service import KnowledgeBaseChangeService
from app.application.knowledge_base.knowledge_base_operations_service import (
    KnowledgeBaseOperationsService,
)
from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
    FileSystemProfileIndexArtifactStore,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    KnowledgeBaseProfileIndexBuilder,
)
from app.application.query_routing.knowledge_base_semantic_selector import (
    KnowledgeBaseSemanticSelector,
)
from app.application.ingestion.index_rebuild_service import KnowledgeBaseCandidateIndexBuilder
from app.application.knowledge_base.embedding_snapshot_readiness import (
    KnowledgeBaseEmbeddingSnapshotReadiness,
)
from app.application.knowledge_base.knowledge_base_release_builder import (
    KnowledgeBaseReleaseBuilder,
)
from app.application.knowledge_base.knowledge_base_release_service import (
    KnowledgeBaseReleaseService,
)
from app.application.knowledge_base.knowledge_base_release_validator import (
    KnowledgeBaseReleaseValidator,
)
from app.infrastructure.persistence.sqlite_knowledge_base_version_store import (
    SqliteKnowledgeBaseVersionStore,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.query_routing.eligible_knowledge_base_resolver import (
    EligibleKnowledgeBaseResolver,
)
from app.application.knowledge_base.knowledge_base_snapshot_artifact_resolver import (
    DescriptorKnowledgeBaseSnapshotArtifactResolver,
)
from app.application.evidence.knowledge_base_evidence_membership import (
    ExactKnowledgeBaseEvidenceMembershipVerifier,
)
from app.infrastructure.persistence.sqlite_authorized_knowledge_base_snapshot_source import (
    SqliteAuthorizedKnowledgeBaseSnapshotSource,
)
from app.infrastructure.storage.file_store import FileStore


def test_persistence_defaults_to_memory():
    registry, review, repo = build_persistence_repos("memory", "")
    assert isinstance(registry, InMemoryMappingRegistry)


def test_persistence_sqlite_backend_is_durable(tmp_path: Path):
    url = f"sqlite:///{tmp_path / 'app.db'}"
    registry, _review, _repo = build_persistence_repos("sqlite", url)
    assert isinstance(registry, SqliteMappingRegistry)
    registry.save(
        ApprovedMapping(
            mapping_id="m1",
            parser_family="xlsx",
            signature_hash="s1",
            candidate=TableSchemaMappingCandidate(),
        )
    )
    # a fresh wiring on the same file (process restart) still sees the mapping
    registry2, _r2, _f2 = build_persistence_repos("sqlite", url)
    assert registry2.get("s1", "xlsx") is not None


def test_embedding_api_key_reuses_v1_env_name(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "v1-key")
    settings = Settings(_env_file=None)
    assert settings.embedding_zhipu_api_key == "v1-key"


def test_local_embedding_path_reuses_v1_env_name(monkeypatch):
    monkeypatch.setenv("LOCAL_EMBEDDING_PATH", "/models/bge-small-zh-v1.5")
    settings = Settings(_env_file=None)
    assert settings.embedding_local_model_name == "/models/bge-small-zh-v1.5"


def test_main_route_plan_requires_and_reuses_authoritative_clarification():
    authoritative = object()
    service, pending_enabled = build_route_plan_clarification_runtime(
        authoritative=authoritative,
        main_enabled=True,
        max_attempts=2,
        ttl_seconds=600,
    )

    assert service is authoritative
    assert pending_enabled is True
    with pytest.raises(RuntimeError, match="requires bounded pending"):
        build_route_plan_clarification_runtime(
            authoritative=None,
            main_enabled=True,
            max_attempts=2,
            ttl_seconds=600,
        )


@pytest.mark.parametrize(
    "missing_flag",
    [
        "authorized_scope_grant",
        "conversation_memory_actions",
        "goal_routing_v1",
        "pending_route_state",
        "query_envelope_v1",
        "shared_context_tool",
    ],
)
def test_route_plan_main_fails_closed_before_provider_construction(missing_flag):
    flags = _query_routing_flags(route_plan_v1=True).model_copy(update={missing_flag: False})

    with pytest.raises(RuntimeError):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_pending_route_state_requires_sqlite_before_runtime_wiring():
    flags = _query_routing_flags(pending_route_state=True)

    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")


@pytest.mark.parametrize(
    "missing_flag",
    [
        "authorized_scope_grant",
        "goal_routing_v1",
        "route_plan_v1",
    ],
)
def test_attachment_full_text_primary_requires_complete_governed_chain(missing_flag):
    flags = _query_routing_flags(
        chat_api=True,
        chat_attachments_v1=True,
        chat_attachment_full_text_analysis_v1=True,
        route_plan_v1=True,
        server_session_memory=True,
    ).model_copy(update={missing_flag: False})

    with pytest.raises(RuntimeError, match="attachment full-text analysis missing dependencies"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_entity_registry_requires_sqlite_and_governed_routing_dependencies():
    flags = _query_routing_flags(entity_registry_v1=True)

    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")

    for missing_flag in ("query_envelope_v1", "goal_routing_v1", "authorized_scope_grant"):
        with pytest.raises(RuntimeError, match="Entity Registry v1"):
            validate_query_routing_runtime_dependencies(
                flags.model_copy(update={missing_flag: False, "pending_route_state": False}),
                persistence_backend="sqlite",
            )


def test_sales_customer_binding_requires_entity_registry_runtime():
    flags = _query_routing_flags(entity_registry_sales_customer_binding_v1=True)

    with pytest.raises(RuntimeError, match="sales-customer binding requires entity_registry_v1"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_entity_registry_runtime_flag_off_preserves_exact_base_provider():
    base = object()

    store, active = build_entity_registry_runtime(
        enabled=False,
        base_provider=base,
        session_factory=None,
    )

    assert store is None
    assert active is base


def test_entity_registry_runtime_flag_on_wraps_base_with_sqlite_store():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    base = StaticScopeRegistryProvider(AgentRunRegistry())

    store, active = build_entity_registry_runtime(
        enabled=True,
        base_provider=base,
        session_factory=make_session_factory(engine),
    )

    assert isinstance(store, SqliteEntityRegistryStore)
    assert isinstance(active, VersionedEntityScopeRegistryProvider)


def test_entity_registry_admin_service_is_flag_bound_and_field_fail_closed():
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    store = SqliteEntityRegistryStore(make_session_factory(engine))
    registry = AgentRunRegistry()

    assert (
        build_entity_registry_admin_service(
            enabled=False,
            store=None,
            source_registry=registry,
            fields=DenyAllEntityRegistryFields(),
        )
        is None
    )
    service = build_entity_registry_admin_service(
        enabled=True,
        store=store,
        source_registry=registry,
        fields=DenyAllEntityRegistryFields(),
    )

    assert isinstance(service, EntityRegistryService)
    service.create_draft(
        EntityDraftChange(
            entity_id="entity-test",
            canonical_name="Test Product",
            entity_type="product",
            aliases=(EntityAlias(value="Test"),),
            source_bindings=(
                EntitySourceBinding(
                    source_id="unregistered-source",
                    logical_field_ref="product.logical_code",
                    match_value="TEST",
                ),
            ),
            enabled=True,
        ),
        actor_id="admin",
    )
    assert {issue.code for issue in service.validate_current_drafts().blocking_issues} == {
        "SOURCE_NOT_ENABLED",
        "LOGICAL_FIELD_NOT_APPROVED",
    }


def test_entity_execution_filter_runtime_is_only_exposed_when_flag_is_on():
    snapshots = object()

    assert (
        build_entity_execution_filter_runtime(
            enabled=False,
            snapshots=None,
            fields=DenyAllEntityRegistryFields(),
        )
        is None
    )
    assert isinstance(
        build_entity_execution_filter_runtime(
            enabled=True,
            snapshots=snapshots,
            fields=DenyAllEntityRegistryFields(),
        ),
        EntityExecutionFilterCompiler,
    )


@pytest.mark.parametrize("missing_flag", ["query_envelope_v1", "goal_routing_v1"])
def test_query_understanding_brain_requires_governed_routing_prerequisites(
    missing_flag,
):
    flags = FeatureFlags(
        _env_file=None,
        query_understanding_brain_v1=True,
        query_envelope_v1=missing_flag != "query_envelope_v1",
        goal_routing_v1=missing_flag != "goal_routing_v1",
    )

    with pytest.raises(RuntimeError, match="Query Understanding Brain"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


@pytest.mark.parametrize(
    "missing_flag",
    [
        "authorized_scope_grant",
        "goal_routing_v1",
        "pending_route_state",
        "query_envelope_v1",
        "query_understanding_brain_v1",
        "route_plan_v1",
    ],
)
def test_unified_chat_ingress_fails_closed_without_governed_prerequisites(missing_flag):
    flags = _query_routing_flags(
        route_plan_v1=True,
        query_understanding_brain_v1=True,
        unified_chat_ingress_v1=True,
    ).model_copy(update={missing_flag: False})

    with pytest.raises(RuntimeError):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")


def test_query_understanding_brain_switch_selects_dedicated_or_legacy_instance():
    legacy = object()
    dedicated = object()

    assert (
        select_query_understanding_runtime(
            enabled=False,
            legacy=legacy,
            dedicated=dedicated,
        )
        is legacy
    )
    assert (
        select_query_understanding_runtime(
            enabled=True,
            legacy=legacy,
            dedicated=dedicated,
        )
        is dedicated
    )


def test_disabled_query_understanding_brain_does_not_construct_dedicated_provider():
    calls = 0
    legacy = object()

    def dedicated_factory():
        nonlocal calls
        calls += 1
        return object()

    dedicated, active = build_query_understanding_runtime(
        enabled=False,
        legacy=legacy,
        dedicated_factory=dedicated_factory,
    )

    assert dedicated is None
    assert active is legacy
    assert calls == 0


def test_enabled_query_understanding_brain_constructs_and_selects_once():
    calls = 0
    dedicated = object()

    def dedicated_factory():
        nonlocal calls
        calls += 1
        return dedicated

    built, active = build_query_understanding_runtime(
        enabled=True,
        legacy=object(),
        dedicated_factory=dedicated_factory,
    )

    assert built is active is dedicated
    assert calls == 1


def test_enabled_query_understanding_brain_fails_closed_without_provider():
    with pytest.raises(RuntimeError, match="provider unavailable"):
        select_query_understanding_runtime(
            enabled=True,
            legacy=object(),
            dedicated=None,
        )


def test_document_availability_preserves_flag_off_legacy_state():
    container = object.__new__(Container)
    container.kb_registry = {"kb-a": object()}
    container.file_store = SimpleNamespace(is_enabled=lambda _kb, _document: True)
    container.knowledge_base_release_pipeline_enabled = False
    container.knowledge_base_change_store = None

    assert container.document_available("kb-a", "doc-a") is True
    assert container.document_available("removed", "doc-a") is False


@pytest.mark.parametrize(
    ("kb_id", "document_id"),
    [
        ("", "doc-a"),
        (" \t", "doc-a"),
        (None, "doc-a"),
        (7, "doc-a"),
        ("kb-a", ""),
        ("kb-a", " \t"),
        ("kb-a", None),
        ("kb-a", 7),
    ],
)
def test_document_availability_rejects_invalid_ids_before_any_store_call(kb_id, document_id):
    calls = []

    def legacy_available(_kb, _document):
        calls.append("file_store")
        return True

    def inspect_state(_kb, _document):
        calls.append("change_store")
        raise AssertionError("invalid identifiers must not reach stores")

    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=legacy_available)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=inspect_state
    )

    assert container.document_available(kb_id, document_id) is False
    assert calls == []


@pytest.mark.parametrize(
    ("access", "expected"),
    [
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="legacy",
                kb_emergency_disabled=False,
                document_status="missing",
                document_emergency_disabled=False,
            ),
            True,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="release_v1",
                kb_emergency_disabled=False,
                document_status="missing",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="release_v1",
                kb_emergency_disabled=False,
                document_status="active",
                document_emergency_disabled=False,
            ),
            True,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state=None,
                kb_emergency_disabled=False,
                document_status="active",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="future_v2",
                kb_emergency_disabled=False,
                document_status="active",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="release_v1",
                kb_emergency_disabled=False,
                document_status="tombstoned",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="deleted",
                migration_state="legacy",
                kb_emergency_disabled=False,
                document_status="missing",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="legacy",
                kb_emergency_disabled=True,
                document_status="missing",
                document_emergency_disabled=False,
            ),
            False,
        ),
        (
            SimpleNamespace(
                kb_status="active",
                migration_state="release_v1",
                kb_emergency_disabled=False,
                document_status="active",
                document_emergency_disabled=True,
            ),
            False,
        ),
    ],
)
def test_document_availability_applies_live_release_state(access, expected):
    access.kb_id = "kb-a"
    access.document_id = "doc-a"
    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=lambda _kb, _document: True)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=lambda _kb, _document: access
    )

    assert container.document_available("kb-a", "doc-a") is expected


@pytest.mark.parametrize(
    ("document_status", "legacy_enabled", "expected"),
    [
        ("active", False, True),
        ("missing", True, False),
    ],
)
def test_release_v1_document_admission_is_authoritative_over_legacy_file_state(
    document_status, legacy_enabled, expected
):
    access = SimpleNamespace(
        kb_id="kb-a",
        document_id="doc-a",
        kb_status="active",
        migration_state="release_v1",
        kb_emergency_disabled=False,
        document_status=document_status,
        document_emergency_disabled=False,
    )
    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=lambda _kb, _document: legacy_enabled)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=lambda _kb, _document: access
    )

    assert container.document_available("kb-a", "doc-a") is expected


def test_release_v1_active_document_does_not_read_failing_legacy_file_store():
    access = SimpleNamespace(
        kb_id="kb-a",
        document_id="doc-a",
        kb_status="active",
        migration_state="release_v1",
        kb_emergency_disabled=False,
        document_status="active",
        document_emergency_disabled=False,
    )

    def legacy_unavailable(_kb, _document):
        raise RuntimeError("legacy file state must not be read")

    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=legacy_unavailable)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=lambda _kb, _document: access
    )

    assert container.document_available("kb-a", "doc-a") is True


def test_document_availability_rejects_cross_scope_control_state():
    access = SimpleNamespace(
        kb_id="kb-other",
        document_id="doc-a",
        kb_status="active",
        migration_state="release_v1",
        kb_emergency_disabled=False,
        document_status="active",
        document_emergency_disabled=False,
    )
    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=lambda _kb, _document: True)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=lambda _kb, _document: access
    )

    assert container.document_available("kb-a", "doc-a") is False


def test_document_availability_fails_closed_when_control_state_cannot_be_read():
    def unavailable(_kb, _document):
        raise RuntimeError("database path and secret must not escape")

    container = object.__new__(Container)
    container.file_store = SimpleNamespace(is_enabled=lambda _kb, _document: True)
    container.knowledge_base_release_pipeline_enabled = True
    container.knowledge_base_change_store = SimpleNamespace(
        inspect_document_admission_state=unavailable
    )

    assert container.document_available("kb-a", "doc-a") is False


def test_release_pipeline_wires_sqlite_store_and_service(tmp_path: Path):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'state.db'}",
        _env_file=None,
    )
    runtime_settings = SimpleNamespace(
        **settings.model_dump(),
        flags=FeatureFlags(_env_file=None, knowledge_base_release_pipeline=True),
    )
    revision_store = FileStore(tmp_path / "raw")

    with (
        patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings),
        patch("app.application.bootstrap.container.FileStore", return_value=revision_store),
    ):
        container = Container()

    assert container.knowledge_base_release_pipeline_enabled is True
    assert isinstance(container.knowledge_base_change_store, SqliteKnowledgeBaseChangeStore)
    assert isinstance(container.knowledge_base_change_service, KnowledgeBaseChangeService)
    assert isinstance(container.knowledge_base_version_store, SqliteKnowledgeBaseVersionStore)
    assert isinstance(
        container.knowledge_base_profile_index_artifact_store,
        FileSystemProfileIndexArtifactStore,
    )
    assert isinstance(
        container.knowledge_base_profile_index_builder,
        KnowledgeBaseProfileIndexBuilder,
    )
    assert isinstance(container.knowledge_base_release_validator, KnowledgeBaseReleaseValidator)
    assert isinstance(container.knowledge_base_release_service, KnowledgeBaseReleaseService)
    assert isinstance(
        container.knowledge_base_candidate_index_builder,
        KnowledgeBaseCandidateIndexBuilder,
    )
    assert isinstance(
        container.embedding_snapshot_readiness,
        KnowledgeBaseEmbeddingSnapshotReadiness,
    )
    assert isinstance(container.knowledge_base_release_builder, KnowledgeBaseReleaseBuilder)
    assert isinstance(container.knowledge_base_operations_service, KnowledgeBaseOperationsService)
    assert (
        container.knowledge_base_operations_service._profile_index_builder
        is container.knowledge_base_profile_index_builder
    )
    assert (
        container.knowledge_base_operations_service._profile_index_embedding_fingerprint
        == container.knowledge_base_workflow_embedding_fingerprint
    )
    assert container.knowledge_base_workflow_embedding_fingerprint
    assert (
        container.knowledge_base_operations_service._candidate_index_builder
        is container.knowledge_base_candidate_index_builder
    )
    assert (
        container.knowledge_base_operations_service._document_artifact_reader
        is container.knowledge_base_candidate_artifact_reader
    )
    assert (
        container.knowledge_base_operations_service._release_builder
        is container.knowledge_base_release_builder
    )


def test_resource_authorization_runtime_wires_v2_provider_only_in_isolated_enforce_mode(
    tmp_path: Path,
):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'authorization-state.db'}",
        _env_file=None,
    )
    flags = _query_routing_flags(
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="enforce",
    )
    runtime_settings = SimpleNamespace(**settings.model_dump(), flags=flags)

    with patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings):
        enforce = Container()

    assert enforce.resource_authorization_runtime_mode == "enforce"
    assert isinstance(
        enforce.scope_registry_provider,
        V2GrantBackedKnowledgeScopeRegistryProvider,
    )
    assert enforce.resource_authorization_runtime_service._mode == "enforce"

    rollback_flags = _query_routing_flags(
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="shadow",
    )
    rollback_settings = SimpleNamespace(**settings.model_dump(), flags=rollback_flags)
    with patch("app.application.bootstrap.container.get_settings", return_value=rollback_settings):
        shadow = Container()

    assert shadow.resource_authorization_runtime_mode == "shadow"
    assert not isinstance(
        shadow.scope_registry_provider,
        V2GrantBackedKnowledgeScopeRegistryProvider,
    )
    assert shadow.resource_authorization_runtime_service._mode == "shadow"


@pytest.mark.parametrize("automatic_record_binding", [False, True])
def test_snapshot_pinning_wires_only_pinned_runtime_dependencies(
    tmp_path: Path, automatic_record_binding: bool
):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'state.db'}",
        _env_file=None,
    )
    flags = _query_routing_flags(
        route_plan_v1=True,
        authorized_resource_routing=True,
        dynamic_kb_scope_catalog=True,
        knowledge_base_release_pipeline=True,
        knowledge_base_snapshot_pinning=True,
        automatic_record_source_binding_v1=automatic_record_binding,
        document_rag_primary_v1=True,
        analysis_directive_v1=True,
        delivery_view_model_v1=True,
    )
    runtime_settings = SimpleNamespace(
        **settings.model_dump(),
        flags=flags,
    )
    revision_store = FileStore(tmp_path / "raw")

    with (
        patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings),
        patch("app.application.bootstrap.container.FileStore", return_value=revision_store),
    ):
        container = Container()

    assert container.knowledge_base_snapshot_pinning_enabled is True
    assert (
        container.goal_routing_service._automatic_record_source_binding_enabled
        is automatic_record_binding
    )
    assert container.goal_routing_service._registered_record_query_types == frozenset(
        item.query_type for item in container.query_catalog.all()
    )
    assert container.db_service._catalog is container.query_catalog
    assert isinstance(
        container.authorized_knowledge_base_snapshot_source,
        SqliteAuthorizedKnowledgeBaseSnapshotSource,
    )
    assert isinstance(
        container.authorized_knowledge_base_snapshot_service,
        AuthorizedKnowledgeBaseSnapshotService,
    )
    assert isinstance(
        container.knowledge_base_snapshot_artifact_resolver,
        DescriptorKnowledgeBaseSnapshotArtifactResolver,
    )
    assert isinstance(
        container.eligible_knowledge_base_resolver,
        EligibleKnowledgeBaseResolver,
    )
    assert (
        container.retrieval_service._knowledge_base_artifact_resolver
        is container.knowledge_base_snapshot_artifact_resolver
    )
    assert isinstance(
        container.knowledge_base_evidence_membership_verifier,
        ExactKnowledgeBaseEvidenceMembershipVerifier,
    )
    primary_execution = container.document_rag_primary_runtime._analysis._execution_evidence
    assert (
        primary_execution._knowledge_base_evidence_membership_verifier
        is container.knowledge_base_evidence_membership_verifier
    )
    assert primary_execution._require_knowledge_base_evidence_membership is True
    assert container.authorized_resource_routing_service._snapshot_pinning_enabled is True
    assert container.authorized_resource_routing_service._knowledge_bases is None
    assert container.authorized_resource_routing_service._index_version_for_kb is None
    assert (
        container.authorized_resource_routing_service._eligible_knowledge_base_resolver
        is container.eligible_knowledge_base_resolver
    )


def test_semantic_routing_wires_builder_and_reader_without_profile_chat_rerank(
    tmp_path: Path,
):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'semantic-state.db'}",
        _env_file=None,
    )
    flags = _query_routing_flags(
        route_plan_v1=True,
        authorized_resource_routing=True,
        dynamic_kb_scope_catalog=True,
        knowledge_base_release_pipeline=True,
        knowledge_base_snapshot_pinning=True,
        knowledge_base_semantic_routing_v1=True,
        document_rag_primary_v1=True,
        analysis_directive_v1=True,
        delivery_view_model_v1=True,
    )
    runtime_settings = SimpleNamespace(**settings.model_dump(), flags=flags)
    embedding = _SemanticEmbedding()

    with (
        patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings),
        patch(
            "app.application.bootstrap.container.FileStore",
            return_value=FileStore(tmp_path / "raw"),
        ),
        patch(
            "app.application.bootstrap.container.build_embedding_provider",
            return_value=embedding,
        ),
    ):
        container = Container()

    assert container.knowledge_base_profile_index_builder._embedding_provider is embedding
    assert isinstance(container.knowledge_base_semantic_selector, KnowledgeBaseSemanticSelector)
    assert container.knowledge_base_reranker is None
    routing = container.authorized_resource_routing_service
    assert routing._semantic_routing_enabled is True
    assert routing._semantic_selector is container.knowledge_base_semantic_selector


def test_snapshot_pinning_off_does_not_construct_snapshot_runtime(tmp_path: Path):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'state.db'}",
        _env_file=None,
    )
    runtime_settings = SimpleNamespace(
        **settings.model_dump(),
        flags=FeatureFlags(_env_file=None),
    )

    with patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings):
        container = Container()

    assert container.knowledge_base_snapshot_pinning_enabled is False
    assert container.authorized_knowledge_base_snapshot_source is None
    assert container.authorized_knowledge_base_snapshot_service is None
    assert container.knowledge_base_snapshot_artifact_resolver is None
    assert container.eligible_knowledge_base_resolver is None
    assert container.knowledge_base_evidence_membership_verifier is None
    assert container.knowledge_base_operations_service is None
    assert container.knowledge_base_profile_index_builder is None
    assert container.knowledge_base_candidate_index_builder is None
    assert container.knowledge_base_release_builder is None


def _query_routing_flags(**updates) -> FeatureFlags:
    values = {
        "authorized_scope_grant": True,
        "conversation_memory_actions": True,
        "goal_routing_v1": True,
        "observability": True,
        "pending_route_state": True,
        "query_envelope_v1": True,
        "route_plan_v1": False,
        "shared_context_tool": True,
    }
    values.update(updates)
    return FeatureFlags(_env_file=None, **values)


class _SemanticEmbedding:
    fingerprint = "semantic-test-embedding-v1"

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _text in texts]

    def embed_query(self, _text):
        return [1.0, 0.0]


class _RerankGenerator:
    def generate(self, _prompt, _evidence, **_kwargs):
        return '{"selections":[]}'

    def stream_generate(self, _prompt, _evidence, **_kwargs):
        yield ""
