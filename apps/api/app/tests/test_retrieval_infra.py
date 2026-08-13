"""Vector store abstraction + chunker (P2 dispatch item 4)."""

import pytest

from app.domain.ingestion.parsers.base import (
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
    ParsedTableRow,
)
from app.domain.retrieval.chunker import (
    MAX_EMBEDDING_RECORD_CHARS,
    chunk_document,
    split_records_for_embedding,
)
from app.domain.retrieval.metadata import CHUNK_METADATA_SCHEMA_VERSION
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore


def test_where_filter_runs_before_similarity():
    store = InMemoryVectorStore()
    store.upsert(
        "c",
        [
            VectorRecord(
                id="1",
                text="Xinchuang model XC-12",
                metadata={"kb_id": "kb1", "chunk_type": "table_row"},
            ),
            VectorRecord(
                id="2",
                text="Xinchuang model XC-12",
                metadata={"kb_id": "kb2", "chunk_type": "table_row"},
            ),
        ],
    )
    hits = store.query("c", "Xinchuang model XC-12", where={"kb_id": "kb1"})
    assert [hit.record.id for hit in hits] == ["1"]


def test_embedding_store_ranks_semantic_hit_over_lexical_overlap():
    records = [
        VectorRecord(
            id="semantic",
            text="ZT7 tensile modulus specification",
            metadata={"kb_id": "kb1"},
        ),
        VectorRecord(
            id="lexical",
            text="carbon fiber unrelated boilerplate",
            metadata={"kb_id": "kb1"},
        ),
    ]

    lexical_store = InMemoryVectorStore()
    lexical_store.upsert("c", records)
    assert lexical_store.query("c", "carbon fiber", top_k=1)[0].record.id == "lexical"

    embedding_store = InMemoryVectorStore(embedder=_FakeEmbeddingProvider())
    embedding_store.upsert("c", records)
    assert embedding_store.query("c", "carbon fiber", top_k=1)[0].record.id == "semantic"


def test_embedding_store_still_filters_where_before_similarity():
    store = InMemoryVectorStore(embedder=_FakeEmbeddingProvider())
    store.upsert(
        "c",
        [
            VectorRecord(id="semantic", text="ZT7 tensile modulus", metadata={"kb_id": "kb1"}),
            VectorRecord(id="fallback", text="generic carbon fiber", metadata={"kb_id": "kb2"}),
        ],
    )

    hits = store.query("c", "carbon fiber", where={"kb_id": "kb2"})

    assert [hit.record.id for hit in hits] == ["fallback"]


def test_delete_by_file_is_scoped():
    store = InMemoryVectorStore()
    store.upsert(
        "c",
        [
            VectorRecord(id="1", text="a", metadata={"file_id": "f1"}),
            VectorRecord(id="2", text="b", metadata={"file_id": "f2"}),
        ],
    )
    assert store.delete_by_file("c", "f1") == 1
    assert store.count("c") == 1


def test_upsert_is_idempotent():
    store = InMemoryVectorStore()
    rec = VectorRecord(id="1", text="a", metadata={})
    store.upsert("c", [rec])
    store.upsert("c", [rec])
    assert store.count("c") == 1


def test_chunker_emits_prose_and_row_level_table_chunks():
    doc = ParsedDocument(
        file_id="f1",
        file_name="a.docx",
        content_type="x",
        blocks=[ParsedBlock(block_id="b1", text="Carbon fiber is a material.")],
        tables=[
            ParsedTable(
                table_id="t1",
                page=3,
                headers=["company", "model"],
                rows=[
                    ParsedTableRow(row_id="r1", cells={"company": "Xinchuang", "model": "XC-12"})
                ],
            )
        ],
    )
    records = chunk_document(doc, kb_id="kb1")
    kinds = {record.metadata["chunk_type"] for record in records}
    assert kinds == {"prose", "table_row"}
    table_chunk = next(record for record in records if record.metadata["chunk_type"] == "table_row")
    assert table_chunk.metadata["row_id"] == "r1"
    assert table_chunk.metadata["schema_version"] == CHUNK_METADATA_SCHEMA_VERSION


def test_split_records_for_embedding_preserves_long_table_row_provenance_and_text():
    source = "description=" + "甲" * (MAX_EMBEDDING_RECORD_CHARS * 2 + 50)
    record = VectorRecord(
        id="f1:t1:table_text:r1",
        text=source,
        metadata={"file_id": "f1", "table_id": "t1", "row_id": "r1", "chunk_type": "table_text"},
    )

    records = split_records_for_embedding([record])

    assert len(records) == 3
    assert "".join(item.text for item in records) == source
    assert all(len(item.text) <= MAX_EMBEDDING_RECORD_CHARS for item in records)
    assert [item.metadata["chunk_part"] for item in records] == [1, 2, 3]
    assert all(item.metadata["chunk_parts"] == 3 for item in records)
    assert all(
        item.metadata["table_id"] == "t1" and item.metadata["row_id"] == "r1" for item in records
    )


class _FakeEmbeddingProvider:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    def _vector(self, text: str) -> list[float]:
        lowered = text.lower()
        if "zt7" in lowered or lowered == "carbon fiber":
            return [1.0, 0.0]
        if "generic" in lowered:
            return [0.5, 0.0]
        return [0.0, 1.0]


class _ControllableEmbeddingProvider(_FakeEmbeddingProvider):
    def __init__(self) -> None:
        self.fail_documents = False

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail_documents:
            raise RuntimeError("forced embedding failure")
        return super().embed_documents(texts)


def test_replace_by_file_keeps_old_records_and_embeddings_when_embedding_fails():
    embedder = _ControllableEmbeddingProvider()
    store = InMemoryVectorStore(embedder=embedder)
    old = VectorRecord(
        id="old",
        text="ZT7 stable old evidence",
        metadata={"kb_id": "kb1", "file_id": "f1"},
    )
    store.upsert("c", [old])
    embedder.fail_documents = True

    with pytest.raises(RuntimeError, match="forced embedding failure"):
        store.replace_by_file(
            "c",
            "f1",
            [
                VectorRecord(
                    id="new",
                    text="replacement evidence",
                    metadata={"kb_id": "kb1", "file_id": "f1"},
                )
            ],
        )

    assert [record.id for record in store.list_by_file("c", "f1")] == ["old"]
    embedder.fail_documents = False
    assert store.query("c", "carbon fiber", top_k=1)[0].record.id == "old"
