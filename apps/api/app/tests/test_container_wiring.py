"""P2 wrap-up: persistence-backend selection + V1 embedding env-name reuse."""

from pathlib import Path

import pytest

from app.application.container import (
    build_persistence_repos,
    build_route_plan_clarification_runtime,
    validate_query_routing_runtime_dependencies,
)
from app.application.route_clarification_service import RouteClarificationService
from app.core.config import FeatureFlags, Settings
from app.domain.table_facts.models import ApprovedMapping, TableSchemaMappingCandidate
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.infrastructure.persistence.sqlite_repos import SqliteMappingRegistry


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


def test_shadow_only_uses_non_persisting_clarification_runtime():
    service, pending_enabled = build_route_plan_clarification_runtime(
        authoritative=object(),
        shadow_enabled=True,
        main_enabled=False,
        max_attempts=2,
        ttl_seconds=600,
    )

    assert isinstance(service, RouteClarificationService)
    assert pending_enabled is True


def test_main_route_plan_requires_and_reuses_authoritative_clarification():
    authoritative = object()
    service, pending_enabled = build_route_plan_clarification_runtime(
        authoritative=authoritative,
        shadow_enabled=True,
        main_enabled=True,
        max_attempts=2,
        ttl_seconds=600,
    )

    assert service is authoritative
    assert pending_enabled is True
    with pytest.raises(RuntimeError, match="requires bounded pending"):
        build_route_plan_clarification_runtime(
            authoritative=None,
            shadow_enabled=False,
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


def test_route_plan_shadow_requires_observability_but_not_persistent_pending():
    unsafe = _query_routing_flags(
        observability=False,
        pending_route_state=False,
        route_plan_shadow=True,
    )
    with pytest.raises(RuntimeError, match="requires observability"):
        validate_query_routing_runtime_dependencies(unsafe, persistence_backend="memory")

    safe = unsafe.model_copy(update={"observability": True})
    validate_query_routing_runtime_dependencies(safe, persistence_backend="memory")


def test_pending_route_state_requires_sqlite_before_runtime_wiring():
    flags = _query_routing_flags(pending_route_state=True)

    with pytest.raises(RuntimeError, match="requires SQLite"):
        validate_query_routing_runtime_dependencies(flags, persistence_backend="memory")


def _query_routing_flags(**updates) -> FeatureFlags:
    values = {
        "authorized_scope_grant": True,
        "conversation_memory_actions": True,
        "goal_routing_v1": True,
        "observability": True,
        "pending_route_state": True,
        "query_envelope_v1": True,
        "route_plan_shadow": False,
        "route_plan_v1": False,
        "shared_context_tool": True,
    }
    values.update(updates)
    return FeatureFlags(_env_file=None, **values)
