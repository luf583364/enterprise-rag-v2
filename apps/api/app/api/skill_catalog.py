"""P1 read-only management surface for the fixed built-in E0 Skill Catalog."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.auth import require_capability
from app.application.skill_catalog_provider import (
    BuiltInSkillCatalogProvider,
    get_builtin_skill_catalog_provider,
)
from app.core.flags import require_flag
from app.schemas.skill_catalog import BuiltInSkillCatalogReadV1, SkillCatalogEntryReadV1

router = APIRouter(prefix="/api/admin/skill-catalog", tags=["skill-catalog"])
require_skill_catalog_reader = require_capability("system.runtime.read")


@router.get(
    "",
    response_model=BuiltInSkillCatalogReadV1,
    dependencies=[
        Depends(require_flag("skill_catalog_v1")),
        Depends(require_skill_catalog_reader),
    ],
)
def read_builtin_skill_catalog(
    provider: BuiltInSkillCatalogProvider = Depends(get_builtin_skill_catalog_provider),
) -> BuiltInSkillCatalogReadV1:
    """Return safe metadata for the one fixed P1 release.

    This endpoint is neither a user-specific availability projection nor an
    execution surface.  It has no dynamic discovery, selection, activation,
    lifecycle mutation, artifact resolution, or Tool invocation.
    """

    release = provider.get_release()
    return BuiltInSkillCatalogReadV1(
        catalog_release_id=release.catalog_release_id,
        revision=release.revision,
        content_hash=release.content_hash,
        application_release_id=release.application_release_id,
        policy_snapshot_version=release.policy_snapshot_version,
        created_at=release.created_at,
        entries=tuple(
            SkillCatalogEntryReadV1(
                skill_id=entry.skill_pin.skill_id,
                revision=entry.skill_pin.revision,
                skill_version=entry.skill_pin.skill_version,
                content_hash=entry.skill_pin.content_hash,
                display_name=entry.display_name,
                safe_description=entry.safe_description,
                supported_goal_types=entry.supported_goal_types,
                required_input_names=entry.required_input_names,
            )
            for entry in release.entries
        ),
    )
