"""Read-only management projection for the fixed P1 E0 Skill Catalog."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import ConfigDict
from pydantic.alias_generators import to_camel

from app.schemas.console import CamelModel


class _SkillCatalogReadModel(CamelModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
    )


class SkillCatalogEntryReadV1(_SkillCatalogReadModel):
    skill_id: str
    revision: int
    skill_version: str
    content_hash: str
    display_name: str
    safe_description: str
    supported_goal_types: tuple[str, ...]
    required_input_names: tuple[str, ...]
    input_metadata_status: Literal["reviewed_metadata_only"] = "reviewed_metadata_only"
    effect_class: Literal["E0_READ_ONLY"] = "E0_READ_ONLY"


class BuiltInSkillCatalogReadV1(_SkillCatalogReadModel):
    catalog_release_id: str
    revision: int
    content_hash: str
    application_release_id: str
    policy_snapshot_version: str
    created_at: datetime
    entries: tuple[SkillCatalogEntryReadV1, ...]
