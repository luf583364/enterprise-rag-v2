"""Framework-neutral normalized candidates produced before Evidence admission."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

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
    "context_reference",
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


class ContextReferenceContent(ContractModel):
    content_kind: Literal["context_reference"] = "context_reference"
    context_packet_id: ContractId
    context_packet_revision: int = Field(ge=0)
    selected_turn_refs: tuple[ContractId, ...] = ()


CandidateContent = Annotated[
    BusinessRecordContent
    | MetricObservationContent
    | DocumentSupportContent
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
        return self

    @property
    def candidate_hash(self) -> str:
        return canonical_sha256(self)
