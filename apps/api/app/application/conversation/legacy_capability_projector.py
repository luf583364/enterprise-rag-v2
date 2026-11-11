"""Pure safe projections over already-governed Legacy capability results."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypeAlias

from app.application.execution.tool_payload_adapters import (
    analytics_result_to_aggregate_metrics,
    db_result_to_business_records,
    evidence_pack_to_document_excerpts,
)
from app.domain.agent_run.execution_result import ToolPayload
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.db.models import DbResultDTO
from app.domain.db.result_status import classify_db_result
from app.domain.evidence.citation_mapper import (
    canonical_citations_from_business_records,
    canonical_citations_from_document_excerpts,
    canonical_citations_from_evidence,
)
from app.application.data_services.capability_projection_types import (
    PipelineResultStatus,
    SafeResultDimensionProjection,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.retrieval.evidence import EvidencePack

CapabilityId = Literal[
    "business_lookup",
    "knowledge_search",
    "descriptive_analytics",
]
LegacyCapabilityResult: TypeAlias = DbResultDTO | EvidencePack | StructuredAnalysisResult


@dataclass(frozen=True)
class LegacyCapabilityProjection:
    capability_id: CapabilityId
    result_status: PipelineResultStatus
    dimensions: tuple[SafeResultDimensionProjection, ...]
    item_count: int
    data_access_count: int


@dataclass(frozen=True)
class CanonicalCapabilityProjection:
    capability_id: CapabilityId
    result_status: PipelineResultStatus
    dimensions: tuple[SafeResultDimensionProjection, ...]
    payload: ToolPayload
    item_count: int
    data_access_count: int
    data_as_of: datetime | None
    index_version: str | None
    warning_codes: tuple[str, ...]
    limitation_codes: tuple[str, ...]


class LegacyCapabilityProjector:
    """Translate Legacy DTOs without source access, recalculation or memory reads."""

    def project_legacy(
        self,
        capability_id: CapabilityId,
        result: LegacyCapabilityResult,
        *,
        expected_knowledge_base_id: str | None = None,
    ) -> LegacyCapabilityProjection:
        canonical = self.project_v1(
            capability_id,
            result,
            expected_knowledge_base_id=expected_knowledge_base_id,
        )
        dimensions = self._legacy_dimensions(
            capability_id,
            result,
            canonical.payload,
        )
        return LegacyCapabilityProjection(
            capability_id=capability_id,
            result_status=canonical.result_status,
            dimensions=dimensions,
            item_count=canonical.item_count,
            data_access_count=canonical.data_access_count,
        )

    def project_v1(
        self,
        capability_id: CapabilityId,
        result: LegacyCapabilityResult,
        *,
        expected_knowledge_base_id: str | None = None,
    ) -> CanonicalCapabilityProjection:
        if capability_id == "business_lookup":
            if not isinstance(result, DbResultDTO):
                raise TypeError("business_lookup requires DbResultDTO")
            payload = db_result_to_business_records(result)
            status, accesses = _db_status(result)
            disposition = classify_db_result(result)
            dimensions = _db_dimensions(payload)
            return CanonicalCapabilityProjection(
                capability_id=capability_id,
                result_status=status,
                dimensions=dimensions,
                payload=payload,
                item_count=len(payload.records),
                data_access_count=accesses,
                data_as_of=None,
                index_version=None,
                warning_codes=((disposition.error_code,) if disposition.error_code else ()),
                limitation_codes=(
                    ("SOURCE_FRESHNESS_NOT_EXPOSED", *disposition.limitation_codes)
                    if status == "completed"
                    else ()
                ),
            )
        if capability_id == "knowledge_search":
            if not isinstance(result, EvidencePack):
                raise TypeError("knowledge_search requires EvidencePack")
            knowledge_base_id = str(expected_knowledge_base_id or "").strip()
            if not knowledge_base_id:
                raise ValueError("knowledge_search requires a governed knowledge base id")
            payload = evidence_pack_to_document_excerpts(
                result,
                expected_knowledge_base_id=knowledge_base_id,
            )
            has_failure = bool(
                result.failed_resource_ids
                or result.partial_result
                or result.unavailable_source_count
            )
            failed_here = knowledge_base_id in result.failed_resource_ids or (
                has_failure and not result.failed_resource_ids
            )
            status = (
                "partial"
                if has_failure and payload.excerpts
                else "failed"
                if failed_here
                else "completed"
            )
            failure_codes = (
                (
                    "KNOWLEDGE_SOURCE_UNAVAILABLE"
                    if status == "failed"
                    else "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE",
                )
                if has_failure
                else ()
            )
            return CanonicalCapabilityProjection(
                capability_id=capability_id,
                result_status=status,
                dimensions=_rag_dimensions_from_excerpts(payload.excerpts),
                payload=payload,
                item_count=len(payload.excerpts),
                data_access_count=1,
                data_as_of=None,
                index_version=result.index_version,
                warning_codes=failure_codes,
                limitation_codes=tuple(
                    code
                    for code in (
                        "SOURCE_FRESHNESS_NOT_EXPOSED",
                        ("INDEX_VERSION_NOT_EXPOSED" if result.index_version is None else None),
                        *failure_codes,
                    )
                    if code is not None
                ),
            )
        if capability_id == "descriptive_analytics":
            if not isinstance(result, StructuredAnalysisResult):
                raise TypeError("descriptive_analytics requires StructuredAnalysisResult")
            payload = analytics_result_to_aggregate_metrics(result)
            return CanonicalCapabilityProjection(
                capability_id=capability_id,
                result_status="completed",
                dimensions=_analytics_dimensions(payload),
                payload=payload,
                item_count=len(payload.metrics),
                data_access_count=1,
                data_as_of=result.data_as_of,
                index_version=None,
                warning_codes=(),
                limitation_codes=(),
            )
        raise ValueError("capability is not approved for EE-13 Shadow")

    @staticmethod
    def _legacy_dimensions(
        capability_id: CapabilityId,
        result: LegacyCapabilityResult,
        payload: ToolPayload,
    ) -> tuple[SafeResultDimensionProjection, ...]:
        if capability_id == "business_lookup":
            # DB citations have already used this canonical mapper since EE-04.
            return _db_dimensions(payload)
        if capability_id == "knowledge_search":
            if not isinstance(result, EvidencePack):
                raise TypeError("knowledge_search requires EvidencePack")
            return _rag_dimensions_from_items(result)
        if capability_id == "descriptive_analytics":
            return _analytics_dimensions(payload)
        raise ValueError("capability is not approved for EE-13 Shadow")


def _db_status(result: DbResultDTO) -> tuple[PipelineResultStatus, int]:
    disposition = classify_db_result(result)
    status = disposition.status if disposition.status in {"denied", "failed"} else "completed"
    return status, disposition.data_access_count


def _db_dimensions(payload: ToolPayload) -> tuple[SafeResultDimensionProjection, ...]:
    if not hasattr(payload, "records") or not hasattr(payload, "columns"):
        raise TypeError("DB projection requires business_records.v1")
    records = tuple(
        {column: record.values.get(column) for column in payload.columns}
        for record in payload.records
    )
    citations = canonical_citations_from_business_records(
        payload,
        citation_namespace="business_lookup",
    )
    return tuple(
        sorted(
            (
                _dimension(
                    "db_projection",
                    {"columns": payload.columns, "records": records},
                    len(records),
                    tuple(f"field:{canonical_sha256(item)[:16]}" for item in payload.columns),
                ),
                _dimension(
                    "citation_order",
                    tuple(item.model_dump(mode="json") for item in citations),
                    len(citations),
                    tuple(item.citation_id for item in citations),
                ),
            ),
            key=lambda item: item.dimension,
        )
    )


def _rag_dimensions_from_items(
    pack: EvidencePack,
) -> tuple[SafeResultDimensionProjection, ...]:
    citations = canonical_citations_from_evidence(pack.items)
    sources = tuple(_rag_source_identity(item) for item in pack.items)
    return _rag_dimensions(sources, citations)


def _rag_dimensions_from_excerpts(excerpts) -> tuple[SafeResultDimensionProjection, ...]:
    citations = canonical_citations_from_document_excerpts(excerpts)
    sources = tuple(_rag_source_identity(item) for item in excerpts)
    return _rag_dimensions(sources, citations)


def _rag_dimensions(sources, citations) -> tuple[SafeResultDimensionProjection, ...]:
    source_ids = tuple(f"source:{canonical_sha256(item)[:16]}" for item in sources)
    return tuple(
        sorted(
            (
                _dimension("rag_source_order", sources, len(sources), source_ids),
                _dimension(
                    "citation_order",
                    tuple(item.model_dump(mode="json") for item in citations),
                    len(citations),
                    tuple(item.citation_id for item in citations),
                ),
            ),
            key=lambda item: item.dimension,
        )
    )


def _rag_source_identity(item) -> dict[str, object]:
    return {
        "source_type": item.source_type,
        "knowledge_base_id": getattr(item, "knowledge_base_id", None)
        or getattr(item, "kb_id", None),
        "file_id": item.file_id,
        "page": item.page,
        "table_id": item.table_id,
        "row_id": getattr(item, "row_id", None),
        "source_span": item.source_span,
    }


def _analytics_dimensions(payload: ToolPayload) -> tuple[SafeResultDimensionProjection, ...]:
    if not hasattr(payload, "metrics"):
        raise TypeError("Analytics projection requires aggregate_metrics.v1")
    semantics = tuple(item.model_dump(mode="json") for item in payload.metrics)
    return (
        _dimension(
            "analytics_projection",
            semantics,
            len(semantics),
            tuple(item.metric_id for item in payload.metrics),
        ),
    )


def _dimension(
    name,
    value,
    item_count: int,
    semantic_ids: tuple[str, ...],
) -> SafeResultDimensionProjection:
    return SafeResultDimensionProjection(
        dimension=name,
        status="observed",
        fingerprint=canonical_sha256(value),
        item_count=item_count,
        semantic_ids=tuple(sorted(set(semantic_ids))),
    )
