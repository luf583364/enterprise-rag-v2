"""Ingestion orchestration (P2 / TM-1).

Drives one document through `uploaded → parsing → chunked → indexed → ready`,
rebuilding derived artifacts idempotently (delete-by-file then upsert). Any
failure lands the job in `failed` with the reason, never a half-state.

Table facts go through the `MappingResolutionService`: high-confidence tables
become facts, low-confidence ones are queued for one-time review or kept as
text — the service never guesses a column layout (the D5 discipline). Without a
resolution service, table-facts are skipped with a warning. The quality gate
runs on vector chunks only, never on table-facts.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.application.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import DocumentContext, ParsedDocument
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.retrieval.chunker import chunk_document
from app.domain.retrieval.quality import filter_low_quality
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import TableFactRepository
from app.infrastructure.vector.base import VectorStore


class IngestionResult(BaseModel):
    job: IngestionJob
    chunk_count: int = 0
    fact_count: int = 0
    review_count: int = 0
    warnings: list[str] = []
    quality_stats: dict[str, int] | None = None


def parser_family(content_type: str, file_name: str) -> str:
    name = file_name.lower()
    if name.endswith(".xlsx") or "spreadsheet" in content_type:
        return "xlsx"
    if name.endswith(".docx") or "wordprocessingml" in content_type:
        return "docx"
    if name.endswith(".pdf") or content_type == "application/pdf":
        return "pdf"
    return "unknown"


class IngestionService:
    def __init__(
        self,
        parser_router: ParserRouter,
        vector_store: VectorStore,
        table_fact_repo: TableFactRepository,
        *,
        collection: str,
        mapping_resolution: MappingResolutionService | None = None,
    ) -> None:
        self._parser_router = parser_router
        self._vector_store = vector_store
        self._table_fact_repo = table_fact_repo
        self._collection = collection
        self._mapping_resolution = mapping_resolution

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

            facts, review_count = self._build_facts(doc, job, doc_company, warnings)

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
                review_count=review_count,
                warnings=warnings,
                quality_stats=quality_stats.to_dict(),
            )
        except Exception as exc:
            job.fail(str(exc))
            return IngestionResult(job=job, warnings=warnings + [str(exc)])

    def _build_facts(
        self,
        doc: ParsedDocument,
        job: IngestionJob,
        doc_company: str | None,
        warnings: list[str],
    ) -> tuple[list[TableFact], int]:
        if self._mapping_resolution is None:
            for table in doc.tables:
                warnings.append(
                    f"table {table.table_id}: no mapping resolution service; table-facts skipped"
                )
            return [], 0

        family = parser_family(job.content_type, job.file_name)
        facts: list[TableFact] = []
        review_count = 0
        for table in doc.tables:
            if doc_company:
                table = _with_known_company(table, doc, doc_company)
            res = self._mapping_resolution.resolve(
                table, kb_id=job.kb_id, file_id=job.file_id, parser_family=family
            )
            facts.extend(res.facts)
            if res.enqueued_for_review:
                review_count += 1
                warnings.append(
                    f"table {table.table_id}: queued for mapping review "
                    f"(sig {res.result.signature_hash})"
                )
            elif res.result.decision == "fallback_text":
                warnings.append(f"table {table.table_id}: low confidence, kept as text (no facts)")
        return facts, review_count


def _with_known_company(table, doc: ParsedDocument, doc_company: str):
    ctx = table.context or DocumentContext(file_id=doc.file_id, file_name=doc.file_name)
    return table.model_copy(
        update={"context": ctx.model_copy(update={"known_company": doc_company})}
    )
