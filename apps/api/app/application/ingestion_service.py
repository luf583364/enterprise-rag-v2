"""Ingestion orchestration (P2 dispatch item 2).

Drives one document through the status machine
`uploaded → parsing → chunked → indexed → ready`, rebuilding derived artifacts
idempotently (delete-by-file then upsert, so a repeated run never dirty-writes —
P2 exit gate). Any failure lands the job in `failed` with the reason, never a
half-state.

The table→fact mapping is supplied by an injected `mapping_resolver`. When it
returns `None` for an unfamiliar table, the service records a warning and skips
table-fact indexing for that table rather than guessing a column layout — the
D5 discipline. Real parsers/vector backends are injected, so this orchestration
is fully testable with fakes before the heavy deps exist."""

from __future__ import annotations

from typing import Callable

from pydantic import BaseModel

from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.retrieval.chunker import chunk_document
from app.domain.retrieval.quality import filter_low_quality
from app.domain.table_facts.indexer import index_table
from app.domain.table_facts.models import TableSchemaMapping
from app.domain.table_facts.repository import TableFactRepository
from app.infrastructure.vector.base import VectorStore

MappingResolver = Callable[[ParsedTable], TableSchemaMapping | None]


class IngestionResult(BaseModel):
    job: IngestionJob
    chunk_count: int = 0
    fact_count: int = 0
    warnings: list[str] = []
    quality_stats: dict[str, int] | None = None


class IngestionService:
    def __init__(
        self,
        parser_router: ParserRouter,
        vector_store: VectorStore,
        table_fact_repo: TableFactRepository,
        *,
        collection: str,
        mapping_resolver: MappingResolver | None = None,
    ) -> None:
        self._parser_router = parser_router
        self._vector_store = vector_store
        self._table_fact_repo = table_fact_repo
        self._collection = collection
        self._mapping_resolver = mapping_resolver

    def ingest(
        self, job: IngestionJob, path: str, *, doc_company: str | None = None
    ) -> IngestionResult:
        warnings: list[str] = []
        try:
            job.transition_to(IngestionStatus.parsing)
            parser = self._parser_router.select(job.content_type, job.file_name)
            doc = parser.parse(
                path, file_id=job.file_id, file_name=job.file_name, content_type=job.content_type
            )

            job.transition_to(IngestionStatus.chunked)
            records = chunk_document(doc, job.kb_id)
            kept_records, quality_stats = filter_low_quality(records)

            facts = []
            for table in doc.tables:
                mapping = self._mapping_resolver(table) if self._mapping_resolver else None
                if mapping is None:
                    warnings.append(
                        f"table {table.table_id}: no confirmed schema mapping; "
                        "table-facts skipped (needs human confirmation)"
                    )
                    continue
                facts.extend(
                    index_table(
                        table,
                        mapping,
                        kb_id=job.kb_id,
                        file_id=job.file_id,
                        doc_company=doc_company,
                    )
                )

            # Idempotent rebuild: drop this file's prior derived rows first.
            self._vector_store.delete_by_file(self._collection, job.file_id)
            self._vector_store.upsert(self._collection, kept_records)
            self._table_fact_repo.delete_by_file(job.file_id)
            self._table_fact_repo.add_many(facts)
            job.transition_to(IngestionStatus.indexed)

            job.transition_to(IngestionStatus.ready)
            return IngestionResult(
                job=job,
                chunk_count=len(kept_records),
                fact_count=len(facts),
                warnings=warnings,
                quality_stats=quality_stats.to_dict(),
            )
        except Exception as exc:
            job.fail(str(exc))
            return IngestionResult(job=job, warnings=warnings + [str(exc)])
