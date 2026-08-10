"""Knowledge-base admin routes (P2 dispatch item 2), gated by FF_V2_TABLE_FACTS."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import require_authenticated_or_api_key
from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase, KnowledgeBase
from app.domain.identity.models import IdentityPrincipal, UserRole
from pydantic import BaseModel

router = APIRouter(
    prefix="/api/knowledge-bases",
    tags=["knowledge-bases"],
    dependencies=[Depends(require_flag("table_facts"))],
)


class CreateKbRequest(BaseModel):
    kb_id: str
    name: str


@router.post("", response_model=KnowledgeBase)
def create_kb(
    req: CreateKbRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> KnowledgeBase:
    try:
        return container.kb_registry.create(
            req.kb_id,
            req.name,
            owner_actor_id=principal.user_id,
            owner_display_name=principal.display_name or principal.username,
        )
    except DuplicateKnowledgeBase as exc:
        raise HTTPException(status_code=409, detail=f"kb already exists: {exc}") from None


@router.get("", response_model=list[KnowledgeBase])
def list_kbs(
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> list[KnowledgeBase]:
    knowledge_bases = container.kb_registry.list()
    if principal.role is UserRole.ADMIN:
        return knowledge_bases
    return [
        kb
        for kb in knowledge_bases
        if kb.owner_actor_id is None or kb.owner_actor_id == principal.user_id
    ]
