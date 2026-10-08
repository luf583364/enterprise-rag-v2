"""Conservative comparability and conflict detection for governed Evidence."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import model_validator

from app.domain.agent_run.evidence import EvidenceConflict, GovernedEvidenceItem
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    AttachmentRetrievedChunkSupportContentV1,
    BusinessRecordContent,
    ContextReferenceContent,
    DocumentSupportContent,
    MetricObservationContent,
    PublicWebSupportContentV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

EVIDENCE_CONFLICT_RESULT_SCHEMA_VERSION = "evidence-conflict-result.v1"


class EvidenceConflictResult(ContractModel):
    schema_version: Literal[EVIDENCE_CONFLICT_RESULT_SCHEMA_VERSION] = (
        EVIDENCE_CONFLICT_RESULT_SCHEMA_VERSION
    )
    assessed_item_ids: tuple[str, ...]
    conflicts: tuple[EvidenceConflict, ...]

    @model_validator(mode="after")
    def _conflicts_reference_assessed_items(self) -> "EvidenceConflictResult":
        if len(self.assessed_item_ids) != len(set(self.assessed_item_ids)):
            raise ValueError("conflict assessment Evidence IDs must be unique")
        assessed = set(self.assessed_item_ids)
        if any(not set(conflict.item_ids) <= assessed for conflict in self.conflicts):
            raise ValueError("conflict references an unassessed Evidence item")
        return self


def detect_evidence_conflicts(
    items: tuple[GovernedEvidenceItem, ...],
) -> EvidenceConflictResult:
    """Report disagreement only inside an exact, kind-specific comparison scope."""

    comparable: dict[str, list[tuple[GovernedEvidenceItem, str]]] = {}
    for item in items:
        comparison_key, value_hash = _comparison_projection(item)
        comparable.setdefault(comparison_key, []).append((item, value_hash))

    conflicts: list[EvidenceConflict] = []
    for comparison_key in sorted(comparable):
        observations = comparable[comparison_key]
        value_hashes = {value_hash for _, value_hash in observations}
        if len(observations) < 2 or len(value_hashes) < 2:
            continue
        ordered = sorted((item for item, _ in observations), key=lambda item: item.evidence_id)
        first = ordered[0]
        fingerprint = canonical_sha256(
            {
                "comparison_key": comparison_key,
                "item_ids": tuple(item.evidence_id for item in ordered),
                "value_hashes": tuple(sorted(value_hashes)),
            }
        )
        conflicts.append(
            EvidenceConflict(
                conflict_id=f"conflict-{fingerprint[:24]}",
                requirement_id=first.candidate.requirement_binding.requirement_id,
                comparison_kind=first.candidate.candidate_kind,
                comparison_key=comparison_key,
                item_ids=tuple(item.evidence_id for item in ordered),
                reason_code="COMPARABLE_EVIDENCE_VALUES_DISAGREE",
            )
        )

    return EvidenceConflictResult(
        assessed_item_ids=tuple(sorted(item.evidence_id for item in items)),
        conflicts=tuple(sorted(conflicts, key=lambda item: item.conflict_id)),
    )


def _comparison_projection(item: GovernedEvidenceItem) -> tuple[str, str]:
    candidate = item.candidate
    content = candidate.content
    common: dict[str, Any] = {
        "requirement_id": candidate.requirement_binding.requirement_id,
        "evidence_kind": candidate.requirement_binding.evidence_kind,
        "subject_refs": candidate.subject_refs,
        "entity_refs": candidate.entity_refs,
        "temporal_scope": candidate.temporal_scope.model_dump(mode="json"),
        "runtime_data_profile_id": candidate.runtime_ref.runtime_data_profile_id,
        "runtime_data_profile_version": candidate.runtime_ref.runtime_data_profile_version,
        "source_scope": tuple(
            sorted(
                (
                    {
                        "source_kind": source.source_kind,
                        "source_id": source.source_id,
                        "source_version": source.source_version,
                        "snapshot_id": source.snapshot_id,
                        "index_version": source.index_version,
                        "document_id": source.document_id,
                    }
                    for source in candidate.provenance
                ),
                key=canonical_sha256,
            )
        ),
    }
    if isinstance(content, BusinessRecordContent):
        identity = {
            **common,
            "record_id": content.record_id,
            "columns": content.columns,
            "missing_fields": content.missing_fields,
        }
        value = content.values
    elif isinstance(content, MetricObservationContent):
        identity = {
            **common,
            "metric_id": content.metric_id,
            "unit": content.unit,
            "source_query_refs": content.source_query_refs,
        }
        value = {
            "value": content.value,
            "previous_value": content.previous_value,
            "delta": content.delta,
            "delta_pct": content.delta_pct,
            "missing_reason": content.missing_reason,
            "previous_missing_reason": content.previous_missing_reason,
        }
    elif isinstance(content, DocumentSupportContent):
        identity = {
            **common,
            "excerpt_id": content.excerpt_id,
            "source_type": content.source_type,
            "knowledge_base_id": content.knowledge_base_id,
            "file_id": content.file_id,
            "page": content.page,
            "sheet_name": content.sheet_name,
            "table_id": content.table_id,
            "row_id": content.row_id,
            "source_span": content.source_span,
        }
        value = {"text": content.text}
    elif isinstance(content, PublicWebSupportContentV1):
        identity = {
            **common,
            "source_id": content.source_id,
            "url": content.url,
        }
        value = {
            "title": content.title,
            "snippet": content.snippet,
            "fetched_text": content.fetched_text,
            "fetched_at": (
                content.fetched_at.isoformat() if content.fetched_at is not None else None
            ),
            "fetch_status": content.fetch_status,
            "content_hash": content.content_hash,
        }
    elif isinstance(content, AttachmentChunkSupportContentV1):
        identity = {
            **common,
            "attachment_ref": content.attachment_ref,
            "chunk_id": content.chunk_id,
            "segment_id": content.segment_id,
            "manifest_hash": content.manifest_hash,
            "chunk_manifest_hash": content.chunk_manifest_hash,
            "page": content.page,
            "sheet_name": content.sheet_name,
            "table_id": content.table_id,
            "row_start": content.row_start,
            "row_end": content.row_end,
            "source_span": content.source_span,
            "char_start": content.char_start,
            "char_end": content.char_end,
        }
        value = {
            "text": content.text,
            "content_hash": content.content_hash,
            "source_content_hash": content.source_content_hash,
        }
    elif isinstance(content, AttachmentRetrievedChunkSupportContentV1):
        # A targeted hit is only comparable inside the exact request universe.
        identity = {
            **common,
            "attachment_ref": content.attachment_ref,
            "chunk_id": content.chunk_id,
            "segment_id": content.segment_id,
            "manifest_hash": content.manifest_hash,
            "chunk_manifest_hash": content.chunk_manifest_hash,
            "retrieval_universe_hash": content.retrieval_universe_hash,
            "index_content_hash": content.index_content_hash,
            "page": content.page,
            "sheet_name": content.sheet_name,
            "table_id": content.table_id,
            "row_start": content.row_start,
            "row_end": content.row_end,
            "source_span": content.source_span,
            "char_start": content.char_start,
            "char_end": content.char_end,
        }
        value = {
            "text": content.text,
            "content_hash": content.content_hash,
            "source_content_hash": content.source_content_hash,
        }
    elif isinstance(content, ContextReferenceContent):
        identity = {
            **common,
            "context_packet_id": content.context_packet_id,
            "context_packet_revision": content.context_packet_revision,
        }
        value = {"selected_turn_refs": content.selected_turn_refs}
    else:  # pragma: no cover - the discriminated contract is closed in v1
        raise TypeError("unsupported Evidence candidate content")
    return canonical_sha256(identity), canonical_sha256(value)
