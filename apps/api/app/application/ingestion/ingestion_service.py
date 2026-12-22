"""Single document-ingestion orchestration chain.

Parser -> DocumentNormalizer -> Evidence Builder -> Index Publisher ->
Retrieval Verifier.  Each responsibility has one owner and failures never
leave derivatives queryable for the failed publication attempt.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field

from app.application.ingestion.ingestion_evidence_builder import (
    IngestionEvidenceBuildResult,
    IngestionEvidenceBuilder,
    parser_family,
)
from app.application.ingestion.ingestion_index_publisher import (
    IngestionIndexPublisher,
    PublicationBackup,
)
from app.application.ingestion.ingestion_retrieval_verifier import (
    RetrievalVerificationRequest,
    RetrievalVerifier,
)
from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob, IngestionStatus
from app.domain.ingestion.normalization import (
    DeterministicDocumentNormalizer,
    DocumentNormalizer,
    NormalizedDocumentV1,
    resolve_parser_identity,
)
from app.domain.ingestion.parsers.base import (
    NeedsOcrError,
    XlsxTableBoundaryError,
    XlsxTableBoundaryReview,
)
from app.domain.ingestion.parsers.router import ParserRouter
from app.domain.ingestion.parsers.text_parser import TextDecodeError
from app.domain.retrieval.metadata import CHUNK_METADATA_SCHEMA_VERSION
from app.domain.table_facts.models import TABLE_FACT_SCHEMA_VERSION, TableFact
from app.domain.table_facts.repository import TableFactRepository
from app.domain.tokens.embedding_budget import EmbeddingInputBudget
from app.infrastructure.vector.base import VectorStore


class IngestionArtifactIdentityV1(BaseModel):
    schema_version: str = "ingestion-artifact-identity.v1"
    kb_id: str
    file_id: str
    raw_content_hash: str | None = None
    parser_name: str | None = None
    parser_version: str | None = None
    normalizer_id: str | None = None
    normalizer_version: str | None = None
    block_count: int = 0
    table_count: int = 0
    table_row_count: int = 0
    chunk_count: int = 0
    fact_count: int = 0
    chunk_metadata_schema_version: int = CHUNK_METADATA_SCHEMA_VERSION
    table_fact_schema_version: int = TABLE_FACT_SCHEMA_VERSION
    verified_collection: str | None = None
    status: str
    reason: str | None = None


class IngestionArtifactBindingV1(BaseModel):
    """Candidate-only immutable lineage attached before vector publication."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kb_id: str
    document_id: str
    revision_id: str
    revision_number: int
    revision_content_hash: str
    content_version_id: str
    content_manifest_hash: str


class IngestionResult(BaseModel):
    job: IngestionJob
    chunk_count: int = 0
    fact_count: int = 0
    review_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    quality_stats: dict[str, int] | None = None
    artifact_identity: IngestionArtifactIdentityV1
    unpublished_facts: list[TableFact] = Field(default_factory=list, exclude=True)
    ocr_pages: tuple[int, ...] = Field(default=(), exclude=True)
    text_decode_failed: bool = Field(default=False, exclude=True)
    xlsx_boundary_review: XlsxTableBoundaryReview | None = Field(default=None, exclude=True)


def candidate_source_suffix(display_name: str) -> str:
    suffix = Path(display_name).suffix.lower()
    if suffix and len(suffix) <= 16 and re.fullmatch(r"\.[a-z0-9_-]+", suffix):
        return suffix
    return ".bin"


class IngestionService:
    def __init__(
        self,
        parser_router: ParserRouter,
        vector_store: VectorStore,
        table_fact_repo: TableFactRepository,
        *,
        collection: str,
        collection_resolver: Callable[[str | None], str] | None = None,
        query_collection_resolver: Callable[[str | None], str] | None = None,
        mapping_resolution: MappingResolutionService | None = None,
        markdown_structural_ingestion: bool = False,
        markdown_chunk_target_chars: int = 800,
        markdown_chunk_overlap_chars: int = 80,
        normalizer: DocumentNormalizer | None = None,
        evidence_builder: IngestionEvidenceBuilder | None = None,
        index_publisher: IngestionIndexPublisher | None = None,
        retrieval_verifier: RetrievalVerifier | None = None,
        embedding_input_budget: Callable[[], EmbeddingInputBudget | None] | None = None,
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
        self._query_collection_resolver = query_collection_resolver
        self._normalizer = normalizer or DeterministicDocumentNormalizer()
        self._embedding_input_budget = embedding_input_budget
        self._evidence_builder = evidence_builder or IngestionEvidenceBuilder(
            mapping_resolution=mapping_resolution,
            markdown_structural_ingestion=markdown_structural_ingestion,
            markdown_chunk_target_chars=markdown_chunk_target_chars,
            markdown_chunk_overlap_chars=markdown_chunk_overlap_chars,
        )
        self._index_publisher = index_publisher or IngestionIndexPublisher(
            vector_store,
            table_fact_repo,
        )
        self._retrieval_verifier = retrieval_verifier or RetrievalVerifier(vector_store)

    def preview_chunks(
        self,
        job: IngestionJob,
        content: bytes,
        *,
        local_parser_router: ParserRouter,
        artifact_binding: IngestionArtifactBindingV1 | None = None,
    ) -> IngestionEvidenceBuildResult:
        with TemporaryDirectory(prefix="kb-chunk-preview-") as directory:
            path = Path(directory) / ("source" + candidate_source_suffix(job.file_name))
            path.write_bytes(content)
            normalized = self._parse_document(job, str(path), local_parser_router)
        return self._evidence_builder.build(
            normalized,
            job,
            artifact_binding=artifact_binding,
            build_table_facts=False,
        )

    def _parse_document(
        self,
        job: IngestionJob,
        path: str,
        router: ParserRouter,
    ) -> NormalizedDocumentV1:
        parser = router.select(job.content_type, job.file_name)
        parser_name, parser_version = resolve_parser_identity(parser)
        parsed = parser.parse(
            path,
            file_id=job.file_id,
            file_name=job.file_name,
            content_type=job.content_type,
        )
        return self._normalizer.normalize(
            parsed,
            parser_name=parser_name,
            parser_version=parser_version,
        )

    def ingest(
        self,
        job: IngestionJob,
        path: str,
        *,
        doc_company: str | None = None,
        collection: str | None = None,
        publish_facts: bool | None = None,
        artifact_binding: IngestionArtifactBindingV1 | None = None,
        on_stage: Callable[[IngestionJob], None] | None = None,
    ) -> IngestionResult:
        """Run one document through the only ingestion chain."""
        warnings: list[str] = []
        normalized: NormalizedDocumentV1 | None = None
        evidence: IngestionEvidenceBuildResult | None = None
        target_collection: str | None = None
        publication: PublicationBackup | None = None

        def _report() -> None:
            if on_stage is not None:
                on_stage(job)

        try:
            job.transition_to(IngestionStatus.parsing)
            _report()
            normalized = self._parse_document(job, path, self._parser_router)
            parsed = normalized.document

            job.transition_to(IngestionStatus.chunked)
            _report()
            evidence = self._evidence_builder.build(
                normalized,
                job,
                doc_company=doc_company,
                artifact_binding=artifact_binding,
                input_budget=(
                    self._embedding_input_budget() if self._embedding_input_budget else None
                ),
            )
            warnings.extend(evidence.warnings)
            if parsed.pdf_ocr_pages:
                ocr_text_pages = {block.page for block in parsed.blocks if block.kind == "ocr_text"}
                indexed_ocr_pages = {
                    record.metadata.get("page")
                    for record in evidence.records
                    if record.metadata.get("page") in ocr_text_pages
                    or record.metadata.get("chunk_type") in {"table_text", "table_row"}
                }
                if missing_pages := parsed.pdf_ocr_pages - indexed_ocr_pages:
                    raise NeedsOcrError("NEEDS_OCR: OCR 页面未生成可检索内容", pages=missing_pages)
            if not evidence.records:
                reason = "NO_TEXT_EVIDENCE: parser produced no retrievable prose or table text"
                job.fail(reason)
                _report()
                return self._result(
                    job,
                    normalized=normalized,
                    warnings=warnings + [reason],
                    quality_stats=evidence.quality_stats,
                    reason=reason,
                )

            target_collection = collection or self._resolve_collection(job.kb_id)
            if publish_facts is None:
                query_collection = (
                    self._query_collection_resolver(job.kb_id)
                    if self._query_collection_resolver is not None
                    else target_collection
                )
                should_publish_facts = target_collection == query_collection
            else:
                # Candidate rebuilds explicitly publish into an isolated collection.
                # Resolving the live query collection here would compare the old
                # active embedding space with the candidate provider before switch.
                query_collection = target_collection
                should_publish_facts = publish_facts
            publication = self._index_publisher.publish(
                collection=target_collection,
                kb_id=job.kb_id,
                file_id=job.file_id,
                enabled=job.enabled,
                records=evidence.records,
                facts=evidence.facts,
                publish_facts=should_publish_facts,
            )
            job.transition_to(IngestionStatus.indexed)
            _report()

            verification = self._retrieval_verifier.verify(
                RetrievalVerificationRequest(
                    collection=target_collection,
                    kb_id=job.kb_id,
                    file_id=job.file_id,
                    enabled=job.enabled,
                    records=evidence.records,
                )
            )
            terminal_status = (
                IngestionStatus.ready
                if should_publish_facts and verification.verified_collection == query_collection
                else IngestionStatus.pending_activation
            )
            job.transition_to(terminal_status)
            _report()
            return self._result(
                job,
                normalized=normalized,
                chunk_count=len(evidence.records),
                fact_count=len(evidence.facts),
                review_count=evidence.review_count,
                warnings=warnings,
                quality_stats=evidence.quality_stats,
                verified_collection=verification.verified_collection,
                unpublished_facts=[] if should_publish_facts else evidence.facts,
            )
        except NeedsOcrError as exc:
            job.needs_ocr(str(exc))
            _report()
            return self._result(
                job,
                normalized=normalized,
                warnings=warnings + [str(exc)],
                reason=str(exc),
                ocr_pages=exc.pages,
            )
        except Exception as exc:
            reason = str(exc)
            if publication is not None:
                try:
                    publication.rollback()
                except Exception as cleanup_exc:
                    reason = f"{reason}; DERIVATIVE_ROLLBACK_FAILED: {cleanup_exc}"
            job.fail(reason)
            _report()
            return self._result(
                job,
                normalized=normalized,
                chunk_count=len(evidence.records) if evidence else 0,
                fact_count=len(evidence.facts) if evidence else 0,
                review_count=evidence.review_count if evidence else 0,
                warnings=warnings + [reason],
                quality_stats=evidence.quality_stats if evidence else None,
                reason=reason,
                text_decode_failed=isinstance(exc, TextDecodeError),
                xlsx_boundary_review=exc.review
                if isinstance(exc, XlsxTableBoundaryError)
                else None,
            )

    def collection_for_kb(self, kb_id: str | None) -> str:
        return self._resolve_collection(kb_id)

    def publish_table_facts(self, *, kb_id: str, facts: list[TableFact]):
        return self._index_publisher.publish_kb_facts(kb_id=kb_id, facts=facts)

    def _resolve_collection(self, kb_id: str | None) -> str:
        if self._collection_resolver is None:
            return self._collection
        return self._collection_resolver(kb_id)

    @staticmethod
    def _result(
        job: IngestionJob,
        *,
        normalized: NormalizedDocumentV1 | None,
        chunk_count: int = 0,
        fact_count: int = 0,
        review_count: int = 0,
        warnings: list[str] | None = None,
        quality_stats: dict[str, int] | None = None,
        verified_collection: str | None = None,
        reason: str | None = None,
        unpublished_facts: list[TableFact] | None = None,
        ocr_pages: tuple[int, ...] = (),
        text_decode_failed: bool = False,
        xlsx_boundary_review: XlsxTableBoundaryReview | None = None,
    ) -> IngestionResult:
        metrics = normalized.metrics if normalized is not None else None
        return IngestionResult(
            job=job,
            chunk_count=chunk_count,
            fact_count=fact_count,
            review_count=review_count,
            warnings=warnings or [],
            quality_stats=quality_stats,
            ocr_pages=ocr_pages,
            text_decode_failed=text_decode_failed,
            xlsx_boundary_review=xlsx_boundary_review,
            artifact_identity=IngestionArtifactIdentityV1(
                kb_id=job.kb_id,
                file_id=job.file_id,
                raw_content_hash=job.content_hash,
                parser_name=normalized.parser_name if normalized else None,
                parser_version=normalized.parser_version if normalized else None,
                normalizer_id=normalized.normalizer_name if normalized else None,
                normalizer_version=normalized.normalizer_version if normalized else None,
                block_count=metrics.block_count if metrics else 0,
                table_count=metrics.table_count if metrics else 0,
                table_row_count=metrics.table_row_count if metrics else 0,
                chunk_count=chunk_count,
                fact_count=fact_count,
                verified_collection=verified_collection,
                status=job.status.value,
                reason=reason,
            ),
            unpublished_facts=unpublished_facts or [],
        )


__all__ = [
    "IngestionArtifactBindingV1",
    "IngestionArtifactIdentityV1",
    "IngestionResult",
    "IngestionService",
    "parser_family",
]
