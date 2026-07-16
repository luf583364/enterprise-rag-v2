from __future__ import annotations

from app.application.retrieval_service import RetrievalService
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore


def test_product_filter_is_applied_before_similarity_and_never_crosses_kb():
    store = InMemoryVectorStore()
    store.upsert(
        "kb_products",
        [
            VectorRecord(
                id="a-active",
                text="产品储存要求",
                metadata={
                    "kb_id": "kb-products",
                    "enabled": True,
                    "product_master_id": "pm-a",
                    "document_validity_status": "active",
                    "file_id": "file-a",
                },
            ),
            VectorRecord(
                id="a-old",
                text="产品储存要求",
                metadata={
                    "kb_id": "kb-products",
                    "enabled": True,
                    "product_master_id": "pm-a",
                    "document_validity_status": "superseded",
                    "file_id": "file-a-old",
                },
            ),
            VectorRecord(
                id="b-active",
                text="产品储存要求",
                metadata={
                    "kb_id": "kb-products",
                    "enabled": True,
                    "product_master_id": "pm-b",
                    "document_validity_status": "active",
                    "file_id": "file-b",
                },
            ),
        ],
    )
    service = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            store,
            collection="kb_products",
        )
    )

    pack = service.retrieve(
        "产品储存要求",
        "kb-products",
        top_k=10,
        metadata_filter={
            "product_master_id": "pm-a",
            "document_validity_status": "active",
        },
    )

    assert [item.file_id for item in pack.items] == ["file-a"]


def test_unapproved_metadata_filter_is_rejected():
    service = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            InMemoryVectorStore(),
            collection="kb-products",
        )
    )

    try:
        service.retrieve(
            "anything",
            "kb-products",
            metadata_filter={"arbitrary_client_filter": "value"},
        )
    except ValueError as exc:
        assert "unsupported retrieval metadata filters" in str(exc)
    else:
        raise AssertionError("unapproved metadata filter must be rejected")
