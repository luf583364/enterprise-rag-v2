from __future__ import annotations

import pytest

from app.application.runtime_snapshot_provider import (
    RuntimeSnapshotProvider,
    RuntimeSnapshotUnavailable,
)
from app.application.knowledge_scope_registry_provider import (
    ActiveKnowledgeScopeRegistryProvider,
)
from app.core.app_config import AppConfig
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry


def test_runtime_snapshot_freezes_six_server_versions_deterministically() -> None:
    provider = _provider()

    first = provider.freeze()
    second = provider.freeze()

    assert first == second
    assert first.release_id == "release-1"
    assert first.configuration_version.startswith("configuration.sha256:")
    assert first.capability_registry_version.startswith("capability-registry.sha256:")
    assert first.standard_business_model_version == "standard-business-model.v1"
    assert first.data_profile_version.startswith("data-profile.sha256:")
    assert first.source_binding_version.startswith("source-binding.sha256:")


@pytest.mark.parametrize(
    "case",
    [
        "release",
        "capabilities",
        "bindings",
        "data_profile",
        "business_model",
    ],
)
def test_runtime_snapshot_missing_mandatory_source_fails_closed(case: str) -> None:
    kwargs = {
        "release_id": "release-1",
        "app_config": _app_config(),
        "registry": _registry(),
        "standard_business_model_version": "standard-business-model.v1",
    }
    if case == "release":
        kwargs["release_id"] = None
    elif case == "capabilities":
        kwargs["registry"] = AgentRunRegistry(sources=_registry().sources)
    elif case == "bindings":
        kwargs["registry"] = AgentRunRegistry(roles=_registry().roles)
    elif case == "data_profile":
        kwargs["app_config"] = AppConfig(analytics={})
    elif case == "business_model":
        kwargs["standard_business_model_version"] = ""
    provider = RuntimeSnapshotProvider(**kwargs)

    with pytest.raises(RuntimeSnapshotUnavailable):
        provider.freeze()


def test_capability_and_source_binding_versions_use_separate_projections() -> None:
    baseline = _provider().freeze()
    changed_roles = _provider(
        registry=AgentRunRegistry.model_validate(
            {
                **_registry().model_dump(mode="json"),
                "roles": {
                    "admin": {
                        "capabilities": ["knowledge_search", "restricted_replay.read"],
                        "data_policy": {},
                    }
                },
            }
        )
    ).freeze()
    changed_sources = _provider(
        registry=AgentRunRegistry.model_validate(
            {
                **_registry().model_dump(mode="json"),
                "sources": [
                    {"source_id": "kb-2", "source_type": "knowledge", "status": "enabled"}
                ],
            }
        )
    ).freeze()

    assert changed_roles.capability_registry_version != baseline.capability_registry_version
    assert changed_roles.source_binding_version == baseline.source_binding_version
    assert changed_sources.capability_registry_version == baseline.capability_registry_version
    assert changed_sources.source_binding_version != baseline.source_binding_version


def test_dynamic_catalog_changes_source_binding_version_not_capability_version() -> None:
    kb_registry = InMemoryKnowledgeRegistry()
    registry = _registry()
    provider = ActiveKnowledgeScopeRegistryProvider(
        base_registry=registry,
        knowledge_registry=kb_registry,
    )
    runtime = RuntimeSnapshotProvider(
        release_id="release-1",
        app_config=_app_config(),
        registry=registry,
        registry_provider=provider,
    )
    before = runtime.freeze()
    kb_registry.create("kb-new", "New knowledge base")
    after = runtime.freeze()

    assert after.capability_registry_version == before.capability_registry_version
    assert after.source_binding_version != before.source_binding_version


def _provider(*, registry: AgentRunRegistry | None = None) -> RuntimeSnapshotProvider:
    return RuntimeSnapshotProvider(
        release_id="release-1",
        app_config=_app_config(),
        registry=registry or _registry(),
    )


def _app_config() -> AppConfig:
    return AppConfig(
        version=1,
        analytics={
            "source_profile": "validation_snapshot",
            "source_name": "Local validation",
            "source_limitations": ["not realtime"],
            "database_path": "customer-specific-path-is-not-a-data-profile-version",
        },
        retrieval={"retrieval_k": 5},
    )


def _registry() -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {
                "admin": {
                    "capabilities": ["knowledge_search"],
                    "data_policy": {},
                }
            },
            "sources": [
                {"source_id": "kb-1", "source_type": "knowledge", "status": "enabled"}
            ],
            "entities": [],
        }
    )
