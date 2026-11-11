"""Ingestion state machine + orchestration (P2)."""

import pytest

from app.application.ingestion.ingestion_service import IngestionService
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IllegalTransition, IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import (
    ParsedDocument,
    ParsedTable,
    ParsedTableRow,
)
from app.domain.ingestion.parsers.router import ParserRouter, UnsupportedDocument
from app.domain.retrieval.chunker import MAX_EMBEDDING_RECORD_CHARS
from app.domain.table_facts.registry import InMemoryMappingRegistry
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.table_facts.review_store import InMemoryReviewStore
from app.infrastructure.vector.memory_store import InMemoryVectorStore


def _job() -> IngestionJob:
    return IngestionJob(
        job_id="j1",
        kb_id="kb1",
        file_id="f1",
        file_name="a.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def test_state_machine_happy_path():
    job = _job()
    for target in (
        IngestionStatus.parsing,
        IngestionStatus.chunked,
        IngestionStatus.indexed,
        IngestionStatus.ready,
    ):
        job.transition_to(target)
    assert job.status is IngestionStatus.ready


def test_pending_activation_is_terminal_and_not_ready():
    job = _job()
    for target in (
        IngestionStatus.parsing,
        IngestionStatus.chunked,
        IngestionStatus.indexed,
        IngestionStatus.pending_activation,
    ):
        job.transition_to(target)

    assert job.status is IngestionStatus.pending_activation
    assert job.progress == 100
    with pytest.raises(IllegalTransition):
        job.transition_to(IngestionStatus.ready)


def test_state_machine_rejects_illegal_skip():
    job = _job()
    with pytest.raises(IllegalTransition):
        job.transition_to(IngestionStatus.ready)  # uploaded → ready not allowed


def test_fail_is_reachable_and_terminal():
    job = _job()
    job.transition_to(IngestionStatus.parsing)
    job.fail("parser blew up")
    assert job.status is IngestionStatus.failed
    assert job.error == "parser blew up"
    with pytest.raises(IllegalTransition):
        job.transition_to(IngestionStatus.parsing)  # failed is terminal


# --- a fake parser so the orchestration is testable without heavy deps ---
class _FakeParser:
    def supports(self, content_type: str, file_name: str) -> bool:
        return True

    def parse(self, path, *, file_id, file_name, content_type) -> ParsedDocument:
        return ParsedDocument(
            file_id=file_id,
            file_name=file_name,
            content_type=content_type,
            blocks=[],
            tables=[
                ParsedTable(
                    table_id="t1",
                    headers=["公司", "型号"],
                    rows=[ParsedTableRow(row_id="r1", cells={"公司": "新创碳谷", "型号": "XC-12"})],
                )
            ],
        )


def _service(
    with_resolution: bool = True,
) -> tuple[IngestionService, InMemoryVectorStore, InMemoryTableFactRepository]:
    vs = InMemoryVectorStore()
    repo = InMemoryTableFactRepository()
    resolution = (
        MappingResolutionService(InMemoryMappingRegistry(), InMemoryReviewStore())
        if with_resolution
        else None
    )
    svc = IngestionService(
        ParserRouter(parsers=[_FakeParser()]),
        vs,
        repo,
        collection="kb_default",
        mapping_resolution=resolution,
    )
    return svc, vs, repo


def test_ingest_reaches_ready_and_auto_infers_facts():
    # the fake table has 公司/型号 columns → company_source=column auto-accepts
    svc, vs, repo = _service(with_resolution=True)
    result = svc.ingest(_job(), path="")
    assert result.job.status is IngestionStatus.ready
    assert result.fact_count == 1
    assert vs.count("kb_default") == 1
    assert repo.query_by_company("kb1", "新创碳谷")[0].product_model == "XC-12"


def test_ingest_skips_facts_with_warning_when_no_resolution():
    svc, _vs, repo = _service(with_resolution=False)
    result = svc.ingest(_job(), path="")
    assert result.job.status is IngestionStatus.ready  # still chunks
    assert result.fact_count == 0
    assert any("no mapping resolution" in w for w in result.warnings)
    assert repo.all("kb1") == []  # never guessed a column


def test_ingest_lands_failed_on_parse_error():
    class _Boom:
        def supports(self, *_a, **_k):
            return True

        def parse(self, *_a, **_k):
            raise RuntimeError("parse exploded")

    svc = IngestionService(
        ParserRouter(parsers=[_Boom()]),
        InMemoryVectorStore(),
        InMemoryTableFactRepository(),
        collection="kb_default",
    )
    result = svc.ingest(_job(), path="")
    assert result.job.status is IngestionStatus.failed
    assert "parse exploded" in result.job.error


def test_ingest_splits_oversized_table_text_before_embedding():
    class _LongTableParser:
        def supports(self, *_args, **_kwargs) -> bool:
            return True

        def parse(self, _path, *, file_id, file_name, content_type) -> ParsedDocument:
            return ParsedDocument(
                file_id=file_id,
                file_name=file_name,
                content_type=content_type,
                tables=[
                    ParsedTable(
                        table_id="t-long",
                        headers=["description"],
                        rows=[ParsedTableRow(row_id="r1", cells={"description": "甲" * 4_500})],
                    )
                ],
            )

    class _BoundedEmbedder:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            assert max(len(text) for text in texts) <= MAX_EMBEDDING_RECORD_CHARS
            return [[1.0] for _text in texts]

        def embed_query(self, _text: str) -> list[float]:
            return [1.0]

    vector_store = InMemoryVectorStore(embedder=_BoundedEmbedder())
    service = IngestionService(
        ParserRouter(parsers=[_LongTableParser()]),
        vector_store,
        InMemoryTableFactRepository(),
        collection="kb_default",
        mapping_resolution=MappingResolutionService(
            InMemoryMappingRegistry(), InMemoryReviewStore()
        ),
    )

    result = service.ingest(_job(), path="")

    assert result.job.status is IngestionStatus.ready
    records = list(vector_store._collections["kb_default"].values())
    assert len(records) == 3
    assert all(len(record.text) <= MAX_EMBEDDING_RECORD_CHARS for record in records)
    assert {record.metadata["row_id"] for record in records} == {"r1"}


def test_router_raises_on_unsupported():
    with pytest.raises(UnsupportedDocument):
        ParserRouter(parsers=[]).select("application/x-msdownload", "a.exe")
