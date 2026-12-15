from pathlib import Path

import pytest

from app.application.skills.skill_catalog_provider import (
    BUILTIN_SKILL_CATALOG_RELEASE_ID,
    SkillCatalogLookupError,
    get_builtin_skill_catalog_provider,
)


def test_builtin_catalog_is_fixed_e0_and_exactly_closed_over_its_manifest() -> None:
    provider = get_builtin_skill_catalog_provider()

    release = provider.get_release()
    assert release.catalog_release_id == BUILTIN_SKILL_CATALOG_RELEASE_ID
    assert len(release.entries) == 1
    entry = release.entries[0]
    manifest = provider.resolve_manifest(entry.skill_pin)

    assert manifest.to_pin() == entry.skill_pin
    assert manifest.to_ref() == entry.manifest_ref
    assert manifest.origin == "builtin"
    assert manifest.effect_class == "E0_READ_ONLY"
    assert manifest.owning_layer == "execution"
    assert manifest.required_functional_permission_ids == ("knowledge.query.execute",)
    assert manifest.revision == 3
    assert manifest.skill_version == "1.2.0"
    assert manifest.budget_ceiling.max_calls == 3
    assert manifest.budget_ceiling.max_elapsed_ms == 60_000
    assert release.revision == 3


def test_builtin_catalog_never_falls_back_from_an_unknown_exact_pin() -> None:
    provider = get_builtin_skill_catalog_provider()
    known_pin = provider.get_release().entries[0].skill_pin
    unknown_pin = known_pin.model_copy(update={"revision": known_pin.revision + 1})

    with pytest.raises(SkillCatalogLookupError, match="SKILL_MANIFEST_NOT_FOUND") as error:
        provider.resolve_manifest(unknown_pin)

    assert error.value.code == "SKILL_MANIFEST_NOT_FOUND"


def test_catalog_provider_has_no_execution_or_external_provider_dependency() -> None:
    source = (Path(__file__).parents[1] / "application" / "skills" / "skill_catalog_provider.py").read_text(
        encoding="utf-8"
    )

    assert "PlanExecutor" not in source
    assert "AgentTool" not in source
    assert "app.infrastructure" not in source
    assert "sqlalchemy" not in source
    assert "httpx" not in source
