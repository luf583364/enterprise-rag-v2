"""Immutable document and content-version contracts for knowledge bases."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

CONTENT_VERSION_SCHEMA_VERSION = "knowledge-base-content-version.v1"
MAX_DOCUMENTS_PER_KNOWLEDGE_BASE = 1_000
KnowledgeBaseId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]
DocumentId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]


def _require_aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value


class KnowledgeBaseDocument(ContractModel):
    """Stable logical identity; the legacy ``file_id`` is this document ID."""

    schema_version: Literal["knowledge-base-document.v1"] = "knowledge-base-document.v1"
    document_id: DocumentId
    kb_id: KnowledgeBaseId
    created_at: datetime
    tombstoned_at: datetime | None = None
    emergency_disabled: bool = False

    @field_validator("created_at", "tombstoned_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None, info: object) -> datetime | None:
        if value is None:
            return None
        field_name = getattr(info, "field_name", "timestamp")
        return _require_aware(value, field_name)

    @model_validator(mode="after")
    def _tombstone_is_ordered(self) -> "KnowledgeBaseDocument":
        if self.tombstoned_at is not None and self.tombstoned_at < self.created_at:
            raise ValueError("tombstoned_at cannot precede created_at")
        return self


class DocumentRevision(ContractModel):
    schema_version: Literal["document-revision.v1"] = "document-revision.v1"
    revision_id: ContractId
    document_id: DocumentId
    kb_id: KnowledgeBaseId
    revision_number: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_size: int = Field(ge=0, le=1_073_741_824)
    media_type: NonEmptyStr = Field(max_length=128)
    storage_ref: NonEmptyStr = Field(max_length=1_024)
    created_at: datetime
    retain_until: datetime

    @field_validator("created_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        return _require_aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _retention_is_ordered(self) -> "DocumentRevision":
        if self.retain_until < self.created_at:
            raise ValueError("retain_until cannot precede created_at")
        return self

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)


class DeletedKnowledgeBaseFile(ContractModel):
    document_id: DocumentId
    display_name: NonEmptyStr = Field(max_length=512)
    deleted_at: datetime
    source_content_version_id: ContractId
    purging: bool = False


class ContentVersionManifestItem(ContractModel):
    document_id: DocumentId
    revision_id: ContractId
    revision_number: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    display_name: NonEmptyStr = Field(max_length=512)
    enabled: bool


def is_live_document_revision_binding(
    *,
    kb_id: str,
    item: ContentVersionManifestItem,
    document: object,
    revision: object,
) -> bool:
    """Validate one live manifest binding at every Release read boundary."""

    return bool(
        isinstance(document, KnowledgeBaseDocument)
        and document.kb_id == kb_id
        and document.document_id == item.document_id
        and document.tombstoned_at is None
        and not document.emergency_disabled
        and isinstance(revision, DocumentRevision)
        and revision.kb_id == kb_id
        and revision.document_id == item.document_id
        and revision.revision_id == item.revision_id
        and revision.revision_number == item.revision_number
        and revision.content_hash == item.content_hash
    )


class KnowledgeBaseContentVersion(ContractModel):
    schema_version: Literal[CONTENT_VERSION_SCHEMA_VERSION] = CONTENT_VERSION_SCHEMA_VERSION
    content_version_id: ContractId
    kb_id: KnowledgeBaseId
    version: int = Field(ge=1)
    status: Literal["building", "ready", "failed"]
    manifest: tuple[ContentVersionManifestItem, ...] = Field(
        max_length=MAX_DOCUMENTS_PER_KNOWLEDGE_BASE,
    )
    created_at: datetime
    retain_until: datetime
    failure_code: NonEmptyStr | None = Field(default=None, max_length=128)

    @field_validator("created_at", "retain_until")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        return _require_aware(value, getattr(info, "field_name", "timestamp"))

    @model_validator(mode="after")
    def _manifest_and_state_are_valid(self) -> "KnowledgeBaseContentVersion":
        document_ids = tuple(item.document_id for item in self.manifest)
        if len(document_ids) != len(set(document_ids)):
            raise ValueError("content manifest document IDs must be unique")
        if document_ids != tuple(sorted(document_ids)):
            raise ValueError("content manifest must be sorted by document_id")
        revision_ids = tuple(item.revision_id for item in self.manifest)
        if len(revision_ids) != len(set(revision_ids)):
            raise ValueError("content manifest revision IDs must be unique")
        if (self.status == "failed") != (self.failure_code is not None):
            raise ValueError("failed content version requires exactly one failure_code")
        if self.retain_until < self.created_at:
            raise ValueError("retain_until cannot precede created_at")
        return self

    @property
    def manifest_hash(self) -> str:
        return canonical_sha256([item.model_dump(mode="json") for item in self.manifest])

    @property
    def contract_hash(self) -> str:
        return canonical_sha256(self)
