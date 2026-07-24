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

from collections.abc import Callable

from pydantic import BaseModel

from app.application.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.parsers.base import (
    DocumentContext,
    NeedsOcrError,
    ParsedDocument,
    SourceType,
)
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.table_continuation import link_continued_tables
from app.domain.retrieval.chunker import (
    DEFAULT_MAX_CHARS,
    chunk_document,
    split_records_for_embedding,
)
from app.domain.retrieval.metadata import ProductKnowledgeMetadata
from app.domain.retrieval.quality import filter_low_quality
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.preprocess import preprocess_table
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
        collection_resolver: Callable[[str | None], str] | None = None,
        mapping_resolution: MappingResolutionService | None = None,
        markdown_structural_ingestion: bool = False,
        markdown_chunk_target_chars: int = 800,
        markdown_chunk_overlap_chars: int = 80,
    ) -> None:
        if markdown_chunk_target_chars < 80:
            raise ValueError("markdown_chunk_target_chars must be at least 80")
        if (
            markdown_chunk_overlap_chars < 0
            or markdown_chunk_overlap_chars >= markdown_chunk_target_chars
        ):
            raise ValueError(
                "markdown_chunk_overlap_chars must be non-negative and smaller "
                "than markdown_chunk_target_chars"
            )
        self._parser_router = parser_router
        self._vector_store = vector_store
        self._table_fact_repo = table_fact_repo
        self._collection = collection
        self._collection_resolver = collection_resolver
        self._mapping_resolution = mapping_resolution
        self._markdown_structural_ingestion = markdown_structural_ingestion
        self._markdown_chunk_target_chars = markdown_chunk_target_chars
        self._markdown_chunk_overlap_chars = markdown_chunk_overlap_chars

    def ingest(
        self,
        job: IngestionJob,
        path: str,
        *,
        doc_company: str | None = None,
        collection: str | None = None,
        on_stage: Callable[[IngestionJob], None] | None = None,
    ) -> IngestionResult:
        """`on_stage` (P1-1) fires after every status transition below, so an
        async caller can mirror stage/progress into the durable job store and
        append a log line — the sync path (on_stage=None) is unchanged."""
        warnings: list[str] = []

        def _report() -> None:
            if on_stage is not None:
                on_stage(job)

        try:
            job.transition_to(IngestionStatus.parsing)
            _report()
            parser = self._parser_router.select(job.content_type, job.file_name)
            doc = parser.parse(
                path, file_id=job.file_id, file_name=job.file_name, content_type=job.content_type
            )

            job.transition_to(IngestionStatus.chunked)
            _report()
            # Real XLSX/DOCX parsers emit raw_matrix with rows=[]; preprocess
            # before rendering text evidence so table knowledge cannot vanish
            # when TableFact inference falls back or waits for review.
            preprocessed_tables = link_continued_tables(
                [preprocess_table(table) for table in doc.tables],
                doc.blocks,
            )
            preprocessed_doc = doc.model_copy(update={"tables": preprocessed_tables})
            prose_doc = preprocessed_doc.model_copy(update={"tables": []})
            knowledge_metadata = (
                ProductKnowledgeMetadata.model_validate(job.knowledge_metadata)
                if job.knowledge_metadata
                else None
            )
            use_markdown_structure = self._markdown_structural_ingestion and _is_markdown(
                job.content_type, job.file_name
            )
            records = chunk_document(
                prose_doc,
                job.kb_id,
                max_chars=(
                    self._markdown_chunk_target_chars
                    if use_markdown_structure
                    else DEFAULT_MAX_CHARS
                ),
                structure_aware=use_markdown_structure,
                overlap_chars=(self._markdown_chunk_overlap_chars if use_markdown_structure else 0),
                knowledge_metadata=knowledge_metadata,
            )
            for table in preprocessed_tables:
                records.extend(
                    render_table_text_records(
                        table,
                        kb_id=job.kb_id,
                        file_id=job.file_id,
                        file_name=job.file_name,
                        knowledge_metadata=knowledge_metadata,
                    )
                )
            kept_records, quality_stats = filter_low_quality(records)
            kept_records = split_records_for_embedding(kept_records)

            facts, review_count = self._build_facts(preprocessed_doc, job, doc_company, warnings)

            if not kept_records:
                job.fail("NO_TEXT_EVIDENCE: parser produced no retrievable prose or table text")
                _report()
                return IngestionResult(
                    job=job,
                    warnings=warnings + [job.error or "NO_TEXT_EVIDENCE"],
                    quality_stats=quality_stats.to_dict(),
                )

            target_collection = collection or self._resolve_collection(job.kb_id)
            # Idempotent rebuild: drop this file's prior derived rows first.
            self._vector_store.delete_by_file(target_collection, job.file_id)
            for record in kept_records:
                record.metadata["enabled"] = job.enabled
            self._vector_store.upsert(target_collection, kept_records)
            self._table_fact_repo.delete_by_file(job.file_id)
            # Retrieval enablement is a reversible state on the file, not a
            # request to discard derived facts. The retrieval planner applies
            # the same file-state gate to facts and vector chunks.
            self._table_fact_repo.add_many(facts)
            job.transition_to(IngestionStatus.indexed)
            _report()

            job.transition_to(IngestionStatus.ready)
            _report()
            return IngestionResult(
                job=job,
                chunk_count=len(kept_records),
                fact_count=len(facts),
                review_count=review_count,
                warnings=warnings,
                quality_stats=quality_stats.to_dict(),
            )
        except NeedsOcrError as exc:
            job.needs_ocr(str(exc))
            _report()
            return IngestionResult(job=job, warnings=warnings + [str(exc)])
        except Exception as exc:
            job.fail(str(exc))
            _report()
            return IngestionResult(job=job, warnings=warnings + [str(exc)])

    def collection_for_kb(self, kb_id: str | None) -> str:
        return self._resolve_collection(kb_id)

    def _resolve_collection(self, kb_id: str | None) -> str:
        if self._collection_resolver is None:
            return self._collection
        return self._collection_resolver(kb_id)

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


def _is_markdown(content_type: str, file_name: str) -> bool:
    normalized_type = content_type.lower().split(";", 1)[0]
    return file_name.lower().endswith(".md") or normalized_type in {
        "text/markdown",
        "text/x-markdown",
        "application/x-markdown",
    }


def _with_known_company(table, doc: ParsedDocument, doc_company: str):
    ctx = table.context or DocumentContext(
        file_id=doc.file_id,
        file_name=doc.file_name,
        source_type=_source_type_for_document(doc),
    )
    return table.model_copy(
        update={"context": ctx.model_copy(update={"known_company": doc_company})}
    )


def _source_type_for_document(doc: ParsedDocument) -> SourceType:
    family = parser_family(doc.content_type, doc.file_name)
    if family in {"xlsx", "docx", "pdf"}:
        return family
    raise ValueError(f"unknown source_type for file {doc.file_name!r}")
