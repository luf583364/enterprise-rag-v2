from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain.context.attachment_retrieval_index import (
    AttachmentEmbeddingFingerprintV1,
    AttachmentRetrievalIndexChunkV1,
    AttachmentRetrievalIndexV1,
)


def _index() -> AttachmentRetrievalIndexV1:
    return AttachmentRetrievalIndexV1.create(
        attachment_ref="att_" + "a" * 32,
        owner_session_binding_hash="b" * 64,
        manifest_hash="c" * 64,
        chunk_manifest_hash="d" * 64,
        chunker_version="attachment-structural-chunker.v1",
        embedding_fingerprint=AttachmentEmbeddingFingerprintV1(
            provider_id="embedding-provider",
            model_id="embedding-model",
            model_version="2026-09-03",
            dimension=2,
        ),
        created_at=datetime(2026, 9, 3, tzinfo=UTC),
        chunks=(
            AttachmentRetrievalIndexChunkV1(
                chunk_id="att_" + "a" * 32 + ":chunk:1",
                ordinal=1,
                content_hash="e" * 64,
                vector=(0.1, 0.2),
            ),
        ),
    )


def test_retrieval_index_seals_private_derived_metadata_without_raw_text() -> None:
    index = _index()
    encoded = index.model_dump_json()

    assert len(index.index_hash) == 64
    assert "text" not in AttachmentRetrievalIndexV1.model_fields
    assert "attachment source text" not in encoded
    assert AttachmentRetrievalIndexV1.model_validate_json(encoded) == index


@pytest.mark.parametrize(
    "update",
    [
        {"index_hash": "0" * 64},
        {
            "chunks": (
                AttachmentRetrievalIndexChunkV1(
                    chunk_id="other",
                    ordinal=1,
                    content_hash="f" * 64,
                    vector=(0.1,),
                ),
            )
        },
    ],
)
def test_retrieval_index_rejects_hash_and_embedding_dimension_tampering(update: dict) -> None:
    payload = _index().model_dump(mode="json")
    payload.update(update)

    with pytest.raises(ValidationError):
        AttachmentRetrievalIndexV1.model_validate(payload)
