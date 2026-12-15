"""Canonical citation projection shared by API and future Evidence ingestion."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_serializer

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    OrderRangeRecordsPayloadV1,
    DocumentExcerpt,
)
from app.domain.retrieval.evidence import EvidenceItem
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.execution_result import SourceProvenance
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.query_routing.hashing import canonical_sha256

_PREVIEW_LIMIT = 160
_DB_PREVIEW_LIMIT = 240


def document_citation_item(
    *,
    evidence_id: str,
    evidence_hash: str,
    content: DocumentSupportContent,
    provenance: tuple[SourceProvenance, ...],
    require_lineage: bool = False,
) -> CitationCatalogItemV1:
    """One Evidence-owned document locator for old and Goal-only paths."""
    lineage = content.knowledge_base_lineage
    if require_lineage and lineage is None:
        raise ValueError("every document citation requires exact lineage")
    if lineage is not None:
        if (
            content.knowledge_base_id != lineage.kb_id
            or content.file_id != lineage.document_id
            or content.source_type != lineage.source_kind
        ):
            raise ValueError("server Citation lineage document binding mismatch")
        expected_index_version = (
            lineage.document_index_version_id
            if lineage.source_kind == "chunk"
            else lineage.table_fact_index_version_id
        )
        if not any(
            source.document_id == lineage.document_id
            and source.index_version == expected_index_version
            for source in provenance
        ):
            raise ValueError("server Citation lineage provenance binding mismatch")
    fields = {
        "file_id": content.file_id,
        "file_name": content.file_name,
        "page": content.page,
        "table_id": content.table_id,
        "source_span": content.source_span,
        "preview_text": content.text[:1_000],
        "score": content.retrieval_score,
    }
    return CitationCatalogItemV1(
        evidence_id=evidence_id,
        citation_id="citation-"
        + canonical_sha256(
            {
                "evidence_id": evidence_id,
                "evidence_hash": evidence_hash,
                "source_type": content.source_type,
                "locator": fields,
            }
        )[:24],
        source_type=content.source_type,
        **fields,
    )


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
    shipment_number: str | None = None

    @model_serializer(mode="wrap")
    def _compatible_dump(self, handler):
        data = handler(self)
        if self.shipment_number is None:
            data.pop("shipment_number", None)
        return data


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
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1,
    *,
    citation_namespace: str,
) -> list[CitationProjection]:
    """Project governed DB rows without consulting a database or raw query metadata."""

    namespace = citation_namespace.strip() or "db_result"
    tables = (
        (payload.headers, payload.items)
        if isinstance(payload, OrderRangeRecordsPayloadV1)
        else (payload,)
    )
    rows = ((table.columns, row) for table in tables for row in table.records)
    return [
        CitationProjection(
            citation_id=f"db:{namespace}:{index}",
            source_type="db_row",
            source_span=f"row:{index}",
            preview_text=_db_preview(columns, item.values),
            shipment_number=(
                str(item.values["express_num"])
                if tuple(columns) == ("express_num", "order_num", "state_name")
                else None
            ),
        )
        for index, (columns, item) in enumerate(rows, start=1)
    ]


def canonical_citations_from_aggregate_metrics(
    payload: AggregateMetricsPayload,
    *,
    citation_namespace: str,
) -> list[CitationProjection]:
    """Project governed aggregate metrics into canonical db_row citations."""

    namespace = citation_namespace.strip() or "analytics_result"
    return [
        CitationProjection(
            citation_id=f"db:{namespace}:metric:{index}",
            source_type="db_row",
            source_span=f"metric:{item.metric_id}",
            preview_text=(
                f"{item.metric_id}={item.value}"
                + (f" {item.unit}" if item.unit else "")
                + (f", previous={item.previous_value}" if item.previous_value is not None else "")
            )[:_DB_PREVIEW_LIMIT],
        )
        for index, item in enumerate(payload.metrics, start=1)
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
            score=(round(score, 4) if (score := _document_score(item)) is not None else None),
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
