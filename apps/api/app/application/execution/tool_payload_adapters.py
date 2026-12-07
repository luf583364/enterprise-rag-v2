"""Pure, single-pass adapters from governed legacy DTOs to v1 typed payloads."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    BusinessRecord,
    BusinessRecordsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    ScalarValue,
)
from app.domain.db.models import DbResultDTO
from app.domain.analytics.metric_registry import metric_by_id
from app.domain.analytics.statistical import StructuredAnalysisResult
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.retrieval.evidence import EvidencePack
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.snapshot_validation import require_pack_matches_snapshot


def db_result_to_business_records(result: DbResultDTO) -> BusinessRecordsPayload:
    """Project already-governed DB rows without querying or inferring new fields."""

    columns = tuple(result.columns)
    records: list[BusinessRecord] = []
    for index, row in enumerate(result.rows, start=1):
        if len(row) != len(columns):
            raise ValueError("DB row width does not match governed columns")
        values = {column: _safe_scalar(value) for column, value in zip(columns, row)}
        row_hash = canonical_sha256(
            {
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in values.items()
            }
        )[:16]
        records.append(
            BusinessRecord(
                record_id=f"db-row-{index}-{row_hash}",
                values=values,
            )
        )
    return BusinessRecordsPayload(
        columns=columns,
        records=tuple(records),
        missing_fields=tuple(result.missing_fields),
    )


def analytics_result_to_aggregate_metrics(
    result: StructuredAnalysisResult,
) -> AggregateMetricsPayload:
    """Copy registered metric outputs; never derive values from tables or narrative."""

    if not isinstance(result, StructuredAnalysisResult):
        raise TypeError("analytics adapter requires StructuredAnalysisResult")
    metrics: list[AggregateMetric] = []
    for item in result.kpis:
        if not isinstance(item, dict) or not str(item.get("metric_id") or "").strip():
            raise ValueError("analytics KPI requires a registered metric_id")
        if "value" not in item:
            raise ValueError("analytics KPI requires an explicit value")
        metric_id = str(item["metric_id"])
        try:
            definition = metric_by_id(metric_id)
        except KeyError as exc:
            raise ValueError("analytics KPI metric_id is not registered") from exc
        explicit_unit = _optional_text(item.get("unit"))
        if (
            definition.unit is not None
            and explicit_unit is not None
            and explicit_unit != definition.unit
        ):
            raise ValueError("analytics KPI unit conflicts with the metric registry")
        metrics.append(
            AggregateMetric(
                metric_id=metric_id,
                value=_safe_scalar(item.get("value")),
                # Unit is registry metadata, not a recalculation. An explicit
                # result unit wins for metrics whose unit is resolved at run time.
                unit=explicit_unit or definition.unit,
                previous_value=_safe_scalar(item.get("previous_value")),
                delta=_safe_scalar(item.get("delta")),
                delta_pct=_safe_scalar(item.get("delta_pct")),
                missing_reason=_optional_text(item.get("missing_reason")),
                previous_missing_reason=_optional_text(item.get("previous_missing_reason")),
            )
        )
    if result.row_count > 0 and not metrics:
        raise ValueError(
            "analytics result has rows but no aggregate metrics for aggregate_metrics.v1"
        )
    if metrics and not result.source_query_ids:
        raise ValueError("analytics metrics require source query references")
    return AggregateMetricsPayload(
        metrics=tuple(metrics),
        source_query_refs=tuple(str(item) for item in result.source_query_ids),
        row_count=result.row_count,
    )


def evidence_pack_to_document_excerpts(
    pack: EvidencePack,
    *,
    expected_knowledge_base_id: str,
) -> DocumentExcerptsPayload:
    """Copy citation-safe retrieval fields without re-retrieval or raw metadata."""

    excerpts: list[DocumentExcerpt] = []
    lineaged_item_count = sum(item.knowledge_base_lineage is not None for item in pack.items)
    if lineaged_item_count not in {0, len(pack.items)}:
        raise ValueError("all retrieval evidence must carry lineage together")
    for index, item in enumerate(pack.items, start=1):
        if item.kb_id != expected_knowledge_base_id:
            raise ValueError("retrieval result exceeds the requested knowledge base scope")
        if not item.text.strip():
            raise ValueError("retrieval result contains an empty document excerpt")
        if item.knowledge_base_lineage is not None and (
            pack.index_version != item.knowledge_base_lineage.document_index_version_id
        ):
            raise ValueError("retrieval lineage does not match the EvidencePack index version")
        identity = canonical_sha256(
            {
                "kb_id": item.kb_id,
                "file_id": item.file_id,
                "page": item.page,
                "source_span": item.source_span,
                "text": item.text,
            }
        )[:16]
        excerpts.append(
            DocumentExcerpt(
                excerpt_id=f"excerpt-{index}-{identity}",
                source_type=item.source_type,
                text=item.text,
                knowledge_base_id=item.kb_id,
                file_id=item.file_id,
                file_name=item.file_name,
                page=item.page,
                sheet_name=item.sheet_name,
                table_id=item.table_id,
                row_id=item.row_id,
                source_span=item.source_span,
                # Legacy CitationItem.score is the final ranked score. Preserve
                # that exact value so dual projections remain comparable.
                retrieval_score=item.score,
                knowledge_base_lineage=item.knowledge_base_lineage,
            )
        )
    return DocumentExcerptsPayload(
        excerpts=tuple(excerpts),
        embedding_fingerprint=pack.embedding_fingerprint or None,
    )


def evidence_pack_to_multi_kb_document_excerpts(
    pack: EvidencePack,
    *,
    snapshot_refs: tuple[KnowledgeBaseSnapshotRef, ...],
) -> DocumentExcerptsPayload:
    """Validate each item's own pinned Release before projecting final-order excerpts."""

    snapshots = {ref.kb_id: ref for ref in snapshot_refs}
    if len(snapshots) != len(snapshot_refs):
        raise ValueError("multi-KB snapshots must have unique knowledge base IDs")
    excerpts: list[DocumentExcerpt] = []
    for ordinal, item in enumerate(pack.items, start=1):
        ref = snapshots.get(item.kb_id)
        if ref is None:
            raise ValueError("retrieval result exceeds selected knowledge base scope")
        local_pack = EvidencePack(
            query=pack.query,
            index_version=ref.document_index_version_id,
            items=[item],
            embedding_fingerprint=pack.embedding_fingerprint,
        )
        require_pack_matches_snapshot(local_pack, ref)
        excerpt = evidence_pack_to_document_excerpts(
            local_pack, expected_knowledge_base_id=ref.kb_id
        ).excerpts[0]
        excerpts.append(
            excerpt.model_copy(
                update={
                    "excerpt_id": excerpt.excerpt_id.replace("excerpt-1-", f"excerpt-{ordinal}-", 1)
                }
            )
        )
    return DocumentExcerptsPayload(
        excerpts=tuple(excerpts),
        embedding_fingerprint=pack.embedding_fingerprint or None,
    )


def _safe_scalar(value: Any) -> ScalarValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        # Decimal crosses the JSON/TypeScript boundary as an exact string.
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"unsupported governed scalar type: {type(value).__name__}")


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def order_range_payload(result, *, query, catalog_hash):
    from app.domain.db.order_range_catalog import RANGE_COLUMNS
    from app.domain.db.order_range_query import CONFIRMED_FIELDS, HEADER_FIELDS, ITEM_FIELDS
    from app.domain.db.order_range_result import validate_order_range_rows
    from app.domain.agent_run.execution_result import (
        BusinessRecord,
        BusinessRecordsPayload,
        OrderRangeRecordsPayloadV1,
    )
    from app.domain.query_routing.hashing import canonical_sha256

    if tuple(result.columns) != RANGE_COLUMNS or result.warnings:
        raise ValueError("ORDER_RANGE_RESULT_POLICY_MISMATCH")
    validate_order_range_rows(result.rows)
    requested = set(query.requested_fields)
    header_columns = tuple(
        key for key in HEADER_FIELDS if key in requested or key in {"order_id", "order_date"}
    )
    item_columns = tuple(
        key
        for key in ITEM_FIELDS
        if key in requested or key in {"item_id", "order_id", "product_name"}
    )
    headers, items = {}, []
    for row in result.rows:
        values = dict(zip(RANGE_COLUMNS, row, strict=True))
        if values["matched_count"] == 0:
            continue
        order_key = _safe_scalar(values["order_id"])
        headers[order_key] = BusinessRecord(
            record_id="order:" + canonical_sha256(order_key)[:32],
            values={key: _safe_scalar(values[key]) for key in header_columns},
        )
        items.append(
            BusinessRecord(
                record_id="item:" + canonical_sha256(_safe_scalar(values["item_id"]))[:32],
                values={key: _safe_scalar(values[key]) for key in item_columns},
            )
        )
    return OrderRangeRecordsPayloadV1(
        query=query,
        catalog_hash=catalog_hash,
        headers=BusinessRecordsPayload(columns=header_columns, records=tuple(headers.values())),
        items=BusinessRecordsPayload(columns=item_columns, records=tuple(items)),
        missing_fields=tuple(key for key in query.requested_fields if key not in CONFIRMED_FIELDS),
    )
