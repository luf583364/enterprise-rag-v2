"""Request-scoped, authorization-bound knowledge-base snapshot contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.knowledge_base.documents import KnowledgeBaseId
from app.domain.query_routing.hashing import canonical_json, canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

AUTHORIZED_CATALOG_SNAPSHOT_SCHEMA_VERSION = "authorized-knowledge-base-catalog-snapshot.v1"
MAX_AUTHORIZED_CATALOG_SNAPSHOT_BYTES = 512 * 1024


class KnowledgeBaseSnapshotRef(ContractModel):
    """Safe pinned release projection; never contains physical backend references."""

    schema_version: Literal["knowledge-base-snapshot-ref.v1"] = "knowledge-base-snapshot-ref.v1"
    migration_state: Literal["release_v1"] = "release_v1"
    kb_id: KnowledgeBaseId
    release_id: ContractId
    release_number: int = Field(ge=1)
    content_version_id: ContractId
    document_index_version_id: ContractId
    table_fact_index_version_id: ContractId
    profile_version_id: ContractId
    profile_index_version_id: ContractId
    release_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    captured_row_version: int = Field(ge=0)
    # Freeze exclusions for this request. Never add a restored file during replay.
    excluded_document_ids: tuple[ContractId, ...] = Field(
        default=(), exclude_if=lambda ids: not ids
    )

    @property
    def ref_hash(self) -> str:
        return canonical_sha256(self)


class AuthorizedDocumentIdentityV1(ContractModel):
    """Ephemeral active-Release document identity for exact goal matching."""

    kb_id: KnowledgeBaseId
    release_id: ContractId
    document_id: ContractId
    revision_id: ContractId
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    display_name: str = Field(min_length=1, max_length=512)
    reviewed_title: str | None = Field(
        default=None, min_length=2, max_length=128, exclude_if=lambda value: value is None
    )


class AuthorizedKnowledgeBaseCatalogSnapshot(ContractModel):
    schema_version: Literal[AUTHORIZED_CATALOG_SNAPSHOT_SCHEMA_VERSION] = (
        AUTHORIZED_CATALOG_SNAPSHOT_SCHEMA_VERSION
    )
    snapshot_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    scope_grant_id: ContractId
    scope_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    knowledge_bases: tuple[KnowledgeBaseSnapshotRef, ...] = Field(
        min_length=1,
        max_length=1_000,
    )
    captured_at: datetime
    expires_at: datetime

    @field_validator("captured_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime, info: object) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            field_name = getattr(info, "field_name", "timestamp")
            raise ValueError(f"{field_name} must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _catalog_is_valid(self) -> "AuthorizedKnowledgeBaseCatalogSnapshot":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        if self.expires_at <= self.captured_at:
            raise ValueError("expires_at must be after captured_at")
        kb_ids = tuple(item.kb_id for item in self.knowledge_bases)
        if len(kb_ids) != len(set(kb_ids)):
            raise ValueError("knowledge base snapshot refs must be unique")
        if kb_ids != tuple(sorted(kb_ids)):
            raise ValueError("knowledge base snapshot refs must be sorted by kb_id")
        if len(canonical_json(self).encode("utf-8")) > MAX_AUTHORIZED_CATALOG_SNAPSHOT_BYTES:
            raise ValueError("authorized knowledge base catalog snapshot exceeds 512 KiB")
        return self

    @property
    def serialized_size_bytes(self) -> int:
        payload = self.model_dump(mode="json", exclude={"serialized_size_bytes"})
        return len(canonical_json(payload).encode("utf-8"))

    @property
    def snapshot_hash(self) -> str:
        payload = self.model_dump(
            mode="json",
            exclude={"serialized_size_bytes", "snapshot_hash"},
        )
        return canonical_sha256(payload)
