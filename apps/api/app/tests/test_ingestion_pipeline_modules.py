"""Contract tests for the single document-ingestion module chain."""

from __future__ import annotations

import pytest

from app import __version__
from app.application.ingestion.ingestion_retrieval_verifier import (
    PublishedDocumentNotRetrievable,
    RetrievalVerificationRequest,
    RetrievalVerifier,
)
from app.application.ingestion.ingestion_index_publisher import IngestionIndexPublisher
from app.application.ingestion.ingestion_service import IngestionService
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.normalization import DeterministicDocumentNormalizer
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument, ParsedTable
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore


class _RawTableParser:
    def supports(self, _content_type: str, _file_name: str) -> bool:
        return True

    def parse(self, _path, *, file_id, file_name, content_type) -> ParsedDocument:
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            tables=[
                ParsedTable(
                    table_id="t1",
                    raw_matrix=[["company", "model"], ["ACME", "M-1"]],
                    parser_name="fixture-parser",
                    parser_version="2.4.0",
                )
            ],
        )


def _job(*, enabled: bool = True) -> IngestionJob:
    return IngestionJob(
        job_id="job-1",
        kb_id="kb-1",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        content_hash="sha256:fixture",
        enabled=enabled,
    )


def _resolution() -> MappingResolutionService:
    return MappingResolutionService(InMemoryMappingRegistry(), InMemoryReviewStore())


def test_normalizer_owns_table_standardization_and_versioned_metrics():
    parsed = _RawTableParser().parse(
        "",
        file_id="file-1",
        file_name="catalog.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    result = DeterministicDocumentNormalizer().normalize(parsed)

    assert result.schema_version == "normalized-document.v1"
    assert result.normalizer_name == "deterministic-document-normalizer"
    assert result.normalizer_version
    assert result.parser_name == "fixture-parser"
    assert result.parser_version == "2.4.0"
    assert result.metrics.table_count == 1
    assert result.metrics.table_row_count == 1
    assert result.document.tables[0].rows[0].cells == {"company": "ACME", "model": "M-1"}


class _QuerySpyStore(InMemoryVectorStore):
    def __init__(self) -> None:
        super().__init__()
        self.last_where = None

    def query(self, collection, text, *, top_k=5, where=None):
        self.last_where = where
        return super().query(collection, text, top_k=top_k, where=where)


def test_retrieval_verifier_queries_with_exact_scope_and_checks_provenance():
    store = _QuerySpyStore()
    record = VectorRecord(
        id="file-1:t1:r1",
        text="company=ACME; model=M-1",
        metadata={
            "kb_id": "kb-1",
            "file_id": "file-1",
            "enabled": True,
            "table_id": "t1",
            "row_id": "r1",
        },
    )
    store.upsert("kb", [record])

    result = RetrievalVerifier(store).verify(
        RetrievalVerificationRequest(
            collection="kb",
            kb_id="kb-1",
            file_id="file-1",
            enabled=True,
            records=[record],
        )
    )

    assert result.verified is True
    assert result.verified_collection == "kb"
    assert result.matched_record_id == record.id
    assert store.last_where == {"kb_id": "kb-1", "file_id": "file-1", "enabled": True}


def test_retrieval_verifier_rejects_hit_without_source_locator():
    store = InMemoryVectorStore()
    record = VectorRecord(
        id="file-1:bad",
        text="orphan evidence",
        metadata={"kb_id": "kb-1", "file_id": "file-1", "enabled": True},
    )
    store.upsert("kb", [record])

    with pytest.raises(PublishedDocumentNotRetrievable, match="provenance"):
        RetrievalVerifier(store).verify(
            RetrievalVerificationRequest(
                collection="kb",
                kb_id="kb-1",
                file_id="file-1",
                enabled=True,
                records=[record],
            )
        )


def test_retrieval_verifier_rejects_stale_record_from_an_old_artifact():
    store = InMemoryVectorStore()
    old_record = VectorRecord(
        id="old-record",
        text="same representative evidence",
        metadata={
            "kb_id": "kb-1",
            "file_id": "file-1",
            "enabled": True,
            "source_span": "old-source",
            "raw_content_hash": "old-hash",
        },
    )
    requested_record = VectorRecord(
        id="new-record",
        text="same representative evidence",
        metadata={
            "kb_id": "kb-1",
            "file_id": "file-1",
            "enabled": True,
            "source_span": "new-source",
            "raw_content_hash": "new-hash",
        },
    )
    store.upsert("kb", [old_record])

    with pytest.raises(PublishedDocumentNotRetrievable, match="cannot be retrieved"):
        RetrievalVerifier(store).verify(
            RetrievalVerificationRequest(
                collection="kb",
                kb_id="kb-1",
                file_id="file-1",
                enabled=True,
                records=[requested_record],
            )
        )


class _FailingVerifier:
    def verify(self, _request):
        raise PublishedDocumentNotRetrievable("forced verification failure")


def test_ingestion_cleans_published_derivatives_when_retrieval_verification_fails():
    vector_store = InMemoryVectorStore()
    fact_repo = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter(parsers=[_RawTableParser()]),
        vector_store,
        fact_repo,
        collection="kb",
        mapping_resolution=_resolution(),
        retrieval_verifier=_FailingVerifier(),
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.failed
    assert result.artifact_identity.status == "failed"
    assert result.artifact_identity.reason == "forced verification failure"
    assert result.artifact_identity.chunk_count == 1
    assert result.artifact_identity.table_count == 1
    assert vector_store.list_by_file("kb", "file-1") == []
    assert fact_repo.all("kb-1") == []


def _old_fact() -> TableFact:
    return TableFact(
        fact_id="old-fact",
        kb_id="kb-1",
        file_id="file-1",
        table_id="old-table",
        row_id="old-row",
        row_text="old governed fact",
    )


def test_ingestion_restores_previous_derivatives_when_verification_fails():
    vector_store = InMemoryVectorStore()
    fact_repo = InMemoryTableFactRepository()
    old_record = VectorRecord(
        id="old-record",
        text="old retrievable evidence",
        metadata={
            "kb_id": "kb-1",
            "file_id": "file-1",
            "enabled": True,
            "source_span": "old-source",
        },
    )
    vector_store.upsert("kb", [old_record])
    fact_repo.add_many([_old_fact()])
    service = IngestionService(
        ParserRouter(parsers=[_RawTableParser()]),
        vector_store,
        fact_repo,
        collection="kb",
        mapping_resolution=_resolution(),
        retrieval_verifier=_FailingVerifier(),
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.failed
    assert [record.id for record in vector_store.list_by_file("kb", "file-1")] == ["old-record"]
    assert [fact.fact_id for fact in fact_repo.all("kb-1")] == ["old-fact"]


class _FailOnceFactRepository(InMemoryTableFactRepository):
    def __init__(self) -> None:
        super().__init__()
        self.fail_next_add = False

    def add_many(self, facts):
        if self.fail_next_add:
            self.fail_next_add = False
            raise RuntimeError("forced fact publication failure")
        super().add_many(facts)


def test_publisher_restores_previous_vectors_and_facts_when_fact_publish_fails():
    vector_store = InMemoryVectorStore()
    fact_repo = _FailOnceFactRepository()
    old_record = VectorRecord(
        id="old-record",
        text="old evidence",
        metadata={"kb_id": "kb-1", "file_id": "file-1", "enabled": True},
    )
    vector_store.upsert("kb", [old_record])
    fact_repo.add_many([_old_fact()])
    fact_repo.fail_next_add = True
    publisher = IngestionIndexPublisher(vector_store, fact_repo)

    with pytest.raises(RuntimeError, match="forced fact publication failure"):
        publisher.publish(
            collection="kb",
            kb_id="kb-1",
            file_id="file-1",
            enabled=True,
            records=[
                VectorRecord(
                    id="new-record",
                    text="new evidence",
                    metadata={"kb_id": "kb-1", "file_id": "file-1"},
                )
            ],
            facts=[],
        )

    assert [record.id for record in vector_store.list_by_file("kb", "file-1")] == ["old-record"]
    assert [fact.fact_id for fact in fact_repo.all("kb-1")] == ["old-fact"]


def test_ingestion_exposes_only_version_hash_counts_and_terminal_state_identity():
    service = IngestionService(
        ParserRouter(parsers=[_RawTableParser()]),
        InMemoryVectorStore(),
        InMemoryTableFactRepository(),
        collection="kb",
        mapping_resolution=_resolution(),
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.ready
    assert result.artifact_identity.raw_content_hash == "sha256:fixture"
    assert result.artifact_identity.parser_name == "fixture-parser"
    assert result.artifact_identity.parser_version == "2.4.0"
    assert result.artifact_identity.normalizer_version
    assert result.artifact_identity.chunk_count == result.chunk_count
    assert result.artifact_identity.table_count == 1
    assert result.artifact_identity.table_row_count == 1
    assert result.artifact_identity.status == "ready"
    assert result.artifact_identity.reason is None
    assert "ACME" not in result.artifact_identity.model_dump_json()
    records = service._vector_store.list_by_file("kb", "file-1")
    assert records
    for record in records:
        assert record.metadata["raw_content_hash"] == "sha256:fixture"
        assert record.metadata["parser_name"] == "fixture-parser"
        assert record.metadata["parser_version"] == "2.4.0"
        assert record.metadata["normalizer_id"] == "deterministic-document-normalizer"
        assert record.metadata["normalizer_version"]


def test_ingestion_stays_pending_until_verified_collection_is_query_active():
    facts = InMemoryTableFactRepository()
    service = IngestionService(
        ParserRouter(parsers=[_RawTableParser()]),
        InMemoryVectorStore(),
        facts,
        collection="staging",
        query_collection_resolver=lambda _kb_id: "active",
        mapping_resolution=_resolution(),
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.pending_activation
    assert result.job.progress == 100
    assert result.artifact_identity.status == "pending_activation"
    assert result.artifact_identity.verified_collection == "staging"
    assert result.unpublished_facts
    assert facts.all("kb-1") == []


def test_candidate_ingestion_does_not_resolve_live_query_collection():
    def live_collection(_kb_id: str) -> str:
        raise AssertionError("candidate ingestion must not inspect the live embedding space")

    service = IngestionService(
        ParserRouter(parsers=[_RawTableParser()]),
        InMemoryVectorStore(),
        InMemoryTableFactRepository(),
        collection="staging",
        query_collection_resolver=live_collection,
        mapping_resolution=_resolution(),
    )

    result = service.ingest(_job(), path="", publish_facts=False)

    assert result.job.status is IngestionStatus.pending_activation
    assert result.artifact_identity.verified_collection == "staging"
    assert result.unpublished_facts


class _ProseOnlyParser:
    def supports(self, _content_type: str, _file_name: str) -> bool:
        return True

    def parse(self, _path, *, file_id, file_name, content_type) -> ParsedDocument:
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[
                ParsedBlock(
                    block_id="b1",
                    text="stable parser identity for prose evidence",
                    source_span="file",
                )
            ],
        )


def test_prose_only_parser_has_stable_identity_without_table_metadata():
    store = InMemoryVectorStore()
    service = IngestionService(
        ParserRouter(parsers=[_ProseOnlyParser()]),
        store,
        InMemoryTableFactRepository(),
        collection="kb",
    )
    job = _job().model_copy(
        update={
            "file_name": "notes.txt",
            "content_type": "text/plain",
        }
    )

    result = service.ingest(job, path="")

    expected_name = f"{_ProseOnlyParser.__module__}.{_ProseOnlyParser.__qualname__}"
    assert result.job.status is IngestionStatus.ready
    assert result.artifact_identity.parser_name == expected_name
    assert result.artifact_identity.parser_version == __version__
    record = store.list_by_file("kb", "file-1")[0]
    assert record.metadata["parser_name"] == expected_name
    assert record.metadata["parser_version"] == __version__
