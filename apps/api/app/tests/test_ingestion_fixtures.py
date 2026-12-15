from app.application.ingestion.ingestion_service import IngestionService
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests.ingestion_fixtures import (
    FakeParser,
    multi_company_quality_document,
    single_company_document,
)

COLLECTION = "kb_default"


def _job(file_id: str = "f_fixture") -> IngestionJob:
    return IngestionJob(
        job_id=f"job_{file_id}",
        kb_id="kb1",
        file_id=file_id,
        file_name="fixture.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def _service(document):
    vector_store = InMemoryVectorStore()
    table_repo = InMemoryTableFactRepository()
    resolution = MappingResolutionService(InMemoryMappingRegistry(), InMemoryReviewStore())
    service = IngestionService(
        ParserRouter(parsers=[FakeParser(document)]),
        vector_store,
        table_repo,
        collection=COLLECTION,
        mapping_resolution=resolution,
    )
    return service, vector_store, table_repo


def test_ingest_preserves_distinct_source_rows_without_filtering_table_facts():
    # company/model/spec columns auto-infer (company_source=column) — no manual mapping
    service, vector_store, table_repo = _service(multi_company_quality_document())

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.ready
    assert result.chunk_count == 5
    assert result.quality_stats == {
        "input": 5,
        "kept": 5,
        "dropped_tiny": 0,
        "dropped_dup": 0,
    }
    assert vector_store.count(COLLECTION) == 5
    records = vector_store.list_by_file(COLLECTION, result.job.file_id)
    table_rows = {
        record.metadata["source_span"]: record.text
        for record in records
        if record.metadata["chunk_type"] == "table_text"
    }
    assert set(table_rows) == {"p7:r1", "p7:r2", "p7:r3", "p7:r4"}
    assert table_rows["p7:r1"] == table_rows["p7:r2"]
    assert result.fact_count == 4  # quality gate never touches table-facts


def test_ingest_query_by_company_isolated_and_unknown_empty():
    service, _vector_store, table_repo = _service(multi_company_quality_document())

    service.ingest(_job(), path="")

    xinchuang_models = {
        fact.product_model for fact in table_repo.query_by_company("kb1", "新创碳谷")
    }
    assert xinchuang_models == {"XC-12"}
    assert "BW-24" not in xinchuang_models
    assert table_repo.query_by_company("kb1", "不存在企业") == []


def test_ingest_document_context_company_from_doc_company():
    service, _vector_store, table_repo = _service(single_company_document())

    result = service.ingest(_job("f_single"), path="", doc_company="新创碳谷")

    assert result.job.status is IngestionStatus.ready
    facts = table_repo.query_by_company("kb1", "新创碳谷")
    assert [fact.product_model for fact in facts] == ["XC-9"]


def test_repeated_ingest_same_file_is_idempotent_for_vectors_and_table_facts():
    service, vector_store, table_repo = _service(multi_company_quality_document())

    first = service.ingest(_job(), path="")
    first_ids = {record.id for record in vector_store.list_by_file(COLLECTION, first.job.file_id)}
    service.ingest(_job(), path="")

    assert len(first_ids) == vector_store.count(COLLECTION) == 5
    assert {
        record.id for record in vector_store.list_by_file(COLLECTION, first.job.file_id)
    } == first_ids
    assert len(table_repo.all("kb1")) == 4
