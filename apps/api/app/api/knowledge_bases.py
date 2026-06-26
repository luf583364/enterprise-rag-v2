"""Knowledge-base admin routes (P2 dispatch item 2), gated by FF_V2_TABLE_FACTS."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.domain.knowledge_base.registry import DuplicateKnowledgeBase, KnowledgeBase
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
def create_kb(req: CreateKbRequest, container: Container = Depends(get_container)) -> KnowledgeBase:
    try:
        return container.kb_registry.create(req.kb_id, req.name)
    except DuplicateKnowledgeBase as exc:
        raise HTTPException(status_code=409, detail=f"kb already exists: {exc}") from None


@router.get("", response_model=list[KnowledgeBase])
def list_kbs(container: Container = Depends(get_container)) -> list[KnowledgeBase]:
    return container.kb_registry.list()
