"""Admin (KB management) DTOs — P4-C contract surface.

The wire shapes the three-column KB-management UI binds to. Read shapes are real;
mutation bodies are defined here so Codex implements against a frozen contract.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AdminKb(BaseModel):
    kb_id: str
    name: str
    file_count: int = 0


class CreateKbRequest(BaseModel):
    kb_id: str
    name: str


class AdminFile(BaseModel):
    file_id: str
    kb_id: str
    filename: str
    content_type: str = ""
    status: str = "uploaded"  # IngestionStatus value
    enabled: bool = True  # TODO(codex): track real enable/disable state
    error: str | None = None


class CollectionStat(BaseModel):
    collection: str
    vector_count: int = 0


class AdminSummary(BaseModel):
    kb_count: int = 0
    file_count: int = 0
    collection_count: int = 0


class ActionResult(BaseModel):
    """Generic mutation ack so the UI can show success/queued state."""

    ok: bool = True
    detail: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
