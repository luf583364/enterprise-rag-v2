"""P2 wrap-up: persistence-backend selection + V1 embedding env-name reuse."""

from pathlib import Path

import pytest

from app.application.container import (
    build_entity_registry_admin_service,
    build_entity_registry_runtime,
    build_entity_execution_filter_runtime,
    build_persistence_repos,
    build_query_understanding_runtime,
    build_route_plan_clarification_runtime,
    select_query_understanding_runtime,
    validate_query_routing_runtime_dependencies,
)
from app.application.entity_registry_service import EntityDraftChange, EntityRegistryService
from app.domain.entity_registry.models import EntityAlias, EntitySourceBinding
from app.application.knowledge_scope_registry_provider import StaticScopeRegistryProvider
from app.application.versioned_scope_registry_provider import (
    VersionedEntityScopeRegistryProvider,
)
from app.application.entity_execution_filter_compiler import EntityExecutionFilterCompiler
from app.core.config import FeatureFlags, Settings
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.table_facts.models import ApprovedMapping, TableSchemaMappingCandidate
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.infrastructure.persistence.sqlite_repos import SqliteMappingRegistry
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    SqliteEntityRegistryStore,
)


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


def test_entity_registry_requires_sqlite_and_governed_routing_dependencies():
    flags = _query_routing_flags(entity_registry_v1=True)

    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")

    for missing_flag in ("query_envelope_v1", "goal_routing_v1", "authorized_scope_grant"):
        with pytest.raises(RuntimeError, match="Entity Registry v1"):
            validate_query_routing_runtime_dependencies(
                flags.model_copy(
                    update={missing_flag: False, "pending_route_state": False}
                ),
                persistence_backend="sqlite",
            )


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

    assert build_entity_registry_admin_service(
        enabled=False,
        store=None,
        source_registry=registry,
    ) is None
    service = build_entity_registry_admin_service(
        enabled=True,
        store=store,
        source_registry=registry,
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
    assert {
        issue.code for issue in service.validate_current_drafts().blocking_issues
    } == {"SOURCE_NOT_ENABLED", "LOGICAL_FIELD_NOT_APPROVED"}


def test_entity_execution_filter_runtime_is_only_exposed_when_flag_is_on():
    snapshots = object()

    assert build_entity_execution_filter_runtime(enabled=False, snapshots=None) is None
    assert isinstance(
        build_entity_execution_filter_runtime(enabled=True, snapshots=snapshots),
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

    assert select_query_understanding_runtime(
        enabled=False,
        legacy=legacy,
        dedicated=dedicated,
    ) is legacy
    assert select_query_understanding_runtime(
        enabled=True,
        legacy=legacy,
        dedicated=dedicated,
    ) is dedicated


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
