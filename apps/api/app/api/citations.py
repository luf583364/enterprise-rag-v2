"""API-layer citation whitelist mapping.

Internal EvidenceItem can carry retrieval-only fields. The wire contract only
exposes CitationItem's safe fields and never leaks local paths or raw metadata.
"""

from __future__ import annotations

from app.application.execution.tool_payload_adapters import db_result_to_business_records
from app.domain.agent_run.execution_result import (
    BusinessRecordsPayload,
    DocumentExcerptsPayload,
)
from app.domain.db.models import DbResultDTO
from app.domain.evidence.citation_mapper import (
    CitationProjection,
    canonical_citations_from_business_records,
    canonical_citations_from_document_excerpts,
    canonical_citations_from_evidence,
)
from app.domain.retrieval.evidence import EvidenceItem
from app.schemas.events import CitationItem


def citation_items_from_evidence(items: list[EvidenceItem]) -> list[CitationItem]:
    return _to_wire(canonical_citations_from_evidence(items))


def citation_items_from_document_excerpts(
    payload: DocumentExcerptsPayload,
) -> list[CitationItem]:
    return _to_wire(canonical_citations_from_document_excerpts(payload.excerpts))


def citation_items_from_business_records(
    payload: BusinessRecordsPayload,
    *,
    citation_namespace: str,
) -> list[CitationItem]:
    return _to_wire(
        canonical_citations_from_business_records(
            payload,
            citation_namespace=citation_namespace,
        )
    )


def citation_items_from_db_result(result: DbResultDTO) -> list[CitationItem]:
    """Compatibility bridge: safe DB DTO -> typed payload -> canonical mapper."""

    if not result.rows:
        return []
    return citation_items_from_business_records(
        db_result_to_business_records(result),
        citation_namespace=str(result.query_meta.get("query_type") or "db_result"),
    )


def _to_wire(projections: list[CitationProjection]) -> list[CitationItem]:
    return [CitationItem.model_validate(item.model_dump()) for item in projections]
