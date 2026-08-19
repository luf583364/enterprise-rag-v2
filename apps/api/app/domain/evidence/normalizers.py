"""Pure typed-payload normalizers selected only by payload family/version."""

from __future__ import annotations

import re
from collections.abc import Iterable
from types import MappingProxyType
from typing import Protocol

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    ConversationContextPayload,
    DocumentExcerptsPayload,
    ExecutionResultBatch,
    RequirementBinding,
    ToolResultEnvelope,
)
from app.domain.evidence.candidates import (
    BusinessRecordContent,
    CandidateContent,
    ContextReferenceContent,
    DocumentSupportContent,
    EvidenceCandidate,
    MetricObservationContent,
)
from app.domain.query_routing.hashing import canonical_sha256

NormalizerKey = tuple[str, str]
_PAYLOAD_KIND_RE = re.compile(r"^(?P<family>[a-z][a-z0-9_]*)\.(?P<version>v[1-9][0-9]*)$")


class EvidenceNormalizationError(ValueError):
    """Safe, stable normalization failure for audit/refusal mapping."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class EvidenceNormalizer(Protocol):
    key: NormalizerKey

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]: ...


class BusinessRecordsNormalizer:
    key: NormalizerKey = ("business_records", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, BusinessRecordsPayload):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        return tuple(
            _candidate(
                envelope,
                batch,
                binding,
                content=BusinessRecordContent(
                    record_id=record.record_id,
                    columns=payload.columns,
                    values=record.values,
                    missing_fields=payload.missing_fields,
                ),
                item_identity=record.record_id,
                normalizer_key=self.key,
            )
            for binding in envelope.requirement_bindings
            for record in payload.records
        )


class AggregateMetricsNormalizer:
    key: NormalizerKey = ("aggregate_metrics", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, AggregateMetricsPayload):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        return tuple(
            _candidate(
                envelope,
                batch,
                binding,
                content=MetricObservationContent(
                    metric_id=metric.metric_id,
                    value=metric.value,
                    unit=metric.unit,
                    previous_value=metric.previous_value,
                    delta=metric.delta,
                    delta_pct=metric.delta_pct,
                    missing_reason=metric.missing_reason,
                    previous_missing_reason=metric.previous_missing_reason,
                    source_query_refs=payload.source_query_refs,
                    source_row_count=payload.row_count,
                ),
                item_identity=metric.metric_id,
                normalizer_key=self.key,
            )
            for binding in envelope.requirement_bindings
            for metric in payload.metrics
        )


class DocumentExcerptsNormalizer:
    key: NormalizerKey = ("document_excerpts", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, DocumentExcerptsPayload):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        return tuple(
            _candidate(
                envelope,
                batch,
                binding,
                content=DocumentSupportContent(
                    excerpt_id=excerpt.excerpt_id,
                    source_type=excerpt.source_type,
                    text=excerpt.text,
                    knowledge_base_id=excerpt.knowledge_base_id,
                    file_id=excerpt.file_id,
                    file_name=excerpt.file_name,
                    page=excerpt.page,
                    sheet_name=excerpt.sheet_name,
                    table_id=excerpt.table_id,
                    row_id=excerpt.row_id,
                    source_span=excerpt.source_span,
                    retrieval_score=excerpt.retrieval_score,
                    embedding_fingerprint=payload.embedding_fingerprint,
                    knowledge_base_lineage=excerpt.knowledge_base_lineage,
                ),
                item_identity=excerpt.excerpt_id,
                normalizer_key=self.key,
            )
            for binding in envelope.requirement_bindings
            for excerpt in payload.excerpts
        )


class ConversationContextNormalizer:
    key: NormalizerKey = ("conversation_context", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, ConversationContextPayload):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        content = ContextReferenceContent(
            context_packet_id=payload.context_packet_id,
            context_packet_revision=payload.context_packet_revision,
            selected_turn_refs=payload.selected_turn_refs,
        )
        return tuple(
            _candidate(
                envelope,
                batch,
                binding,
                content=content,
                item_identity=payload.context_packet_id,
                normalizer_key=self.key,
            )
            for binding in envelope.requirement_bindings
        )


class EvidenceNormalizerRegistry:
    """Immutable registry; dispatch never branches on tool/provider/customer."""

    def __init__(self, normalizers: Iterable[EvidenceNormalizer]) -> None:
        registered: dict[NormalizerKey, EvidenceNormalizer] = {}
        for normalizer in normalizers:
            if normalizer.key in registered:
                raise ValueError("duplicate Evidence normalizer key")
            registered[normalizer.key] = normalizer
        self._normalizers = MappingProxyType(registered)

    @property
    def registered_keys(self) -> tuple[NormalizerKey, ...]:
        return tuple(sorted(self._normalizers))

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        if envelope.status != "ok":
            raise EvidenceNormalizationError("RESULT_STATUS_NOT_NORMALIZABLE")
        if (
            envelope.payload is None
            or envelope.payload_descriptor.storage_mode != "inline_ephemeral"
        ):
            raise EvidenceNormalizationError("INLINE_PAYLOAD_REQUIRED")
        if not envelope.requirement_bindings:
            raise EvidenceNormalizationError("REQUIREMENT_BINDING_REQUIRED")
        key = payload_contract_key(envelope.payload_descriptor.payload_kind)
        normalizer = self._normalizers.get(key)
        if normalizer is None:
            raise EvidenceNormalizationError("UNREGISTERED_PAYLOAD_CONTRACT")
        candidates = normalizer.normalize(envelope, batch)
        if not candidates:
            raise EvidenceNormalizationError("NORMALIZER_PRODUCED_NO_CANDIDATES")
        expected_key = _key_text(key)
        if any(item.normalizer_key != expected_key for item in candidates):
            raise EvidenceNormalizationError("NORMALIZER_KEY_MISMATCH")
        return candidates


def default_normalizer_registry() -> EvidenceNormalizerRegistry:
    return EvidenceNormalizerRegistry(
        (
            BusinessRecordsNormalizer(),
            AggregateMetricsNormalizer(),
            DocumentExcerptsNormalizer(),
            ConversationContextNormalizer(),
        )
    )


def payload_contract_key(payload_kind: str) -> NormalizerKey:
    match = _PAYLOAD_KIND_RE.fullmatch(payload_kind)
    if match is None:
        raise EvidenceNormalizationError("MALFORMED_PAYLOAD_CONTRACT_KEY")
    return match.group("family"), match.group("version")


def _candidate(
    envelope: ToolResultEnvelope,
    batch: ExecutionResultBatch,
    binding: RequirementBinding,
    *,
    content: CandidateContent,
    item_identity: str,
    normalizer_key: NormalizerKey,
) -> EvidenceCandidate:
    canonical_identity = canonical_sha256(
        {
            "candidate_kind": content.content_kind,
            "content": content.model_dump(
                mode="json",
                by_alias=True,
                exclude_none=False,
                round_trip=True,
            ),
            "provenance": tuple(item.provenance_hash for item in envelope.provenance),
            "subject_refs": binding.subject_refs,
            "entity_refs": envelope.entity_refs,
            "temporal_scope": envelope.temporal_scope.model_dump(
                mode="json",
                by_alias=True,
                exclude_none=False,
                round_trip=True,
            ),
            "runtime_data_profile": (
                envelope.runtime_ref.runtime_data_profile_id,
                envelope.runtime_ref.runtime_data_profile_version,
            ),
        }
    )
    candidate_key = canonical_sha256(
        {
            "tool_call_id": envelope.tool_call_id,
            "requirement_id": binding.requirement_id,
            "item_identity": item_identity,
            "canonical_identity": canonical_identity,
        }
    )
    return EvidenceCandidate(
        candidate_id=f"candidate-{candidate_key[:24]}",
        candidate_kind=content.content_kind,
        normalizer_key=_key_text(normalizer_key),
        batch_id=batch.batch_id,
        batch_revision=batch.revision,
        batch_hash=batch.batch_hash,
        tool_call_id=envelope.tool_call_id,
        envelope_hash=envelope.envelope_hash,
        node_id=envelope.node_ref.node_id,
        request_ref=envelope.request_ref,
        plan_ref=envelope.plan_ref,
        scope_grant_ref=envelope.scope_grant_ref,
        runtime_ref=envelope.runtime_ref,
        requirement_binding=binding,
        subject_refs=binding.subject_refs,
        entity_refs=envelope.entity_refs,
        temporal_scope=envelope.temporal_scope,
        freshness=envelope.freshness,
        provenance=envelope.provenance,
        policy_proof_hash=envelope.policy_proof.proof_hash,
        data_classification=envelope.payload_descriptor.data_classification,
        warning_codes=envelope.warning_codes,
        limitation_codes=envelope.limitation_codes,
        content=content,
        canonical_identity=canonical_identity,
    )


def _key_text(key: NormalizerKey) -> str:
    return f"{key[0]}@{key[1]}"
