"""Fail-closed verification that newly published evidence is truly queryable."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.infrastructure.vector.base import VectorRecord, VectorStore

_SOURCE_LOCATORS = ("source_span", "page", "sheet_name", "block_id", "table_id", "row_id")


class PublishedDocumentNotRetrievable(RuntimeError):
    pass


class RetrievalVerificationRequest(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    collection: str
    kb_id: str
    file_id: str
    enabled: bool
    records: list[VectorRecord]


class RetrievalVerificationResult(BaseModel):
    verified: bool
    verified_collection: str
    query_text: str
    matched_record_id: str


class RetrievalVerifier:
    def __init__(self, vector_store: VectorStore) -> None:
        self._vector_store = vector_store

    def verify(self, request: RetrievalVerificationRequest) -> RetrievalVerificationResult:
        representative = next((record for record in request.records if record.text.strip()), None)
        if representative is None:
            raise PublishedDocumentNotRetrievable("published document has no non-empty evidence")
        query_text = _deterministic_query_text(representative.text)
        where = {
            "kb_id": request.kb_id,
            "file_id": request.file_id,
            "enabled": request.enabled,
        }
        hits = self._vector_store.query(
            request.collection,
            query_text,
            top_k=min(10, max(1, len(request.records))),
            where=where,
        )
        published_ids = {record.id for record in request.records}
        expected_hash = representative.metadata.get("raw_content_hash")
        for hit in hits:
            metadata = hit.record.metadata
            if metadata.get("file_id") != request.file_id:
                continue
            if hit.record.id not in published_ids:
                continue
            if metadata.get("raw_content_hash") != expected_hash:
                continue
            if not any(metadata.get(field) is not None for field in _SOURCE_LOCATORS):
                raise PublishedDocumentNotRetrievable(
                    "retrieval verification hit has no source provenance locator"
                )
            return RetrievalVerificationResult(
                verified=True,
                verified_collection=request.collection,
                query_text=query_text,
                matched_record_id=hit.record.id,
            )
        raise PublishedDocumentNotRetrievable(
            "published document cannot be retrieved inside its exact kb/file/enabled scope"
        )


def _deterministic_query_text(text: str) -> str:
    compact = " ".join(text.split())
    token = compact.split(" ", 1)[0]
    return token[:120] if token else compact[:120]
