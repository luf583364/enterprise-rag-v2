"""Private, manifest-bound contracts for temporary attachment retrieval indexes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256

ATTACHMENT_RETRIEVAL_INDEX_SCHEMA_VERSION = "attachment-retrieval-index.v1"
ATTACHMENT_RETRIEVAL_INDEX_VERSION = "attachment-retrieval-index-policy.v1"
_SHA256_PATTERN = r"^[0-9a-f]{64}$"


class AttachmentEmbeddingFingerprintV1(BaseModel):
    """The exact embedding configuration that produced stored vectors."""

    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=256)
    model_version: str = Field(min_length=1, max_length=128)
    dimension: int = Field(ge=1, le=65_536)

    @property
    def fingerprint_hash(self) -> str:
        return canonical_sha256(self)


class AttachmentRetrievalIndexChunkV1(BaseModel):
    """Protected derived representation: identity/hash/vector only, never raw text."""

    chunk_id: str = Field(min_length=1, max_length=512)
    ordinal: int = Field(ge=1)
    content_hash: str = Field(pattern=_SHA256_PATTERN)
    vector: tuple[float, ...] = Field(min_length=1, max_length=65_536)


class AttachmentRetrievalIndexV1(BaseModel):
    """One immutable derived index for one actor/session-owned attachment."""

    schema_version: Literal["attachment-retrieval-index.v1"] = (
        ATTACHMENT_RETRIEVAL_INDEX_SCHEMA_VERSION
    )
    index_version: Literal["attachment-retrieval-index-policy.v1"] = (
        ATTACHMENT_RETRIEVAL_INDEX_VERSION
    )
    attachment_ref: str = Field(min_length=1, max_length=128)
    owner_session_binding_hash: str = Field(pattern=_SHA256_PATTERN)
    manifest_hash: str = Field(pattern=_SHA256_PATTERN)
    chunk_manifest_hash: str = Field(pattern=_SHA256_PATTERN)
    chunker_version: str = Field(min_length=1, max_length=128)
    embedding_fingerprint: AttachmentEmbeddingFingerprintV1
    created_at: datetime
    chunks: tuple[AttachmentRetrievalIndexChunkV1, ...] = Field(min_length=1)
    index_hash: str = Field(pattern=_SHA256_PATTERN)

    @field_validator("chunks")
    @classmethod
    def _chunks_are_ordered_unique_and_dimensioned(
        cls,
        value: tuple[AttachmentRetrievalIndexChunkV1, ...],
        info,
    ) -> tuple[AttachmentRetrievalIndexChunkV1, ...]:
        chunk_ids = tuple(chunk.chunk_id for chunk in value)
        ordinals = tuple(chunk.ordinal for chunk in value)
        if len(chunk_ids) != len(set(chunk_ids)):
            raise ValueError("retrieval index chunk ids must be unique")
        if ordinals != tuple(range(1, len(value) + 1)):
            raise ValueError("retrieval index chunks must have consecutive ordinals")
        dimension = getattr(info.data.get("embedding_fingerprint"), "dimension", None)
        if dimension is not None and any(len(chunk.vector) != dimension for chunk in value):
            raise ValueError("retrieval index vector dimension mismatch")
        return value

    @model_validator(mode="after")
    def _index_hash_matches_and_vectors_match_fingerprint(self) -> "AttachmentRetrievalIndexV1":
        if any(len(chunk.vector) != self.embedding_fingerprint.dimension for chunk in self.chunks):
            raise ValueError("retrieval index vector dimension mismatch")
        if self.index_hash != canonical_sha256(self._hash_payload()):
            raise ValueError("retrieval index hash mismatch")
        return self

    @classmethod
    def create(cls, **payload: object) -> "AttachmentRetrievalIndexV1":
        provisional = cls.model_construct(**payload, index_hash="0" * 64)
        return cls(**payload, index_hash=canonical_sha256(provisional._hash_payload()))

    def _hash_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"index_hash"})
