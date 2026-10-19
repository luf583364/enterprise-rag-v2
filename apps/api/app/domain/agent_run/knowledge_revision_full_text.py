"""Complete, byte-bound KB text output; distinct from indexed retrieval hits."""

from hashlib import sha256
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    KnowledgeBaseSnapshotRef,
)
from app.domain.query_routing.hashing import canonical_json, canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel, NonEmptyStr

KNOWLEDGE_FULLTEXT_CAPABILITY = "knowledge_document_full_text"
KNOWLEDGE_FULLTEXT_OUTPUT = "kb_document_full_text.v1"
MAX_KNOWLEDGE_FULLTEXT_PAYLOAD_BYTES = 2 * 1024 * 1024
KNOWLEDGE_FULLTEXT_SOURCE_FAILURES = frozenset(
    {
        "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE",
        "KNOWLEDGE_FULLTEXT_NEEDS_OCR",
        "KNOWLEDGE_FULLTEXT_ENCRYPTED",
        "KNOWLEDGE_FULLTEXT_PARSE_FAILED",
        "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED",
        "KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE",
        "KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT",
        "KNOWLEDGE_FULLTEXT_BYTE_LIMIT",
        "KNOWLEDGE_FULLTEXT_CHAR_LIMIT",
        "KNOWLEDGE_FULLTEXT_SOURCE_EMPTY",
        "KNOWLEDGE_FULLTEXT_ENCODING_UNSUPPORTED",
        "KNOWLEDGE_FULLTEXT_PAYLOAD_LIMIT",
    }
)


class KnowledgeRevisionTextChunkV1(ContractModel):
    ordinal: int = Field(ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=4_000)
    text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _exact_span(self):
        if (
            self.char_end - self.char_start != len(self.text)
            or self.text_hash != sha256(self.text.encode("utf-8")).hexdigest()
        ):
            raise ValueError("full-text chunk span or hash mismatch")
        return self


class KnowledgeRevisionFullTextV1(ContractModel):
    identity: AuthorizedDocumentIdentityV1
    release_ref: KnowledgeBaseSnapshotRef
    raw_byte_size: int = Field(ge=1, le=10 * 1024 * 1024)
    parser_name: Literal["strict-utf8-revision-text"] = "strict-utf8-revision-text"
    parser_version: Literal["v1"] = "v1"
    decoded_text_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decoded_char_count: int = Field(ge=1, le=200_000)
    chunks: tuple[KnowledgeRevisionTextChunkV1, ...] = Field(min_length=1, max_length=100)

    @property
    def manifest_hash(self) -> str:
        return canonical_sha256(self)

    @model_validator(mode="after")
    def _complete(self):
        if (
            self.identity.kb_id != self.release_ref.kb_id
            or self.identity.release_id != self.release_ref.release_id
            or tuple(part.ordinal for part in self.chunks) != tuple(range(1, len(self.chunks) + 1))
            or self.chunks[0].char_start != 0
            or self.chunks[-1].char_end != self.decoded_char_count
            or any(
                left.char_end != right.char_start
                for left, right in zip(self.chunks, self.chunks[1:])
            )
            or self.decoded_text_hash
            != sha256("".join(part.text for part in self.chunks).encode("utf-8")).hexdigest()
        ):
            raise ValueError("full-text document identity or complete character partition mismatch")
        return self


class RevisionSourceLocationV1(ContractModel):
    unit_index: int = Field(ge=1, le=1000)
    source_span: NonEmptyStr
    page: int | None = Field(default=None, ge=1)
    table_id: NonEmptyStr | None = None


class KnowledgeRevisionTextChunkV2(KnowledgeRevisionTextChunkV1):
    location: RevisionSourceLocationV1


class KnowledgeRevisionFullTextV2(KnowledgeRevisionFullTextV1):
    schema_version: Literal["kb-revision-document.v2"] = "kb-revision-document.v2"
    parser_name: Literal["pymupdf-complete-text", "python-docx-complete-text"]
    parser_version: NonEmptyStr
    unit_count: int = Field(ge=1, le=1000)
    chunks: tuple[KnowledgeRevisionTextChunkV2, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _source_units_are_complete(self):
        indexes = tuple(part.location.unit_index for part in self.chunks)
        if (
            tuple(sorted(set(indexes))) != tuple(range(1, self.unit_count + 1))
            or indexes != tuple(sorted(indexes))
            or any(
                len({part.location for part in self.chunks if part.location.unit_index == index})
                != 1
                for index in set(indexes)
            )
            or self.parser_name == "pymupdf-complete-text"
            and any(part.location.page is None for part in self.chunks)
            or self.parser_name == "python-docx-complete-text"
            and any(part.location.page is not None for part in self.chunks)
        ):
            raise ValueError("full-text source unit coverage mismatch")
        return self


class KnowledgeRevisionFullTextPayloadV1(ContractModel):
    payload_kind: Literal["kb_document_full_text.v1"] = KNOWLEDGE_FULLTEXT_OUTPUT
    documents: tuple[KnowledgeRevisionFullTextV1 | KnowledgeRevisionFullTextV2, ...] = Field(
        min_length=1, max_length=16
    )

    @model_validator(mode="after")
    def _closed(self):
        pairs = tuple((doc.identity.kb_id, doc.identity.document_id) for doc in self.documents)
        if (
            pairs != tuple(sorted(set(pairs)))
            or len(canonical_json(self).encode("utf-8")) > MAX_KNOWLEDGE_FULLTEXT_PAYLOAD_BYTES
        ):
            raise ValueError("full-text payload must be sorted, unique and within 2 MiB")
        return self


class GoalRevisionReadReceiptV1(ContractModel):
    """Issued only by the request-bound producer that verified the source bytes."""

    schema_version: Literal["goal-revision-read-receipt.v1"] = "goal-revision-read-receipt.v1"
    node_id: str
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_manifest_hashes: tuple[str, ...] = Field(min_length=1, max_length=16)
    verified_at: datetime

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.verified_at.tzinfo is None
            or self.verified_at.utcoffset() is None
            or self.document_manifest_hashes != tuple(sorted(set(self.document_manifest_hashes)))
            or any(
                len(value) != 64 or any(char not in "0123456789abcdef" for char in value)
                for value in self.document_manifest_hashes
            )
        ):
            raise ValueError("revision read receipt is not closed")
        return self
