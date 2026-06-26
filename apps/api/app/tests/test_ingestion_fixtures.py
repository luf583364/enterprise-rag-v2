from app.application.ingestion_service import IngestionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.table_facts.models import TableSchemaMapping
from app.domain.table_facts.repository import InMemoryTableFactRepository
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


def _service(document, mapping_resolver):
    vector_store = InMemoryVectorStore()
    table_repo = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter(parsers=[FakeParser(document)]),
        vector_store,
        table_repo,
        collection=COLLECTION,
        mapping_resolver=mapping_resolver,
    )
    return service, vector_store, table_repo


def test_ingest_filters_vector_chunks_without_filtering_table_facts():
    mapping = TableSchemaMapping(
        company_source="column",
        company_column="company",
        product_model_column="model",
        specification_columns=["spec"],
    )
    service, vector_store, table_repo = _service(
        multi_company_quality_document(), mapping_resolver=lambda _table: mapping
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.ready
    assert result.chunk_count == 3
    assert result.quality_stats == {
        "input": 5,
        "kept": 3,
        "dropped_tiny": 1,
        "dropped_dup": 1,
    }
    assert vector_store.count(COLLECTION) == 3
    assert result.fact_count == 4


def test_ingest_query_by_company_isolated_and_unknown_empty():
    mapping = TableSchemaMapping(
        company_source="column",
        company_column="company",
        product_model_column="model",
        specification_columns=["spec"],
    )
    service, _vector_store, table_repo = _service(
        multi_company_quality_document(), mapping_resolver=lambda _table: mapping
    )

    service.ingest(_job(), path="")

    xinchuang_models = {
        fact.product_model for fact in table_repo.query_by_company("kb1", "新创碳谷")
    }
    assert xinchuang_models == {"XC-12"}
    assert "BW-24" not in xinchuang_models
    assert table_repo.query_by_company("kb1", "不存在企业") == []


def test_ingest_constant_company_mapping_uses_doc_company():
    mapping = TableSchemaMapping(company_source="constant", product_model_column="model")
    service, _vector_store, table_repo = _service(
        single_company_document(), mapping_resolver=lambda _table: mapping
    )

    result = service.ingest(_job("f_single"), path="", doc_company="新创碳谷")

    assert result.job.status is IngestionStatus.ready
    facts = table_repo.query_by_company("kb1", "新创碳谷")
    assert [fact.product_model for fact in facts] == ["XC-9"]


def test_repeated_ingest_same_file_is_idempotent_for_vectors_and_table_facts():
    mapping = TableSchemaMapping(
        company_source="column",
        company_column="company",
        product_model_column="model",
        specification_columns=["spec"],
    )
    service, vector_store, table_repo = _service(
        multi_company_quality_document(), mapping_resolver=lambda _table: mapping
    )

    service.ingest(_job(), path="")
    service.ingest(_job(), path="")

    assert vector_store.count(COLLECTION) == 3
    assert len(table_repo.all("kb1")) == 4
