"""Framework-neutral normalized candidates produced before Evidence admission."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from math import isfinite
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import (
    Freshness,
    PlanRef,
    RequestRef,
    RequirementBinding,
    RuntimeRef,
    ScalarValue,
    ScopeGrantRef,
    SourceProvenance,
    TemporalScope,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1

EVIDENCE_CANDIDATE_SCHEMA_VERSION = "evidence-candidate.v1"

EvidenceCandidateKind = Literal[
    "business_record",
    "metric_observation",
    "document_support",
    "public_web_support",
    "context_reference",
    "attachment_chunk_support",
    "attachment_retrieved_chunk_support",
]


class BusinessRecordContent(ContractModel):
    content_kind: Literal["business_record"] = "business_record"
    record_id: ContractId
    columns: tuple[NonEmptyStr, ...]
    values: dict[NonEmptyStr, ScalarValue]
    missing_fields: tuple[NonEmptyStr, ...] = ()


class MetricObservationContent(ContractModel):
    content_kind: Literal["metric_observation"] = "metric_observation"
    metric_id: NonEmptyStr
    value: ScalarValue
    unit: NonEmptyStr | None = None
    previous_value: ScalarValue = None
    delta: ScalarValue = None
    delta_pct: ScalarValue = None
    missing_reason: NonEmptyStr | None = None
    previous_missing_reason: NonEmptyStr | None = None
    source_query_refs: tuple[ContractId, ...] = ()
    source_row_count: int = Field(ge=0)


class DocumentSupportContent(ContractModel):
    content_kind: Literal["document_support"] = "document_support"
    excerpt_id: ContractId
    source_type: Literal["table_fact", "chunk"]
    text: str = Field(min_length=1, max_length=16_000)
    knowledge_base_id: ContractId
    file_id: ContractId
    file_name: NonEmptyStr | None = None
    page: int | None = Field(default=None, ge=1)
    sheet_name: NonEmptyStr | None = None
    table_id: ContractId | None = None
    row_id: ContractId | None = None
    source_span: NonEmptyStr | None = None
    retrieval_score: float | None = None
    embedding_fingerprint: NonEmptyStr | None = None
    knowledge_base_lineage: KnowledgeBaseEvidenceLineageV1 | None = None

    @model_validator(mode="after")
    def _lineage_matches_document_support(self) -> "DocumentSupportContent":
        lineage = self.knowledge_base_lineage
        if lineage is None:
            return self
        if lineage.kb_id != self.knowledge_base_id:
            raise ValueError("knowledge base lineage KB mismatch")
        if lineage.document_id != self.file_id:
            raise ValueError("knowledge base lineage document mismatch")
        if lineage.source_kind != self.source_type:
            raise ValueError("knowledge base lineage source kind mismatch")
        return self


def document_reading_key(content: Mapping[str, Any], *, char_start: int | None = None) -> tuple:
    """Rank admitted passages for reading without request-local IDs or admission hashes."""
    lineage = content.get("knowledge_base_lineage") or content.get("source_revision") or {}
    score = content.get("retrieval_score")
    ranked = score is not None and isfinite(score)
    return (
        not ranked,
        -score if ranked else 0,
        content.get("knowledge_base_id") or lineage.get("kb_id") or "",
        content.get("file_id") or "",
        lineage.get("document_revision_id") or "",
        char_start if char_start is not None else -1,
        content.get("page") or 0,
        content.get("source_span") or "",
        content.get("sheet_name") or "",
        content.get("table_id") or "",
        content.get("row_id") or "",
        lineage.get("chunk_id") or lineage.get("table_fact_id") or "",
        content.get("text") or "",
    )


class PublicWebSupportContentV1(ContractModel):
    content_kind: Literal["public_web_support"] = "public_web_support"
    rank: int = Field(ge=1, le=10)
    source_id: ContractId
    url: str = Field(min_length=1, max_length=2_048)
    title: NonEmptyStr = Field(max_length=300)
    snippet: NonEmptyStr | None = Field(default=None, max_length=1_000)
    fetched_text: str | None = Field(default=None, min_length=1, max_length=1_048_576)
    fetched_at: datetime | None = None
    fetch_status: Literal["snippet_only", "fetched", "failed"]
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("fetched_at")
    @classmethod
    def _fetched_at_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("public web Evidence fetched_at must be timezone-aware")
        return value


class AttachmentChunkSupportContentV1(ContractModel):
    content_kind: Literal["attachment_chunk_support"] = "attachment_chunk_support"
    chunk_id: ContractId
    segment_id: ContractId
    attachment_ref: ContractId
    file_name: NonEmptyStr
    text: str = Field(min_length=1, max_length=16_000)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_schema_version: NonEmptyStr
    chunk_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_name: NonEmptyStr
    parser_version: NonEmptyStr
    chunker_version: NonEmptyStr
    chunk_target_tokens: int = Field(ge=128, le=4_000)
    processing_status: Literal["processed"] = "processed"
    token_estimate: int = Field(ge=1)
    page: int | None = Field(default=None, ge=1)
    heading_path: tuple[NonEmptyStr, ...] = ()
    sheet_name: NonEmptyStr | None = None
    table_id: ContractId | None = None
    row_start: int | None = Field(default=None, ge=1)
    row_end: int | None = Field(default=None, ge=1)
    source_span: NonEmptyStr | None = None
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    total_chunks: int = Field(ge=1)
    processed_chunks: int = Field(ge=1)
    failed_chunks: int = Field(default=0, ge=0)
    timed_out_chunks: int = Field(default=0, ge=0)
    unprocessed_chunks: int = Field(default=0, ge=0)
    coverage_status: Literal["complete", "limited"]
    source_truncated: bool = False

    @model_validator(mode="after")
    def _coverage_and_locators_are_closed(self) -> "AttachmentChunkSupportContentV1":
        if (
            self.processed_chunks
            + self.failed_chunks
            + self.timed_out_chunks
            + self.unprocessed_chunks
            != self.total_chunks
        ):
            raise ValueError("attachment Evidence counts must cover the manifest")
        complete = (
            self.processed_chunks == self.total_chunks
            and self.failed_chunks == 0
            and self.timed_out_chunks == 0
            and self.unprocessed_chunks == 0
            and not self.source_truncated
        )
        if (self.coverage_status == "complete") != complete:
            raise ValueError("attachment Evidence coverage status mismatch")
        if (self.row_start is None) != (self.row_end is None):
            raise ValueError("attachment Evidence row locator requires both bounds")
        if (
            self.row_start is not None
            and self.row_end is not None
            and self.row_end < self.row_start
        ):
            raise ValueError("attachment Evidence row locator is reversed")
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("attachment Evidence character locator requires both bounds")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end <= self.char_start
        ):
            raise ValueError("attachment Evidence character locator must be ordered")
        return self


class AttachmentRetrievedChunkSupportContentV1(ContractModel):
    """Evidence-safe support from a bounded attachment retrieval result.

    This deliberately does *not* carry full-text chunk accounting.  The
    retrieval universe closes the authorized request range, while this one
    item records only an actual hit inside that range.  Treating a hit as a
    complete-document observation would make a precise question appear to
    have received a whole-document review.
    """

    content_kind: Literal["attachment_retrieved_chunk_support"] = (
        "attachment_retrieved_chunk_support"
    )
    chunk_id: ContractId
    segment_id: ContractId
    attachment_ref: ContractId
    file_name: NonEmptyStr
    text: str = Field(min_length=1, max_length=16_000)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_schema_version: NonEmptyStr
    chunk_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_name: NonEmptyStr
    parser_version: NonEmptyStr
    chunker_version: NonEmptyStr
    chunk_target_tokens: int = Field(ge=128, le=4_000)
    processing_status: Literal["processed"] = "processed"
    token_estimate: int = Field(ge=1)
    page: int | None = Field(default=None, ge=1)
    heading_path: tuple[NonEmptyStr, ...] = ()
    sheet_name: NonEmptyStr | None = None
    table_id: ContractId | None = None
    row_start: int | None = Field(default=None, ge=1)
    row_end: int | None = Field(default=None, ge=1)
    source_span: NonEmptyStr | None = None
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    retrieval_rank: int = Field(ge=1, le=8)
    match_kind: Literal["exact_locator", "lexical", "semantic", "neighbor"]
    fused_score: float = Field(ge=0)
    protected_locator_match: bool = False
    retrieval_universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    retrieval_scope_attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    retrieval_policy_version: Literal["attachment-targeted-retrieval-policy.v1"] = (
        "attachment-targeted-retrieval-policy.v1"
    )
    index_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_truncated: bool = False

    @model_validator(mode="after")
    def _retrieval_scope_and_locators_are_closed(
        self,
    ) -> "AttachmentRetrievedChunkSupportContentV1":
        if self.retrieval_scope_attachment_refs != tuple(
            sorted(set(self.retrieval_scope_attachment_refs))
        ):
            raise ValueError("targeted attachment retrieval scope refs must be sorted and unique")
        if self.attachment_ref not in self.retrieval_scope_attachment_refs:
            raise ValueError("targeted attachment hit is outside retrieval scope")
        if self.match_kind == "exact_locator" and not self.protected_locator_match:
            raise ValueError("exact locator Evidence hit must be protected")
        if self.match_kind != "exact_locator" and self.protected_locator_match:
            raise ValueError("only exact locator Evidence hit may be protected")
        if (self.row_start is None) != (self.row_end is None):
            raise ValueError("targeted attachment Evidence row locator requires both bounds")
        if (
            self.row_start is not None
            and self.row_end is not None
            and self.row_end < self.row_start
        ):
            raise ValueError("targeted attachment Evidence row locator is reversed")
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("targeted attachment Evidence character locator requires both bounds")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end <= self.char_start
        ):
            raise ValueError("targeted attachment Evidence character locator must be ordered")
        return self


class ContextReferenceContent(ContractModel):
    content_kind: Literal["context_reference"] = "context_reference"
    context_packet_id: ContractId
    context_packet_revision: int = Field(ge=0)
    selected_turn_refs: tuple[ContractId, ...] = ()


CandidateContent = Annotated[
    BusinessRecordContent
    | MetricObservationContent
    | DocumentSupportContent
    | PublicWebSupportContentV1
    | AttachmentChunkSupportContentV1
    | AttachmentRetrievedChunkSupportContentV1
    | ContextReferenceContent,
    Field(discriminator="content_kind"),
]


class EvidenceCandidate(ContractModel):
    """One normalized, not-yet-admitted Evidence item.

    It contains only contract data. It is not proof that a requirement is
    covered; admission, freshness policy, dedup and coverage belong to EE-07/08.
    """

    schema_version: Literal[EVIDENCE_CANDIDATE_SCHEMA_VERSION] = EVIDENCE_CANDIDATE_SCHEMA_VERSION
    candidate_id: ContractId
    candidate_kind: EvidenceCandidateKind
    normalizer_key: NonEmptyStr
    batch_id: ContractId
    batch_revision: int = Field(ge=1)
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    tool_call_id: ContractId
    envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    node_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    requirement_binding: RequirementBinding
    subject_refs: tuple[ContractId, ...] = ()
    entity_refs: tuple[ContractId, ...] = ()
    temporal_scope: TemporalScope
    freshness: Freshness
    provenance: tuple[SourceProvenance, ...]
    policy_proof_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    data_classification: Literal["internal", "confidential", "restricted"]
    warning_codes: tuple[NonEmptyStr, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    content: CandidateContent
    canonical_identity: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _candidate_is_internally_bound(self) -> "EvidenceCandidate":
        if self.candidate_kind != self.content.content_kind:
            raise ValueError("candidate kind must match normalized content kind")
        if self.subject_refs != self.requirement_binding.subject_refs:
            raise ValueError("candidate subjects must match its requirement binding")
        if len(set(self.warning_codes)) != len(self.warning_codes):
            raise ValueError("candidate warning codes must be unique")
        if len(set(self.limitation_codes)) != len(self.limitation_codes):
            raise ValueError("candidate limitation codes must be unique")
        if not self.provenance:
            raise ValueError("evidence candidate requires source provenance")
        if isinstance(self.content, DocumentSupportContent):
            lineage = self.content.knowledge_base_lineage
            if lineage is not None:
                expected_index_version = (
                    lineage.document_index_version_id
                    if lineage.source_kind == "chunk"
                    else lineage.table_fact_index_version_id
                )
                if not any(
                    source.index_version == expected_index_version
                    and source.document_id == lineage.document_id
                    for source in self.provenance
                ):
                    raise ValueError("knowledge base lineage provenance mismatch")
        if isinstance(self.content, AttachmentRetrievedChunkSupportContentV1):
            if self.subject_refs != self.content.retrieval_scope_attachment_refs:
                raise ValueError("targeted attachment Evidence scope mismatch")
            source_versions = {source.source_version for source in self.provenance}
            if self.content.manifest_set_hash not in source_versions:
                raise ValueError("targeted attachment manifest-set provenance mismatch")
            if self.content.retrieval_universe_hash not in source_versions:
                raise ValueError("targeted attachment retrieval-universe provenance mismatch")
            if self.content.retrieval_policy_version not in source_versions:
                raise ValueError("targeted attachment retrieval-policy provenance mismatch")
            if not any(
                source.source_kind == "temporary_attachment"
                and source.index_version == self.content.index_content_hash
                for source in self.provenance
            ):
                raise ValueError("targeted attachment index provenance mismatch")
        return self

    @property
    def candidate_hash(self) -> str:
        return canonical_sha256(self)
