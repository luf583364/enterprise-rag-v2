"""Fixed, read-only built-in E0 Skill Catalog for P1.

This module publishes declarations only.  It neither resolves the referenced
artifacts nor selects Skills, creates ExecutionPlans, invokes Tools, or reads
external state.  Those operations remain deferred to later guarded phases.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Final, Protocol

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.authorization.capabilities import is_registered_capability
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.catalog import (
    SkillCatalogEntryV1,
    SkillCatalogReleaseV1,
    SkillCatalogReleaseV2,
)
from app.domain.skill_runtime.manifest import (
    SkillBudgetCeilingV1,
    SkillManifestV1,
    SkillManifestV2,
    SkillPinV1,
)
from app.domain.agent_run.resource_selection import AUTO_MAX_SELECTED

BUILTIN_SKILL_CATALOG_RELEASE_ID: Final[str] = "builtin-e0-skill-catalog"
BUILTIN_SKILL_CATALOG_POLICY_SNAPSHOT_VERSION: Final[str] = "skill-catalog-policy-v1"
_BUILTIN_CATALOG_APPLICATION_RELEASE_ID: Final[str] = "enterprise-rag-v2-knowledge-skill-scope-v1"
_BUILTIN_CATALOG_CREATED_AT: Final[datetime] = datetime(2026, 9, 8, tzinfo=UTC)


class SkillCatalogProvider(Protocol):
    def get_release(self) -> SkillCatalogReleaseV1 | SkillCatalogReleaseV2: ...
    def resolve_manifest(self, skill_pin: SkillPinV1) -> SkillManifestV1 | SkillManifestV2: ...


class SkillCatalogLookupError(ValueError):
    """Stable failure for an exact Catalog/manifest lookup."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class BuiltInSkillCatalogProvider:
    """An exact in-process catalog release, with no dynamic discovery path."""

    _release: SkillCatalogReleaseV1
    _manifests: tuple[SkillManifestV1, ...]

    def __post_init__(self) -> None:
        manifests_by_pin = {_pin_key(manifest.to_pin()): manifest for manifest in self._manifests}
        if len(manifests_by_pin) != len(self._manifests):
            raise ValueError("SKILL_MANIFEST_PIN_DUPLICATE")
        for manifest in self._manifests:
            if not all(
                is_registered_capability(capability_id)
                for capability_id in manifest.required_functional_permission_ids
            ):
                raise ValueError("SKILL_FUNCTIONAL_CAPABILITY_NOT_REGISTERED")

        for entry in self._release.entries:
            manifest = manifests_by_pin.get(_pin_key(entry.skill_pin))
            if manifest is None or entry.manifest_ref != manifest.to_ref():
                raise ValueError("SKILL_CATALOG_ENTRY_MANIFEST_MISMATCH")
        if len(self._release.entries) != len(self._manifests):
            raise ValueError("SKILL_CATALOG_MANIFEST_CLOSURE_MISMATCH")

    def get_release(self) -> SkillCatalogReleaseV1:
        """Return the one fixed, hash-sealed Catalog release exposed by P1."""

        return self._release

    def resolve_manifest(self, skill_pin: SkillPinV1) -> SkillManifestV1:
        """Resolve only an exact pin; P1 never falls back to another revision."""

        for manifest in self._manifests:
            if manifest.to_pin() == skill_pin:
                return manifest
        raise SkillCatalogLookupError("SKILL_MANIFEST_NOT_FOUND")


def _declared_contract_ref(
    artifact_id: str, artifact_schema_version: str
) -> VersionedArtifactRefV1:
    """Create an exact declaration ref without resolving an executable artifact.

    P1 exposes neither these references nor a resolver over them.  Their
    fingerprints only close the immutable manifest; a future execution phase
    must supply real artifact resolution and revalidate the same exact refs.
    """

    revision = 1
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=artifact_schema_version,
        revision=revision,
        artifact_hash=canonical_sha256(
            {
                "artifact_id": artifact_id,
                "artifact_schema_version": artifact_schema_version,
                "revision": revision,
                "declaration": "builtin-e0-skill-catalog-p1",
            }
        ),
    )


def _knowledge_answer_manifest() -> SkillManifestV1:
    return SkillManifestV1.build(
        skill_id="knowledge.answer-policy",
        revision=3,
        skill_version="1.2.0",
        origin="builtin",
        display_name="授权知识问答",
        safe_description="在已授权的知识范围内检索并回答问题。",
        owning_layer="execution",
        effect_class="E0_READ_ONLY",
        supported_goal_types=("knowledge_answer",),
        required_functional_permission_ids=("knowledge.query.execute",),
        required_execution_capability_ids=("knowledge_search",),
        required_source_capability_ids=("knowledge_text_search",),
        tool_contract_refs=(
            _declared_contract_ref("knowledge-search-tool-contract", "tool-contract.v1"),
        ),
        input_schema_ref=_declared_contract_ref("knowledge-answer-input", "skill-input.v2"),
        output_schema_ref=_declared_contract_ref("knowledge-answer-output", "skill-output.v1"),
        plan_template_ref=_declared_contract_ref(
            "knowledge-answer-plan-template", "skill-plan-template.v2"
        ),
        # Published cloud embedding bindings allow up to 60 seconds.  Keep the
        # Execution ceiling aligned so the scheduler does not cancel a valid,
        # governed provider call before its own bounded timeout expires.
        budget_ceiling=SkillBudgetCeilingV1(max_calls=AUTO_MAX_SELECTED, max_elapsed_ms=60_000),
        created_at=_BUILTIN_CATALOG_CREATED_AT,
    )


@lru_cache
def get_builtin_skill_catalog_provider() -> BuiltInSkillCatalogProvider:
    """Build the single P1 release from code, never from DB/filesystem/network."""

    manifests = (_knowledge_answer_manifest(),)
    entries = tuple(
        SkillCatalogEntryV1.from_manifest(manifest, required_input_names=("question",))
        for manifest in manifests
    )
    release = SkillCatalogReleaseV1.build(
        catalog_release_id=BUILTIN_SKILL_CATALOG_RELEASE_ID,
        revision=3,
        application_release_id=_BUILTIN_CATALOG_APPLICATION_RELEASE_ID,
        policy_snapshot_version=BUILTIN_SKILL_CATALOG_POLICY_SNAPSHOT_VERSION,
        entries=entries,
        created_at=_BUILTIN_CATALOG_CREATED_AT,
    )
    return BuiltInSkillCatalogProvider(_release=release, _manifests=manifests)


def _pin_key(pin: SkillPinV1) -> tuple[str, int, str, str]:
    return (pin.skill_id, pin.revision, pin.skill_version, pin.content_hash)
