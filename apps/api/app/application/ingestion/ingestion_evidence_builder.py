"""Build retrievable evidence and governed table facts from one normalized document."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from app.application.data_services.mapping_resolution_service import MappingResolutionService
from app.domain.ingestion.models import IngestionJob
from app.domain.ingestion.normalization import NormalizedDocumentV1
from app.domain.ingestion.parsers.base import DocumentContext, ParsedDocument, SourceType
from app.domain.retrieval.chunker import (
    DEFAULT_MAX_CHARS,
    chunk_document,
    split_records_for_embedding,
)
from app.domain.retrieval.metadata import ProductKnowledgeMetadata
from app.domain.retrieval.quality import filter_low_quality
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.domain.table_facts.models import TableFact
from app.domain.tokens.embedding_budget import EmbeddingInputBudget
from app.infrastructure.vector.base import VectorRecord

if TYPE_CHECKING:
    from app.application.ingestion.ingestion_service import IngestionArtifactBindingV1


class IngestionEvidenceBuildResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    records: list[VectorRecord]
    facts: list[TableFact]
    review_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    quality_stats: dict[str, int]


class IngestionEvidenceBuilder:
    def __init__(
        self,
        *,
        mapping_resolution: MappingResolutionService | None = None,
        markdown_structural_ingestion: bool = False,
        markdown_chunk_target_chars: int = 800,
        markdown_chunk_overlap_chars: int = 80,
    ) -> None:
        self._mapping_resolution = mapping_resolution
        self._markdown_structural_ingestion = markdown_structural_ingestion
        self._markdown_chunk_target_chars = markdown_chunk_target_chars
        self._markdown_chunk_overlap_chars = markdown_chunk_overlap_chars

    def build(
        self,
        normalized: NormalizedDocumentV1,
        job: IngestionJob,
        *,
        doc_company: str | None = None,
        artifact_binding: "IngestionArtifactBindingV1 | None" = None,
        input_budget: EmbeddingInputBudget | None = None,
        build_table_facts: bool = True,
    ) -> IngestionEvidenceBuildResult:
        doc = normalized.document
        prose_doc = doc.model_copy(update={"tables": []})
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
                self._markdown_chunk_target_chars if use_markdown_structure else DEFAULT_MAX_CHARS
            ),
            structure_aware=use_markdown_structure
            or any(block.heading_path for block in doc.blocks),
            overlap_chars=(self._markdown_chunk_overlap_chars if use_markdown_structure else 0),
            knowledge_metadata=knowledge_metadata,
        )
        for table in doc.tables:
            records.extend(
                render_table_text_records(
                    table,
                    kb_id=job.kb_id,
                    file_id=job.file_id,
                    file_name=job.file_name,
                    knowledge_metadata=knowledge_metadata,
                    input_budget=input_budget,
                )
            )
        native_pdf_pages = (
            frozenset(
                block.page
                for block in doc.blocks
                if block.page is not None and block.kind == "paragraph"
            )
            if parser_family(doc.content_type, doc.file_name) == "pdf"
            else frozenset()
        )
        kept_records, quality_stats = filter_low_quality(records, native_pdf_pages=native_pdf_pages)
        kept_records = split_records_for_embedding(kept_records, input_budget=input_budget)
        _attach_artifact_identity(
            kept_records,
            job,
            normalized,
            artifact_binding=artifact_binding,
        )
        facts, review_count, warnings = (
            self._build_facts(doc, job, doc_company) if build_table_facts else ([], 0, [])
        )
        warnings = [*normalized.warnings, *warnings]
        return IngestionEvidenceBuildResult(
            records=kept_records,
            facts=facts,
            review_count=review_count,
            warnings=warnings,
            quality_stats=quality_stats.to_dict(),
        )

    def _build_facts(
        self,
        doc: ParsedDocument,
        job: IngestionJob,
        doc_company: str | None,
    ) -> tuple[list[TableFact], int, list[str]]:
        warnings: list[str] = []
        if self._mapping_resolution is None:
            for table in doc.tables:
                warnings.append(
                    f"table {table.table_id}: no mapping resolution service; table-facts skipped"
                )
            return [], 0, warnings

        family = parser_family(job.content_type, job.file_name)
        facts: list[TableFact] = []
        review_count = 0
        for table in doc.tables:
            if doc_company:
                table = _with_known_company(table, doc, doc_company)
            resolution = self._mapping_resolution.resolve(
                table,
                kb_id=job.kb_id,
                file_id=job.file_id,
                parser_family=family,
            )
            facts.extend(resolution.facts)
            if resolution.enqueued_for_review:
                review_count += 1
                warnings.append(
                    f"table {table.table_id}: queued for mapping review "
                    f"(sig {resolution.result.signature_hash})"
                )
            elif resolution.result.decision == "fallback_text":
                warnings.append(f"table {table.table_id}: low confidence, kept as text (no facts)")
        return facts, review_count, warnings


def _attach_artifact_identity(
    records: list[VectorRecord],
    job: IngestionJob,
    normalized: NormalizedDocumentV1,
    *,
    artifact_binding: "IngestionArtifactBindingV1 | None" = None,
) -> None:
    """Persist safe identity fields with every derived evidence record."""
    identity = {
        "raw_content_hash": job.content_hash,
        "parser_name": normalized.parser_name,
        "parser_version": normalized.parser_version,
        "normalizer_id": normalized.normalizer_name,
        "normalizer_version": normalized.normalizer_version,
    }
    if artifact_binding is not None:
        if artifact_binding.kb_id != job.kb_id or artifact_binding.document_id != job.file_id:
            raise ValueError("candidate artifact binding does not match the ingestion job")
        identity.update(
            {
                "document_id": artifact_binding.document_id,
                "revision_id": artifact_binding.revision_id,
                "revision_number": artifact_binding.revision_number,
                "revision_content_hash": artifact_binding.revision_content_hash,
                "content_version_id": artifact_binding.content_version_id,
                "content_manifest_hash": artifact_binding.content_manifest_hash,
            }
        )
    diagnostics = normalized.xlsx_diagnostics
    if diagnostics is not None:
        identity.update(
            {
                "xlsx_diagnostics_schema_version": diagnostics.schema_version,
                "xlsx_macro_present": diagnostics.macro_present,
                "xlsx_external_link_count": diagnostics.external_link_count,
                "xlsx_hidden_sheet_count": diagnostics.hidden_sheet_count,
                "xlsx_formula_cell_count": diagnostics.formula_cell_count,
                "xlsx_formula_cache_missing_count": (
                    diagnostics.formula_cached_value_missing_count
                ),
                "xlsx_worksheet_count": diagnostics.worksheet_count,
                "xlsx_table_count": diagnostics.table_count,
                "xlsx_non_empty_cell_count": diagnostics.non_empty_cell_count,
                "xlsx_policy_reason_codes": list(normalized.reason_codes),
            }
        )
    for record in records:
        record.metadata.update(identity)


def parser_family(content_type: str, file_name: str) -> str:
    name = file_name.lower()
    if name.endswith(".xlsx") or "spreadsheet" in content_type:
        return "xlsx"
    if name.endswith(".docx") or "wordprocessingml" in content_type:
        return "docx"
    if name.endswith(".pdf") or content_type == "application/pdf":
        return "pdf"
    return "unknown"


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
