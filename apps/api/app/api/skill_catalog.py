"""P1 read-only management surface for the fixed built-in E0 Skill Catalog."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.auth import get_authorization_context, require_capability
from app.api.knowledge_bases import get_readable_knowledge_base_service
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseService,
    ReadableKnowledgeBaseUnavailable,
)
from app.application.skills.skill_catalog_provider import (
    BuiltInSkillCatalogProvider,
    get_builtin_skill_catalog_provider,
)
from app.core.flags import require_flag
from app.core.config import Settings, get_settings
from app.domain.identity.models import UserStatus
from app.schemas.skill_catalog import (
    BuiltInSkillCatalogReadV1,
    SkillCatalogEntryReadV1,
    ChatSkillShortcutV1,
    ChatSkillShortcutsV1,
)

router = APIRouter(prefix="/api/admin/skill-catalog", tags=["skill-catalog"])
require_skill_catalog_reader = require_capability("system.runtime.read")
chat_router = APIRouter(prefix="/api/chat/skills", tags=["skill-catalog"])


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


@chat_router.get(
    "",
    response_model=ChatSkillShortcutsV1,
    dependencies=[Depends(require_flag("chat_skill_shortcuts_v1"))],
)
def read_chat_skill_shortcuts(
    response: Response,
    actor: AuthorizationContext = Depends(get_authorization_context),
    settings: Settings = Depends(get_settings),
    provider: BuiltInSkillCatalogProvider = Depends(get_builtin_skill_catalog_provider),
    knowledge: ReadableKnowledgeBaseService = Depends(get_readable_knowledge_base_service),
) -> ChatSkillShortcutsV1:
    """Project prompt shortcuts only; selection conveys no execution authority."""
    response.headers["Cache-Control"] = "no-store"
    if actor.user_status is not UserStatus.ACTIVE or actor.credential_kind != "auth_session":
        raise HTTPException(403, detail={"code": "skill_shortcuts_permission_denied"})
    # Catalog metadata alone does not register a chat entry (including AIHOT).
    entry = next(
        (
            item
            for item in provider.get_release().entries
            if item.skill_pin.skill_id == "knowledge.answer-policy"
        ),
        None,
    )
    if entry is None:
        raise HTTPException(503, detail={"code": "skill_shortcuts_unavailable"})
    manifest = provider.resolve_manifest(entry.skill_pin)
    if not all(
        actor.has_capability(key)
        for key in (
            "knowledge.kb.read",
            *manifest.required_functional_permission_ids,
        )
    ):
        return ChatSkillShortcutsV1(entries=())

    flags = settings.flags
    enabled = (
        flags.chat_api
        and flags.skill_catalog_v1
        and flags.skill_fixed_e0_chat_primary_v1
        and flags.authorized_scope_grant
        and flags.resource_authorization_v2
        and flags.resource_authorization_runtime_mode == "enforce"
    )
    reason = None if enabled else "skill_chat_path_unavailable"
    if enabled:
        try:
            catalog = knowledge.list_accessible(actor=actor)
        except ReadableKnowledgeBaseUnavailable:
            raise HTTPException(503, detail={"code": "skill_shortcuts_unavailable"}) from None
        if not any(item.published_document_count > 0 for item in catalog.knowledge_bases):
            reason = "knowledge_scope_empty"

    return ChatSkillShortcutsV1(
        entries=(
            ChatSkillShortcutV1(
                skill_id=entry.skill_pin.skill_id,
                display_name=entry.display_name,
                safe_description=entry.safe_description,
                prompt="请根据我有权限访问的知识库回答：",
                available=reason is None,
                reason_code=reason,
            ),
        )
    )
