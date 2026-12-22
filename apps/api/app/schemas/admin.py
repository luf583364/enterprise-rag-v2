"""Admin (KB management) DTOs — P4-C contract surface.

The wire shapes the three-column KB-management UI binds to. Read shapes are real;
mutation bodies are defined here so Codex implements against a frozen contract.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AdminKb(BaseModel):
    kb_id: str
    name: str
    owner_actor_id: str | None = None
    owner_display_name: str | None = None
    file_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ArchivedKb(BaseModel):
    kb_id: str
    name: str
    archived_at: datetime | None
    row_version: int
    purging: bool


class ArchiveAction(BaseModel):
    row_version: int = Field(ge=0)


class PurgeArchivedFileRequest(BaseModel):
    source_content_version_id: str = Field(min_length=1, max_length=256)
    confirm_name: str = Field(min_length=1, max_length=512)


class PurgeKbRequest(ArchiveAction):
    confirm_kb_id: str = Field(min_length=1, max_length=64)


class CreateKbRequest(BaseModel):
    kb_id: str
    name: str


class AdminFile(BaseModel):
    file_id: str
    kb_id: str
    filename: str
    content_type: str = ""
    size_bytes: int | None = None
    status: str = "uploaded"  # IngestionStatus value
    enabled: bool = True  # TODO(codex): track real enable/disable state
    error: str | None = None
    chunk_count: int = 0
    stage: str | None = None  # P1-1: async upload progress mirror
    progress: int = 0
    uploaded_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CollectionStat(BaseModel):
    collection: str
    vector_count: int = 0


class AdminChunk(BaseModel):
    chunk_id: str
    text_preview: str
    chunk_type: str = ""
    page: int | None = None
    source_span: str | None = None


class FileChunksResponse(BaseModel):
    file_id: str
    chunks: list[AdminChunk] = Field(default_factory=list)
    quality_stats: dict[str, int] = Field(default_factory=dict)


class AdminSummary(BaseModel):
    kb_count: int = 0
    file_count: int = 0
    collection_count: int = 0


class ActionResult(BaseModel):
    """Generic mutation ack so the UI can show success/queued state."""

    ok: bool = True
    detail: str = ""
    fields: dict[str, str] = Field(default_factory=dict)
