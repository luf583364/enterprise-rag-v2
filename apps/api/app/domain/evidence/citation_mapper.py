"""Canonical citation projection shared by API and future Evidence ingestion."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.agent_run.execution_result import (
    BusinessRecordsPayload,
    DocumentExcerpt,
)
from app.domain.retrieval.evidence import EvidenceItem

_PREVIEW_LIMIT = 160
_DB_PREVIEW_LIMIT = 240


class CitationProjection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    citation_id: str
    source_type: Literal["table_fact", "chunk", "db_row"]
    file_id: str | None = None
    file_name: str | None = None
    page: int | None = None
    table_id: str | None = None
    score: float | None = None
    source_span: str | None = None
    preview_text: str | None = None


def canonical_citations_from_evidence(
    items: Sequence[EvidenceItem],
) -> list[CitationProjection]:
    """Legacy RAG projection routed through the canonical document mapper."""

    return _canonical_document_citations(items)


def canonical_citations_from_document_excerpts(
    items: Sequence[DocumentExcerpt],
) -> list[CitationProjection]:
    """V1 typed-payload projection with the same wire semantics as legacy RAG."""

    return _canonical_document_citations(items)


def canonical_citations_from_business_records(
    payload: BusinessRecordsPayload,
    *,
    citation_namespace: str,
) -> list[CitationProjection]:
    """Project governed DB rows without consulting a database or raw query metadata."""

    namespace = citation_namespace.strip() or "db_result"
    return [
        CitationProjection(
            citation_id=f"db:{namespace}:{index}",
            source_type="db_row",
            source_span=f"row:{index}",
            preview_text=_db_preview(payload.columns, item.values),
        )
        for index, item in enumerate(payload.records, start=1)
    ]


def _canonical_document_citations(
    items: Sequence[EvidenceItem | DocumentExcerpt],
) -> list[CitationProjection]:
    return [
        CitationProjection(
            citation_id=f"c{index}",
            source_type=item.source_type,
            file_id=item.file_id or None,
            file_name=item.file_name,
            page=item.page,
            table_id=item.table_id,
            source_span=item.source_span,
            score=(
                round(score, 4)
                if (score := _document_score(item)) is not None
                else None
            ),
            preview_text=_preview(item.text),
        )
        for index, item in enumerate(items, start=1)
    ]


def _document_score(item: EvidenceItem | DocumentExcerpt) -> float | None:
    if isinstance(item, DocumentExcerpt):
        return item.retrieval_score
    return item.score


def _preview(text: str) -> str:
    return " ".join(str(text or "").split())[:_PREVIEW_LIMIT]


def _db_preview(columns: Sequence[str], values: dict[str, object]) -> str:
    preview = "; ".join(f"{column}={values[column]}" for column in columns)
    return preview[:_DB_PREVIEW_LIMIT]
