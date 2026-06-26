"""Vector store abstraction + chunker (P2 dispatch item 4)."""

from app.domain.ingestion.parsers.base import (
    ParsedBlock,
    ParsedDocument,
    ParsedTable,
    ParsedTableRow,
)
from app.domain.retrieval.chunker import chunk_document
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
                text="新创碳谷 型号 XC-12",
                metadata={"kb_id": "kb1", "chunk_type": "table_row"},
            ),
            VectorRecord(
                id="2",
                text="新创碳谷 型号 XC-12",
                metadata={"kb_id": "kb2", "chunk_type": "table_row"},
            ),
        ],
    )
    hits = store.query("c", "新创碳谷 型号 XC-12", where={"kb_id": "kb1"})
    assert [h.record.id for h in hits] == ["1"]  # kb2 filtered out before scoring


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
        blocks=[ParsedBlock(block_id="b1", text="碳纤维是一种材料。")],
        tables=[
            ParsedTable(
                table_id="t1",
                page=3,
                headers=["公司", "型号"],
                rows=[ParsedTableRow(row_id="r1", cells={"公司": "新创碳谷", "型号": "XC-12"})],
            )
        ],
    )
    records = chunk_document(doc, kb_id="kb1")
    kinds = {r.metadata["chunk_type"] for r in records}
    assert kinds == {"prose", "table_row"}
    table_chunk = next(r for r in records if r.metadata["chunk_type"] == "table_row")
    assert table_chunk.metadata["row_id"] == "r1"
    assert table_chunk.metadata["schema_version"] == CHUNK_METADATA_SCHEMA_VERSION
