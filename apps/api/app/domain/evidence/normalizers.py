"""Pure typed-payload normalizers selected only by payload family/version."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import partial
from types import MappingProxyType
from typing import Protocol

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    AttachmentChunkFactsPayloadV1,
    AttachmentTargetedRetrievalPayloadV1,
    BusinessRecordsPayload,
    ConversationContextPayload,
    DocumentExcerptsPayload,
    ExecutionResultBatch,
    PublicWebResultsPayloadV1,
    RequirementBinding,
    ToolResultEnvelope,
)
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    AttachmentRetrievedChunkSupportContentV1,
    BusinessRecordContent,
    CandidateContent,
    ContextReferenceContent,
    DocumentSupportContent,
    EvidenceCandidate,
    MetricObservationContent,
    PublicWebSupportContentV1,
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
        candidate = _candidate_factory(envelope, batch)
        return tuple(
            candidate(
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
        candidate = _candidate_factory(envelope, batch)
        return tuple(
            candidate(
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
        candidate = _candidate_factory(envelope, batch)
        return tuple(
            candidate(
                binding,
                content=content,
                item_identity=content.excerpt_id,
                normalizer_key=self.key,
            )
            for binding in envelope.requirement_bindings
            for content in document_support_contents(payload)
        )


def document_support_contents(
    payload: DocumentExcerptsPayload,
) -> tuple[DocumentSupportContent, ...]:
    """Shared content mapping only; never grants scope or admits Evidence."""
    return tuple(
        DocumentSupportContent(
            **excerpt.model_dump(),
            embedding_fingerprint=payload.embedding_fingerprint,
        )
        for excerpt in payload.excerpts
    )


class PublicWebResultsNormalizer:
    key: NormalizerKey = ("public_web_results", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, PublicWebResultsPayloadV1):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        candidate = _candidate_factory(envelope, batch)
        candidates: list[EvidenceCandidate] = []
        for binding in envelope.requirement_bindings:
            for result in payload.results:
                limitations: list[str] = []
                if payload.status != "complete":
                    limitations.append("PUBLIC_WEB_SEARCH_PARTIAL")
                if result.fetch_status == "snippet_only":
                    limitations.append("PUBLIC_WEB_SNIPPET_ONLY")
                elif result.fetch_status == "failed":
                    limitations.extend(("PUBLIC_WEB_FETCH_FAILED", "PUBLIC_WEB_SNIPPET_ONLY"))
                candidates.append(
                    candidate(
                        binding,
                        content=PublicWebSupportContentV1(
                            rank=result.rank,
                            source_id=result.source_id,
                            url=result.url,
                            title=result.title,
                            snippet=result.snippet,
                            fetched_text=result.fetched_text,
                            fetched_at=result.fetched_at,
                            fetch_status=result.fetch_status,
                            content_hash=result.content_hash,
                        ),
                        item_identity=result.source_id,
                        normalizer_key=self.key,
                        limitation_codes=tuple(limitations),
                    )
                )
        return tuple(candidates)


class AttachmentChunkFactsNormalizer:
    key: NormalizerKey = ("attachment_chunk_facts", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, AttachmentChunkFactsPayloadV1):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        candidate = _candidate_factory(envelope, batch)
        candidates: list[EvidenceCandidate] = []
        for binding in envelope.requirement_bindings:
            subjects = set(binding.subject_refs)
            payload_subjects = {excerpt.attachment_ref for excerpt in payload.excerpts}
            if not payload_subjects <= subjects:
                raise EvidenceNormalizationError("ATTACHMENT_SUBJECT_BINDING_MISMATCH")
            if payload_subjects != subjects:
                raise EvidenceNormalizationError("ATTACHMENT_SUBJECT_COVERAGE_MISMATCH")
            coverage_complete = (
                payload.processed_chunks == payload.total_chunks
                and payload.failed_chunks == 0
                and payload.timed_out_chunks == 0
                and payload.unprocessed_chunks == 0
                and not payload.source_truncated
            )
            coverage_limitations = tuple(
                code
                for applies, code in (
                    (payload.failed_chunks > 0, "ATTACHMENT_CHUNKS_FAILED"),
                    (payload.timed_out_chunks > 0, "ATTACHMENT_CHUNKS_TIMED_OUT"),
                    (payload.unprocessed_chunks > 0, "ATTACHMENT_CHUNKS_UNPROCESSED"),
                    (payload.source_truncated, "ATTACHMENT_SOURCE_TRUNCATED"),
                )
                if applies
            )
            for excerpt in payload.excerpts:
                if excerpt.attachment_ref not in subjects:
                    raise EvidenceNormalizationError("ATTACHMENT_SUBJECT_BINDING_MISMATCH")
                if excerpt.chunk_manifest_hash not in payload.chunk_manifest_hashes:
                    raise EvidenceNormalizationError("ATTACHMENT_CHUNK_MANIFEST_MISMATCH")
                candidates.append(
                    candidate(
                        binding,
                        content=AttachmentChunkSupportContentV1(
                            chunk_id=excerpt.chunk_id,
                            segment_id=excerpt.segment_id,
                            attachment_ref=excerpt.attachment_ref,
                            file_name=excerpt.file_name,
                            text=excerpt.text,
                            content_hash=excerpt.content_hash,
                            source_content_hash=excerpt.source_content_hash,
                            manifest_set_hash=payload.manifest_set_hash,
                            manifest_hash=excerpt.manifest_hash,
                            manifest_schema_version=excerpt.manifest_schema_version,
                            chunk_manifest_hash=excerpt.chunk_manifest_hash,
                            parser_name=excerpt.parser_name,
                            parser_version=excerpt.parser_version,
                            chunker_version=excerpt.chunker_version,
                            chunk_target_tokens=excerpt.chunk_target_tokens,
                            processing_status=excerpt.processing_status,
                            token_estimate=excerpt.token_estimate,
                            page=excerpt.page,
                            heading_path=excerpt.heading_path,
                            sheet_name=excerpt.sheet_name,
                            table_id=excerpt.table_id,
                            row_start=excerpt.row_start,
                            row_end=excerpt.row_end,
                            source_span=excerpt.source_span,
                            char_start=excerpt.char_start,
                            char_end=excerpt.char_end,
                            total_chunks=payload.total_chunks,
                            processed_chunks=payload.processed_chunks,
                            failed_chunks=payload.failed_chunks,
                            timed_out_chunks=payload.timed_out_chunks,
                            unprocessed_chunks=payload.unprocessed_chunks,
                            coverage_status=("complete" if coverage_complete else "limited"),
                            source_truncated=payload.source_truncated,
                        ),
                        item_identity=excerpt.chunk_id,
                        normalizer_key=self.key,
                        limitation_codes=coverage_limitations,
                    )
                )
        return tuple(candidates)


class AttachmentTargetedRetrievalNormalizer:
    """Normalize partial, scoped attachment retrieval without full-text semantics."""

    key: NormalizerKey = ("attachment_targeted_retrieval", "v1")

    def normalize(
        self,
        envelope: ToolResultEnvelope,
        batch: ExecutionResultBatch,
    ) -> tuple[EvidenceCandidate, ...]:
        payload = envelope.payload
        if not isinstance(payload, AttachmentTargetedRetrievalPayloadV1):
            raise EvidenceNormalizationError("PAYLOAD_TYPE_MISMATCH")
        candidate = _candidate_factory(envelope, batch)
        candidates: list[EvidenceCandidate] = []
        for binding in envelope.requirement_bindings:
            authorized_refs = tuple(sorted(set(binding.subject_refs)))
            if binding.subject_refs != authorized_refs:
                raise EvidenceNormalizationError(
                    "ATTACHMENT_TARGETED_SUBJECT_BINDING_NOT_CANONICAL"
                )
            if not authorized_refs or payload.attachment_refs != authorized_refs:
                raise EvidenceNormalizationError("ATTACHMENT_TARGETED_SUBJECT_COVERAGE_MISMATCH")
            source_versions = {item.source_version for item in envelope.provenance}
            required_versions = {
                payload.manifest_set_hash,
                payload.retrieval_universe_hash,
                payload.retrieval_policy_version,
            }
            if not required_versions <= source_versions:
                raise EvidenceNormalizationError("ATTACHMENT_TARGETED_RETRIEVAL_LINEAGE_MISMATCH")
            index_versions = {
                item.index_version
                for item in envelope.provenance
                if item.source_kind == "temporary_attachment" and item.index_version is not None
            }
            expected_indexes = {excerpt.index_content_hash for excerpt in payload.excerpts}
            if not expected_indexes <= index_versions:
                raise EvidenceNormalizationError("ATTACHMENT_TARGETED_INDEX_LINEAGE_MISMATCH")
            limitations = (
                ("ATTACHMENT_TARGETED_SOURCE_TRUNCATED",) if payload.source_truncated else ()
            )
            for excerpt in payload.excerpts:
                if excerpt.attachment_ref not in authorized_refs:
                    raise EvidenceNormalizationError("ATTACHMENT_TARGETED_HIT_SCOPE_MISMATCH")
                candidates.append(
                    candidate(
                        binding,
                        content=AttachmentRetrievedChunkSupportContentV1(
                            chunk_id=excerpt.chunk_id,
                            segment_id=excerpt.segment_id,
                            attachment_ref=excerpt.attachment_ref,
                            file_name=excerpt.file_name,
                            text=excerpt.text,
                            content_hash=excerpt.content_hash,
                            source_content_hash=excerpt.source_content_hash,
                            manifest_set_hash=payload.manifest_set_hash,
                            manifest_hash=excerpt.manifest_hash,
                            manifest_schema_version=excerpt.manifest_schema_version,
                            chunk_manifest_hash=excerpt.chunk_manifest_hash,
                            parser_name=excerpt.parser_name,
                            parser_version=excerpt.parser_version,
                            chunker_version=excerpt.chunker_version,
                            chunk_target_tokens=excerpt.chunk_target_tokens,
                            processing_status=excerpt.processing_status,
                            token_estimate=excerpt.token_estimate,
                            page=excerpt.page,
                            heading_path=excerpt.heading_path,
                            sheet_name=excerpt.sheet_name,
                            table_id=excerpt.table_id,
                            row_start=excerpt.row_start,
                            row_end=excerpt.row_end,
                            source_span=excerpt.source_span,
                            char_start=excerpt.char_start,
                            char_end=excerpt.char_end,
                            retrieval_rank=excerpt.retrieval_rank,
                            match_kind=excerpt.match_kind,
                            fused_score=excerpt.fused_score,
                            protected_locator_match=excerpt.protected_locator_match,
                            retrieval_universe_hash=payload.retrieval_universe_hash,
                            retrieval_scope_attachment_refs=payload.attachment_refs,
                            retrieval_policy_version=payload.retrieval_policy_version,
                            index_content_hash=excerpt.index_content_hash,
                            source_truncated=payload.source_truncated,
                        ),
                        item_identity=excerpt.chunk_id,
                        normalizer_key=self.key,
                        limitation_codes=limitations,
                    )
                )
        return tuple(candidates)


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
        candidate = _candidate_factory(envelope, batch)
        content = ContextReferenceContent(
            context_packet_id=payload.context_packet_id,
            context_packet_revision=payload.context_packet_revision,
            selected_turn_refs=payload.selected_turn_refs,
        )
        return tuple(
            candidate(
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
            AttachmentChunkFactsNormalizer(),
            AttachmentTargetedRetrievalNormalizer(),
            DocumentExcerptsNormalizer(),
            PublicWebResultsNormalizer(),
            ConversationContextNormalizer(),
        )
    )


def payload_contract_key(payload_kind: str) -> NormalizerKey:
    match = _PAYLOAD_KIND_RE.fullmatch(payload_kind)
    if match is None:
        raise EvidenceNormalizationError("MALFORMED_PAYLOAD_CONTRACT_KEY")
    return match.group("family"), match.group("version")


def _candidate_factory(envelope: ToolResultEnvelope, batch: ExecutionResultBatch):
    # Reuse hashes only within this invocation; never cache across changed closures.
    return partial(
        _candidate,
        envelope,
        batch,
        batch_hash=batch.batch_hash,
        envelope_hash=envelope.envelope_hash,
    )


def _candidate(
    envelope: ToolResultEnvelope,
    batch: ExecutionResultBatch,
    binding: RequirementBinding,
    *,
    batch_hash: str,
    envelope_hash: str,
    content: CandidateContent,
    item_identity: str,
    normalizer_key: NormalizerKey,
    limitation_codes: tuple[str, ...] = (),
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
        batch_hash=batch_hash,
        tool_call_id=envelope.tool_call_id,
        envelope_hash=envelope_hash,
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
        limitation_codes=tuple(dict.fromkeys((*envelope.limitation_codes, *limitation_codes))),
        content=content,
        canonical_identity=canonical_identity,
    )


def _key_text(key: NormalizerKey) -> str:
    return f"{key[0]}@{key[1]}"
