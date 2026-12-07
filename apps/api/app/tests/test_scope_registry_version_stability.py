"""Authority equality must survive deepcopy, serialization and process restart."""

import json
import os
import subprocess
import sys

import pytest

from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.query_routing.scope_registry_provider import source_binding_version


def _registry() -> AgentRunRegistry:
    return AgentRunRegistry(
        roles={"admin": RolePolicy(capabilities={"knowledge_search", "business_lookup"})},
        sources=[
            SourceRegistration(
                source_id="kb_default",
                source_type="knowledge",
                status="enabled",
                knowledge_base_ids=frozenset(f"kb-{i}" for i in range(20)),
                document_ids=frozenset({"doc-a", "doc-b"}),
                attachment_refs=frozenset({"attachment-a", "attachment-b"}),
                capabilities=frozenset({"knowledge_text_search", "structured_file_lookup"}),
                authorization_fingerprint="authorization-revision-31",
            )
        ],
    )


def test_equal_authority_survives_deepcopy_and_json_roundtrip() -> None:
    original = _registry()
    version = source_binding_version(original)
    for _ in range(20):
        original = AgentRunRegistry.model_validate_json(original.model_dump_json()).model_copy(
            deep=True
        )
        assert source_binding_version(original) == version
    for key in ("knowledge_base_ids", "document_ids", "attachment_refs", "capabilities"):
        values = original.sources[0].model_dump(mode="json")[key]
        assert values == sorted(values)
    assert isinstance(original.sources[0].model_dump()["knowledge_base_ids"], frozenset)


@pytest.mark.parametrize(
    "update",
    [
        {"knowledge_base_ids": frozenset({"kb-0"})},
        {"document_ids": frozenset({"doc-a"})},
        {"attachment_refs": frozenset()},
        {"capabilities": frozenset({"knowledge_text_search"})},
        {"authorization_fingerprint": "authorization-revision-32"},
        {"status": "disabled"},
    ],
)
def test_real_authority_changes_still_change_the_version(update: dict) -> None:
    registry = _registry()
    changed = registry.model_copy(
        update={
            "sources": [registry.sources[0].model_copy(update=update)],
        }
    )
    assert source_binding_version(changed) != source_binding_version(registry)


def test_version_and_request_restore_stable_across_process_hash_seeds() -> None:
    script = """
import json
from app.tests.test_scope_registry_version_stability import _registry
from app.application.knowledge_base.knowledge_scope_registry_provider import StaticScopeRegistryProvider
from app.application.query_routing.versioned_scope_registry_provider import VersionedEntityScopeRegistryProvider
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider
from app.core.app_config import AppConfig
registry = _registry()
provider = VersionedEntityScopeRegistryProvider(
    base_provider=StaticScopeRegistryProvider(registry), entity_store=None, enabled=False,
)
runtime = RuntimeSnapshotProvider(
    release_id="test-release", app_config=AppConfig(analytics={"source_profile": "test"}),
    registry=registry, registry_provider=provider,
).freeze()
restored = provider.snapshot_for_source_binding_version(runtime.source_binding_version)
print(json.dumps([runtime.source_binding_version, runtime.capability_registry_version,
                  provider.source_binding_version(restored)]))
"""
    versions = []
    for seed in (1, 2, 42, 73):
        result = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            timeout=30,
        )
        versions.append(json.loads(result.stdout))
    assert all(value == versions[0] for value in versions)
    assert versions[0][0] == versions[0][2]
