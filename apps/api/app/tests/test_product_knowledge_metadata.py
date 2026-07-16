from __future__ import annotations

from datetime import date

import pytest

from app.application.ingestion_service import IngestionService
from app.domain.ingestion.models import IngestionJob
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.retrieval.metadata import ProductKnowledgeMetadata, build_chunk_metadata
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.memory_store import InMemoryVectorStore


def _metadata() -> ProductKnowledgeMetadata:
    return ProductKnowledgeMetadata(
        product_master_id="pm-resin-a",
        document_type="product_manual",
        effective_date=date(2025, 1, 1),
        document_version="1.0",
        source_department="产品部",
        document_validity_status="active",
        confidentiality_level="internal",
    )


def test_product_document_metadata_requires_event_or_effective_date():
    with pytest.raises(ValueError):
        ProductKnowledgeMetadata(
            product_master_id="pm-resin-a",
            document_type="product_manual",
            document_version="1.0",
            source_department="产品部",
            confidentiality_level="internal",
        )


def test_chunk_metadata_carries_governed_product_fields():
    metadata = build_chunk_metadata(
        kb_id="kb-products",
        file_id="file-1",
        file_name="Resin A说明书.md",
        chunk_type="prose",
        knowledge_metadata=_metadata(),
    )

    assert metadata["schema_version"] == 3
    assert metadata["product_master_id"] == "pm-resin-a"
    assert metadata["document_validity_status"] == "active"
    assert metadata["confidentiality_level"] == "internal"


class _Parser:
    def supports(self, _content_type: str, _file_name: str) -> bool:
        return True

    def parse(self, _path, *, file_id, file_name, content_type):
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[
                ParsedBlock(
                    block_id="b1",
                    text=(
                        "Resin A 产品储存与使用说明。产品应存放于干燥环境，"
                        "使用前核对批次、有效期与安全技术资料。"
                    ),
                )
            ],
        )


def test_ingestion_propagates_product_metadata_to_every_vector_record():
    store = InMemoryVectorStore()
    service = IngestionService(
        ParserRouter(parsers=[_Parser()]),
        store,
        InMemoryTableFactRepository(),
        collection="kb-products",
    )
    job = IngestionJob(
        job_id="job-1",
        kb_id="kb-products",
        file_id="file-1",
        file_name="Resin A说明书.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        knowledge_metadata=_metadata().model_dump(mode="json"),
    )

    result = service.ingest(job, path="unused")
    records = store.list_by_file("kb-products", "file-1")

    assert result.job.status.value == "ready"
    assert records
    assert {record.metadata["product_master_id"] for record in records} == {"pm-resin-a"}
    assert {record.metadata["document_validity_status"] for record in records} == {"active"}
