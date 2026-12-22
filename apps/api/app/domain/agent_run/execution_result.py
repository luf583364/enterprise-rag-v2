"""Framework-neutral contracts crossing the Execution -> Evidence boundary."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from math import isfinite
from typing import Annotated, Literal, TypeAlias
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_serializer, model_validator
from app.domain.db.order_range_query import OrderRangeQueryV1

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import AuthorizedDocumentIdentityV1
from app.domain.agent_run.knowledge_revision_full_text import KnowledgeRevisionFullTextPayloadV1

TOOL_RESULT_SCHEMA_VERSION = "tool-result.v1"
EXECUTION_RESULT_BATCH_SCHEMA_VERSION = "execution-result-batch.v1"

ToolResultStatus = Literal["ok", "empty", "denied", "failed", "timeout", "cancelled", "skipped"]
BatchStatus = Literal["completed", "partial", "denied", "failed", "cancelled"]
ScopeOutcome = Literal["full", "partial"]
SourceKind = Literal[
    "governed_database",
    "governed_api",
    "knowledge_document",
    "vector_index",
    "analytics_snapshot",
    "context_packet",
    "temporary_attachment",
    "public_web",
]
ScalarValue: TypeAlias = str | int | float | bool | None


class RequestRef(ContractModel):
    request_id: ContractId
    trace_id: ContractId
    agent_run_id: ContractId
    actor_id: ContractId
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_packet_id: ContractId
    context_packet_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def _request_matches_trace(self) -> "RequestRef":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        return self


class PlanRef(ContractModel):
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    execution_plan_id: ContractId
    execution_plan_revision: int = Field(ge=1)
    execution_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ArtifactRef(ContractModel):
    artifact_id: ContractId
    revision: int = Field(ge=1)
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ScopeGrantRef(ContractModel):
    grant_id: ContractId
    grant_version: NonEmptyStr
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_outcome: ScopeOutcome
    issued_at: datetime
    expires_at: datetime
    authorization_revision: int = Field(default=0, ge=0)
    authorization_revalidate_at: datetime | None = None

    @field_validator("issued_at", "expires_at")
    @classmethod
    def _aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("scope grant timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _expiry_is_ordered(self) -> "ScopeGrantRef":
        if self.expires_at <= self.issued_at:
            raise ValueError("scope grant expires_at must be after issued_at")
        return self


class RuntimeRef(ContractModel):
    release_id: NonEmptyStr
    runtime_data_profile_id: NonEmptyStr
    runtime_data_profile_version: NonEmptyStr
    capability_registry_version: NonEmptyStr
    source_binding_version: NonEmptyStr
    policy_snapshot_version: NonEmptyStr
    contract_version: Literal[TOOL_RESULT_SCHEMA_VERSION] = TOOL_RESULT_SCHEMA_VERSION


class CapabilityRef(ContractModel):
    capability_id: NonEmptyStr
    capability_version: NonEmptyStr
    adapter_id: NonEmptyStr
    adapter_version: NonEmptyStr


class NodeRef(ContractModel):
    node_id: ContractId
    attempt: int = Field(ge=1)
    execution_round: int = Field(ge=1)
    superstep: int = Field(ge=0)


class RequirementBinding(ContractModel):
    requirement_id: ContractId
    evidence_kind: NonEmptyStr
    binding_status: Literal["candidate"] = "candidate"
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)


class PolicyProof(ContractModel):
    grant_id: ContractId
    grant_version: NonEmptyStr
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorized_capability_id: ContractId
    authorized_source_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    authorized_entity_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    decision: Literal["allowed", "filtered"]
    row_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    field_policy_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    # Legacy executors do not yet expose these counters. ``None`` means
    # "not measured"; it must never be silently converted to zero.
    redacted_field_count: int | None = Field(default=None, ge=0)
    removed_row_count: int | None = Field(default=None, ge=0)
    output_classification: Literal["internal", "confidential", "restricted"]
    policy_snapshot_version: NonEmptyStr

    @model_validator(mode="after")
    def _sets_are_unique(self) -> "PolicyProof":
        _assert_unique(self.authorized_source_ids, "authorized source ids")
        _assert_unique(self.authorized_entity_refs, "authorized entity refs")
        _assert_unique(self.row_policy_refs, "row policy refs")
        _assert_unique(self.field_policy_refs, "field policy refs")
        return self

    @property
    def proof_hash(self) -> str:
        return canonical_sha256(self)


class SourceProvenance(ContractModel):
    source_kind: SourceKind
    source_id: ContractId
    source_version: NonEmptyStr
    # Application runtime release. KB release identity lives only in the
    # nested KnowledgeBaseEvidenceLineageV1 contract.
    release_id: NonEmptyStr
    snapshot_id: ContractId | None = None
    index_version: NonEmptyStr | None = None
    document_id: ContractId | None = None
    connector_id: ContractId
    connector_version: NonEmptyStr
    data_profile_id: ContractId
    data_profile_version: NonEmptyStr
    retrieved_at: datetime
    provider_receipt_id: ContractId | None = None
    provider_data_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _provider_receipt(self):
        from app.domain.analytics.sales_provider import ADAPTER_ID

        expected = self.connector_id == ADAPTER_ID
        if (self.provider_receipt_id is not None) != expected or (
            self.provider_data_version is not None
        ) != expected:
            raise ValueError("provider provenance requires its receipt and published version")
        return self

    @model_serializer(mode="wrap")
    def _preserve_existing_provenance_hashes(self, handler):
        fields = handler(self)
        if self.provider_receipt_id is None:
            fields.pop("provider_receipt_id", None)
            fields.pop("provider_data_version", None)
        return fields

    @field_validator("retrieved_at")
    @classmethod
    def _retrieved_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retrieved_at must be timezone-aware")
        return value

    @property
    def provenance_hash(self) -> str:
        return canonical_sha256(self)


class TemporalScope(ContractModel):
    period_start: date | None = None
    period_end: date | None = None
    timezone: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _ordered_period(self) -> "TemporalScope":
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("period_end must not be before period_start")
        return self


class Freshness(ContractModel):
    status: Literal["known", "unknown", "not_applicable"]
    data_as_of: datetime | None = None
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _known_requires_timestamp(self) -> "Freshness":
        if self.status == "known" and self.data_as_of is None:
            raise ValueError("known freshness requires data_as_of")
        if self.data_as_of is not None and (
            self.data_as_of.tzinfo is None or self.data_as_of.utcoffset() is None
        ):
            raise ValueError("data_as_of must be timezone-aware")
        if self.status != "known" and self.data_as_of is not None:
            raise ValueError("only known freshness may carry data_as_of")
        return self


class BusinessRecord(ContractModel):
    record_id: ContractId
    values: dict[NonEmptyStr, ScalarValue]


class BusinessRecordsPayload(ContractModel):
    payload_kind: Literal["business_records.v1"] = "business_records.v1"
    columns: tuple[NonEmptyStr, ...]
    records: tuple[BusinessRecord, ...]
    missing_fields: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _records_match_columns(self) -> "BusinessRecordsPayload":
        _assert_unique(self.columns, "business record columns")
        _assert_unique((item.record_id for item in self.records), "business record ids")
        _assert_unique(self.missing_fields, "missing fields")
        columns = set(self.columns)
        if columns & set(self.missing_fields):
            raise ValueError("returned columns cannot also be reported as missing")
        if self.records and not self.columns:
            raise ValueError("business records require at least one governed column")
        for record in self.records:
            value_columns = set(record.values)
            if not value_columns <= columns:
                raise ValueError("business record contains an undeclared column")
            if value_columns != columns:
                raise ValueError("business record is missing a governed column")
            _assert_finite_scalars(record.values.values())
        return self


class OrderRangeRecordsPayloadV1(ContractModel):
    """Two grains with a sealed parameter proof; no repeated order-header totals."""

    payload_kind: Literal["order_range_records.v1"] = "order_range_records.v1"
    query: "OrderRangeQueryV1"
    query_id: Literal["sales_product_order_range_v1"] = "sales_product_order_range_v1"
    catalog_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    headers: BusinessRecordsPayload
    items: BusinessRecordsPayload
    missing_fields: tuple[NonEmptyStr, ...] = ()

    @property
    def records(self):
        return self.headers.records + self.items.records

    @model_validator(mode="after")
    def _grains(self):
        from datetime import date
        from app.domain.db.order_range_query import (
            HEADER_FIELDS,
            ITEM_FIELDS,
            CONFIRMED_FIELDS,
            ORDER_RANGE_ROW_LIMIT,
        )

        requested = set(self.query.requested_fields)
        expected_headers = tuple(
            key for key in HEADER_FIELDS if key in requested or key in {"order_id", "order_date"}
        )
        expected_items = tuple(
            key
            for key in ITEM_FIELDS
            if key in requested or key in {"item_id", "order_id", "product_name"}
        )
        if (
            self.headers.columns != expected_headers
            or self.items.columns != expected_items
            or len(self.items.records) > ORDER_RANGE_ROW_LIMIT
            or self.headers.missing_fields
            or self.items.missing_fields
            or self.missing_fields
            != tuple(key for key in self.query.requested_fields if key not in CONFIRMED_FIELDS)
        ):
            raise ValueError("ORDER_RANGE_FIELD_PROJECTION_MISMATCH")
        orders = [row.values["order_id"] for row in self.headers.records]
        item_ids = [row.values["item_id"] for row in self.items.records]
        if (
            any(value is None or str(value).strip() == "" for value in orders + item_ids)
            or len(set(orders)) != len(orders)
            or len(set(item_ids)) != len(item_ids)
            or set(orders) != {row.values["order_id"] for row in self.items.records}
            or len({row.record_id for row in self.records}) != len(self.records)
        ):
            raise ValueError("ORDER_RANGE_GRAIN_KEYS_INVALID")
        for row in self.headers.records:
            value = date.fromisoformat(str(row.values["order_date"]))
            if not self.query.period_start <= value < self.query.period_end_exclusive:
                raise ValueError("ORDER_RANGE_DATE_OUTSIDE_PARAMETERS")
        if any(
            row.values["product_name"] != self.query.selector_value for row in self.items.records
        ):
            raise ValueError("ORDER_RANGE_PRODUCT_OUTSIDE_PARAMETERS")
        return self


class AggregateMetric(ContractModel):
    metric_id: NonEmptyStr
    value: ScalarValue
    unit: NonEmptyStr | None = None
    previous_value: ScalarValue = None
    delta: ScalarValue = None
    delta_pct: ScalarValue = None
    missing_reason: NonEmptyStr | None = None
    previous_missing_reason: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _missing_reasons_match_values(self) -> "AggregateMetric":
        if self.missing_reason is not None and self.value is not None:
            raise ValueError("metric missing_reason requires a null value")
        if self.previous_missing_reason is not None and self.previous_value is not None:
            raise ValueError("previous_missing_reason requires a null previous_value")
        return self


class AggregateMetricsPayload(ContractModel):
    payload_kind: Literal["aggregate_metrics.v1"] = "aggregate_metrics.v1"
    metrics: tuple[AggregateMetric, ...]
    source_query_refs: tuple[ContractId, ...] = ()
    provider_receipt_ids: tuple[ContractId, ...] = Field(default=(), max_length=2)
    row_count: int = Field(ge=0)

    @model_serializer(mode="wrap")
    def _preserve_existing_metric_hashes(self, handler):
        fields = handler(self)
        if not self.provider_receipt_ids:
            fields.pop("provider_receipt_ids", None)
        return fields

    @model_validator(mode="after")
    def _metrics_are_unique_and_finite(self) -> "AggregateMetricsPayload":
        _assert_unique((item.metric_id for item in self.metrics), "metric ids")
        _assert_unique(self.source_query_refs, "source query refs")
        for metric in self.metrics:
            _assert_finite_scalars(
                (metric.value, metric.previous_value, metric.delta, metric.delta_pct)
            )
        return self


class DocumentExcerpt(ContractModel):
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
    knowledge_base_lineage: KnowledgeBaseEvidenceLineageV1 | None = None

    @field_validator("retrieval_score")
    @classmethod
    def _score_is_finite(cls, value: float | None) -> float | None:
        if value is not None and not isfinite(value):
            raise ValueError("retrieval_score must be finite")
        return value

    @model_validator(mode="after")
    def _lineage_matches_excerpt(self) -> "DocumentExcerpt":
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


class DocumentExcerptsPayload(ContractModel):
    payload_kind: Literal["document_excerpts.v1"] = "document_excerpts.v1"
    excerpts: tuple[DocumentExcerpt, ...]
    embedding_fingerprint: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _excerpt_ids_are_unique(self) -> "DocumentExcerptsPayload":
        _assert_unique((item.excerpt_id for item in self.excerpts), "excerpt ids")
        lineaged = sum(item.knowledge_base_lineage is not None for item in self.excerpts)
        if lineaged not in {0, len(self.excerpts)}:
            raise ValueError("all document excerpts must carry lineage together")
        return self


class DocumentCatalogPayloadV1(ContractModel):
    """Complete, authorized active-Release identities for one Goal scope."""

    payload_kind: Literal["document_catalog.v1"] = "document_catalog.v1"
    snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    items: tuple["DocumentCatalogItemV1", ...] = Field(max_length=1_000)
    total_count: int = Field(ge=0, le=1_000)

    @model_validator(mode="after")
    def _complete_and_unique(self) -> "DocumentCatalogPayloadV1":
        pairs = tuple((item.identity.kb_id, item.identity.document_id) for item in self.items)
        if self.total_count != len(self.items) or pairs != tuple(sorted(set(pairs))):
            raise ValueError("catalog must be complete, sorted, and unique")
        return self


class DocumentCatalogItemV1(ContractModel):
    identity: AuthorizedDocumentIdentityV1
    reviewed_topics: tuple[NonEmptyStr, ...] = Field(default=(), max_length=32)
    topic_review_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _review_is_closed(self) -> "DocumentCatalogItemV1":
        if self.reviewed_topics != tuple(sorted(set(self.reviewed_topics))) or bool(
            self.reviewed_topics
        ) != bool(self.topic_review_hash):
            raise ValueError("catalog topic review must be complete")
        return self


class PublicWebResultItemV1(ContractModel):
    rank: int = Field(ge=1, le=10)
    source_id: ContractId
    url: str = Field(min_length=1, max_length=2_048)
    title: NonEmptyStr = Field(max_length=300)
    snippet: NonEmptyStr | None = Field(default=None, max_length=1_000)
    fetched_text: str | None = Field(default=None, min_length=1, max_length=1_048_576)
    fetched_at: datetime | None = None
    fetch_status: Literal["snippet_only", "fetched", "failed"]
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("url")
    @classmethod
    def _credential_free_https_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("public web result URL must be credential-free HTTPS")
        return value

    @field_validator("fetched_at")
    @classmethod
    def _fetched_at_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("public web fetched_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _fetch_fields_match_status(self) -> "PublicWebResultItemV1":
        if self.fetch_status == "fetched":
            if self.fetched_text is None or self.fetched_at is None or self.content_hash is None:
                raise ValueError("fetched public web result requires text, timestamp, and hash")
        elif self.fetched_text is not None or self.content_hash is not None:
            raise ValueError("only fetched public web result may carry fetched text or hash")
        if self.fetch_status in {"snippet_only", "failed"} and self.snippet is None:
            raise ValueError("non-fetched public web result requires a snippet")
        return self


class PublicWebResultsPayloadV1(ContractModel):
    payload_kind: Literal["public_web_results.v1"] = "public_web_results.v1"
    query: str = Field(min_length=1, max_length=512)
    status: Literal["complete", "partial", "failed"]
    results: tuple[PublicWebResultItemV1, ...] = Field(max_length=10)
    reason_codes: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _results_are_unique_and_status_is_explained(self) -> "PublicWebResultsPayloadV1":
        if tuple(item.rank for item in self.results) != tuple(range(1, len(self.results) + 1)):
            raise ValueError("public web results must use contiguous ranks")
        _assert_unique((item.source_id for item in self.results), "public web source ids")
        _assert_unique((item.url for item in self.results), "public web result URLs")
        _assert_unique(self.reason_codes, "public web reason codes")
        if self.status in {"partial", "failed"} and not self.reason_codes:
            raise ValueError("partial or failed public web result requires a reason code")
        return self


class AttachmentChunkFactV1(ContractModel):
    chunk_id: ContractId
    segment_id: ContractId
    attachment_ref: ContractId
    file_name: NonEmptyStr
    text: str = Field(min_length=1, max_length=16_000)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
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

    @model_validator(mode="after")
    def _locator_ranges_are_ordered(self) -> "AttachmentChunkFactV1":
        if (self.row_start is None) != (self.row_end is None):
            raise ValueError("attachment row locator requires both bounds")
        if (
            self.row_start is not None
            and self.row_end is not None
            and self.row_end < self.row_start
        ):
            raise ValueError("attachment row locator is reversed")
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("attachment character locator requires both bounds")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end <= self.char_start
        ):
            raise ValueError("attachment character locator must be non-empty and ordered")
        return self


class AttachmentChunkFactsPayloadV1(ContractModel):
    payload_kind: Literal["attachment_chunk_facts.v1"] = "attachment_chunk_facts.v1"
    excerpts: tuple[AttachmentChunkFactV1, ...] = Field(min_length=1)
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunk_manifest_hashes: tuple[str, ...] = Field(min_length=1)
    total_chunks: int = Field(ge=1)
    processed_chunks: int = Field(ge=1)
    failed_chunks: int = Field(default=0, ge=0)
    timed_out_chunks: int = Field(default=0, ge=0)
    unprocessed_chunks: int = Field(default=0, ge=0)
    source_truncated: bool = False

    @model_validator(mode="after")
    def _coverage_matches_excerpts(self) -> "AttachmentChunkFactsPayloadV1":
        _assert_unique((item.chunk_id for item in self.excerpts), "attachment chunk ids")
        _assert_unique(self.chunk_manifest_hashes, "attachment chunk manifest hashes")
        if self.processed_chunks != len(self.excerpts):
            raise ValueError("processed attachment chunks must match inline excerpts")
        if self.processed_chunks > self.total_chunks:
            raise ValueError("processed attachment chunks cannot exceed total chunks")
        if (
            self.processed_chunks
            + self.failed_chunks
            + self.timed_out_chunks
            + self.unprocessed_chunks
            != self.total_chunks
        ):
            raise ValueError("attachment chunk status counts must cover the manifest")
        return self


class AttachmentRetrievedChunkFactV1(AttachmentChunkFactV1):
    """A selected attachment chunk with bounded, Evidence-safe retrieval lineage."""

    retrieval_rank: int = Field(ge=1, le=8)
    match_kind: Literal["exact_locator", "lexical", "semantic", "neighbor"]
    fused_score: float = Field(ge=0)
    retrieval_universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    index_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    protected_locator_match: bool = False

    @model_validator(mode="after")
    def _exact_match_is_protected(self) -> "AttachmentRetrievedChunkFactV1":
        if self.match_kind == "exact_locator" and not self.protected_locator_match:
            raise ValueError("exact locator retrieval result must be protected")
        if self.match_kind != "exact_locator" and self.protected_locator_match:
            raise ValueError("only exact locator result may be protected")
        return self


class AttachmentTargetedRetrievalPayloadV1(ContractModel):
    """Partial retrieval payload, deliberately distinct from full-text coverage."""

    payload_kind: Literal["attachment_targeted_retrieval.v1"] = "attachment_targeted_retrieval.v1"
    excerpts: tuple[AttachmentRetrievedChunkFactV1, ...] = Field(min_length=1, max_length=8)
    retrieval_universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_set_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    attachment_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    retrieval_policy_version: Literal["attachment-targeted-retrieval-policy.v1"] = (
        "attachment-targeted-retrieval-policy.v1"
    )
    source_truncated: bool = False

    @model_validator(mode="after")
    def _partial_retrieval_is_closed_and_ranked(self) -> "AttachmentTargetedRetrievalPayloadV1":
        _assert_unique((item.chunk_id for item in self.excerpts), "targeted attachment chunk ids")
        _assert_unique((item.retrieval_rank for item in self.excerpts), "targeted retrieval ranks")
        if self.attachment_refs != tuple(sorted(set(self.attachment_refs))):
            raise ValueError("targeted attachment refs must be sorted and unique")
        if any(
            item.retrieval_universe_hash != self.retrieval_universe_hash for item in self.excerpts
        ):
            raise ValueError("targeted retrieval chunk universe mismatch")
        if any(item.attachment_ref not in self.attachment_refs for item in self.excerpts):
            raise ValueError("targeted retrieval chunk is outside attachment scope")
        return self


class ConversationContextPayload(ContractModel):
    payload_kind: Literal["conversation_context.v1"] = "conversation_context.v1"
    context_packet_id: ContractId
    context_packet_revision: int = Field(ge=0)
    selected_turn_refs: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _selected_turn_refs_are_unique(self) -> "ConversationContextPayload":
        _assert_unique(self.selected_turn_refs, "selected turn refs")
        return self


ToolPayload = Annotated[
    BusinessRecordsPayload
    | OrderRangeRecordsPayloadV1
    | AggregateMetricsPayload
    | DocumentExcerptsPayload
    | DocumentCatalogPayloadV1
    | KnowledgeRevisionFullTextPayloadV1
    | PublicWebResultsPayloadV1
    | AttachmentChunkFactsPayloadV1
    | AttachmentTargetedRetrievalPayloadV1
    | ConversationContextPayload,
    Field(discriminator="payload_kind"),
]


class PayloadDescriptor(ContractModel):
    payload_kind: Literal[
        "business_records.v1",
        "order_range_records.v1",
        "aggregate_metrics.v1",
        "document_excerpts.v1",
        "kb_document_full_text.v1",
        "public_web_results.v1",
        "attachment_chunk_facts.v1",
        "attachment_targeted_retrieval.v1",
        "conversation_context.v1",
    ]
    storage_mode: Literal["inline_ephemeral", "restricted_ref", "none"]
    data_classification: Literal["internal", "confidential", "restricted"]
    item_count: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    restricted_payload_ref: ContractId | None = None

    @model_validator(mode="after")
    def _restricted_ref_matches_mode(self) -> "PayloadDescriptor":
        if (self.storage_mode == "restricted_ref") != (self.restricted_payload_ref is not None):
            raise ValueError("restricted_ref storage requires exactly one restricted_payload_ref")
        if self.storage_mode == "none" and self.item_count != 0:
            raise ValueError("none storage cannot report payload items")
        if self.storage_mode == "none" and self.content_hash != canonical_sha256(None):
            raise ValueError("none storage must use the canonical empty payload hash")
        if self.storage_mode == "restricted_ref" and self.item_count == 0:
            raise ValueError("restricted payload ref requires at least one item")
        return self


class SafeToolError(ContractModel):
    code: NonEmptyStr
    message_key: NonEmptyStr
    retryable: bool
    internal_error_ref: ContractId | None = None


class ExecutionMetrics(ContractModel):
    started_at: datetime
    completed_at: datetime
    duration_ms: int = Field(ge=0)
    retry_count: int = Field(default=0, ge=0)
    timed_out: bool = False
    cancellation_observed: bool = False

    @field_validator("started_at", "completed_at")
    @classmethod
    def _aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("execution metric timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _timestamps_are_ordered(self) -> "ExecutionMetrics":
        if self.completed_at < self.started_at:
            raise ValueError("execution completed_at cannot precede started_at")
        return self


class DependencySummary(ContractModel):
    total_nodes: int = Field(ge=0)
    terminal_nodes: int = Field(ge=0)
    dependency_blocked_nodes: int = Field(ge=0)
    max_parallel_nodes: int = Field(ge=1)

    @model_validator(mode="after")
    def _counts_are_bounded(self) -> "DependencySummary":
        if self.terminal_nodes > self.total_nodes:
            raise ValueError("terminal nodes cannot exceed total nodes")
        if self.dependency_blocked_nodes > self.terminal_nodes:
            raise ValueError("dependency blocked nodes cannot exceed terminal nodes")
        return self


class BudgetUsage(ContractModel):
    max_calls: int = Field(ge=0)
    used_calls: int = Field(ge=0)
    max_elapsed_ms: int = Field(ge=1)
    elapsed_ms: int = Field(ge=0)
    exhausted: bool = False
    reason_code: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _usage_is_bounded(self) -> "BudgetUsage":
        if self.used_calls > self.max_calls:
            raise ValueError("used_calls cannot exceed max_calls")
        if self.elapsed_ms > self.max_elapsed_ms:
            raise ValueError("elapsed_ms cannot exceed max_elapsed_ms")
        if self.exhausted != (self.reason_code is not None):
            raise ValueError("exhausted budget requires exactly one reason code")
        return self


class FailureSummary(ContractModel):
    denied: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    timed_out: int = Field(default=0, ge=0)
    cancelled: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    reason_codes: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _reason_codes_are_unique(self) -> "FailureSummary":
        _assert_unique(self.reason_codes, "failure reason codes")
        return self


class ContentSummary(ContractModel):
    payload_result_count: int = Field(ge=0)
    item_count: int = Field(ge=0)
    payload_hashes: tuple[str, ...] = Field(default_factory=tuple)
    source_count: int = Field(ge=0)
    classifications: tuple[Literal["internal", "confidential", "restricted"], ...] = ()

    @field_validator("payload_hashes")
    @classmethod
    def _payload_hashes_are_sha256(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(re.fullmatch(r"[0-9a-f]{64}", item) is None for item in value):
            raise ValueError("payload hashes must be lowercase SHA-256")
        _assert_unique(value, "payload hashes")
        return value


class ToolResultEnvelope(ContractModel):
    schema_version: Literal[TOOL_RESULT_SCHEMA_VERSION] = TOOL_RESULT_SCHEMA_VERSION
    tool_call_id: ContractId
    idempotency_key: NonEmptyStr
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    node_ref: NodeRef
    capability_ref: CapabilityRef
    status: ToolResultStatus
    requirement_bindings: tuple[RequirementBinding, ...] = ()
    policy_proof: PolicyProof
    provenance: tuple[SourceProvenance, ...] = ()
    entity_refs: tuple[ContractId, ...] = ()
    knowledge_base_ids: tuple[ContractId, ...] = ()
    document_ids: tuple[ContractId, ...] = ()
    temporal_scope: TemporalScope = Field(default_factory=TemporalScope)
    freshness: Freshness
    payload_descriptor: PayloadDescriptor
    payload: ToolPayload | None = None
    warning_codes: tuple[NonEmptyStr, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    execution_metrics: ExecutionMetrics
    error: SafeToolError | None = None

    @model_validator(mode="after")
    def _validate_result_shape(self) -> "ToolResultEnvelope":
        _assert_unique(
            (item.requirement_id for item in self.requirement_bindings),
            "requirement binding ids",
        )
        _assert_unique(
            (item.provenance_hash for item in self.provenance),
            "source provenance entries",
        )
        _assert_unique(self.entity_refs, "result entity refs")
        _assert_unique(self.knowledge_base_ids, "result knowledge base ids")
        _assert_unique(self.document_ids, "result document ids")
        if (
            self.policy_proof.grant_id != self.scope_grant_ref.grant_id
            or self.policy_proof.grant_version != self.scope_grant_ref.grant_version
            or self.policy_proof.grant_hash != self.scope_grant_ref.grant_hash
        ):
            raise ValueError("policy proof must bind the same ScopeGrant ref")
        if self.policy_proof.authorized_capability_id != self.capability_ref.capability_id:
            raise ValueError("policy proof must authorize the result capability")
        if self.policy_proof.output_classification != self.payload_descriptor.data_classification:
            raise ValueError("policy proof classification must match payload descriptor")
        if (
            self.policy_proof.decision == "filtered"
            and (
                self.policy_proof.redacted_field_count is None
                or self.policy_proof.removed_row_count is None
            )
            and "POLICY_FILTER_COUNTS_UNAVAILABLE" not in self.limitation_codes
        ):
            raise ValueError("unknown policy filter counts require an explicit limitation")
        if not set(self.entity_refs) <= set(self.policy_proof.authorized_entity_refs):
            raise ValueError("result entity refs exceed policy proof")
        if not {item.source_id for item in self.provenance} <= set(
            self.policy_proof.authorized_source_ids
        ):
            raise ValueError("result provenance exceeds authorized sources")
        if self.status in {"ok", "empty"} and not self.provenance:
            raise ValueError("successful or empty result requires provenance")
        if self.payload is None:
            if self.payload_descriptor.storage_mode == "inline_ephemeral":
                raise ValueError("inline_ephemeral payload must be present")
            if self.status == "ok" and self.payload_descriptor.storage_mode != "restricted_ref":
                raise ValueError("ok result requires inline payload or restricted ref")
        else:
            if self.payload_descriptor.storage_mode != "inline_ephemeral":
                raise ValueError("inline payload requires inline_ephemeral storage")
            if self.payload.payload_kind != self.payload_descriptor.payload_kind:
                raise ValueError("payload descriptor kind must match payload kind")
            if canonical_sha256(self.payload) != self.payload_descriptor.content_hash:
                raise ValueError("payload content hash mismatch")
            if _payload_item_count(self.payload) != self.payload_descriptor.item_count:
                raise ValueError("payload item count mismatch")
            if isinstance(self.payload, DocumentExcerptsPayload):
                self._validate_document_lineage_bindings(self.payload)
        if (
            self.status in {"failed", "timeout", "cancelled", "denied", "skipped"}
            and self.error is None
        ):
            raise ValueError("non-success result requires a safe error")
        if self.status in {"ok", "empty"} and self.error is not None:
            raise ValueError("successful or empty result cannot carry an error")
        if self.status == "empty" and (
            self.payload is not None
            or self.payload_descriptor.storage_mode != "none"
            or self.payload_descriptor.item_count != 0
        ):
            raise ValueError("empty result cannot carry payload content")
        if self.status == "ok" and self.payload_descriptor.item_count == 0:
            raise ValueError("ok result must report at least one payload item")
        if self.status not in {"ok", "empty"} and (
            self.payload is not None or self.payload_descriptor.storage_mode != "none"
        ):
            raise ValueError("non-success result cannot carry payload content")
        if self.status == "timeout" and not self.execution_metrics.timed_out:
            raise ValueError("timeout status requires timed_out metric")
        if self.status == "cancelled" and not self.execution_metrics.cancellation_observed:
            raise ValueError("cancelled status requires cancellation metric")
        _assert_unique(self.warning_codes, "warning codes")
        _assert_unique(self.limitation_codes, "limitation codes")
        return self

    def _validate_document_lineage_bindings(self, payload: DocumentExcerptsPayload) -> None:
        lineages = tuple(
            item.knowledge_base_lineage
            for item in payload.excerpts
            if item.knowledge_base_lineage is not None
        )
        if not lineages:
            return
        if not {item.kb_id for item in lineages} <= set(self.knowledge_base_ids):
            raise ValueError("knowledge base lineage exceeds result knowledge base scope")
        if not {item.document_id for item in lineages} <= set(self.document_ids):
            raise ValueError("knowledge base lineage exceeds result document scope")
        for lineage in lineages:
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

    @property
    def envelope_hash(self) -> str:
        return canonical_sha256(self)

    @property
    def payload_hash(self) -> str:
        return self.payload_descriptor.content_hash

    @property
    def duration_ms(self) -> int:
        """Compatibility projection; authoritative value lives in execution_metrics."""

        return self.execution_metrics.duration_ms


class ExecutionResultBatch(ContractModel):
    schema_version: Literal[EXECUTION_RESULT_BATCH_SCHEMA_VERSION] = (
        EXECUTION_RESULT_BATCH_SCHEMA_VERSION
    )
    batch_id: ContractId
    revision: int = Field(default=1, ge=1)
    parent_batch_ref: ArtifactRef | None = None
    idempotency_key: NonEmptyStr
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    execution_round: int = Field(ge=1)
    execution_mode: Literal["initial", "bounded_delta", "resumed"] = "initial"
    superstep: int = Field(ge=0)
    status: BatchStatus
    results: tuple[ToolResultEnvelope, ...]
    dependency_summary: DependencySummary
    budget_usage: BudgetUsage
    failure_summary: FailureSummary
    content_summary: ContentSummary
    started_at: datetime
    completed_at: datetime

    @field_validator("started_at", "completed_at")
    @classmethod
    def _aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("batch timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _validate_batch_bindings(self) -> "ExecutionResultBatch":
        if self.completed_at < self.started_at:
            raise ValueError("completed_at must not be before started_at")
        if (self.revision == 1) != (self.parent_batch_ref is None):
            raise ValueError("only batch revision 1 may omit parent_batch_ref")
        if self.parent_batch_ref is not None:
            if self.parent_batch_ref.artifact_id != self.batch_id:
                raise ValueError("parent batch must reference the same batch_id")
            if self.parent_batch_ref.revision != self.revision - 1:
                raise ValueError("parent batch revision must be immediately previous")
        if len({result.tool_call_id for result in self.results}) != len(self.results):
            raise ValueError("tool_call_id values must be unique in a batch")
        if len({result.idempotency_key for result in self.results}) != len(self.results):
            raise ValueError("tool idempotency keys must be unique in a batch")
        if len({result.node_ref.node_id for result in self.results}) != len(self.results):
            raise ValueError("node results must be unique in a batch")
        for result in self.results:
            if result.request_ref != self.request_ref:
                raise ValueError("result request_ref must match batch request_ref")
            if result.plan_ref != self.plan_ref:
                raise ValueError("result plan_ref must match batch plan_ref")
            if result.scope_grant_ref != self.scope_grant_ref:
                raise ValueError("result ScopeGrant must match batch ScopeGrant")
            if result.runtime_ref != self.runtime_ref:
                raise ValueError("result runtime_ref must match batch runtime_ref")
            if result.node_ref.execution_round != self.execution_round:
                raise ValueError("result execution round must match batch")
            if result.node_ref.superstep != self.superstep:
                raise ValueError("result superstep must match batch")
        expected_status = derive_batch_status(self.results)
        if self.status != expected_status:
            raise ValueError("batch status does not match result statuses")
        if self.dependency_summary.total_nodes != len(self.results):
            raise ValueError("dependency summary total must match results")
        if self.dependency_summary.terminal_nodes != len(self.results):
            raise ValueError("every sealed batch result must be terminal")
        if self.failure_summary != summarize_failures(self.results):
            raise ValueError("failure summary does not match results")
        if self.content_summary != summarize_content(self.results):
            raise ValueError("content summary does not match results")
        return self

    @property
    def batch_hash(self) -> str:
        return canonical_sha256(self)

    @property
    def partial(self) -> bool:
        """Compatibility projection for EE-05 callers."""

        return self.status == "partial"


def describe_inline_payload(
    payload: ToolPayload,
    *,
    item_count: int,
    data_classification: Literal["internal", "confidential", "restricted"] = "confidential",
) -> PayloadDescriptor:
    """Build the only valid descriptor for an in-request typed payload."""

    return PayloadDescriptor(
        payload_kind=payload.payload_kind,
        storage_mode="inline_ephemeral",
        data_classification=data_classification,
        item_count=item_count,
        content_hash=canonical_sha256(payload),
    )


def derive_batch_status(results: tuple[ToolResultEnvelope, ...]) -> BatchStatus:
    success_count = sum(item.status in {"ok", "empty"} for item in results)
    if success_count == len(results) and results:
        return "completed"
    if success_count:
        return "partial"
    if results and all(item.status == "cancelled" for item in results):
        return "cancelled"
    if results and all(item.status in {"denied", "skipped"} for item in results):
        return "denied"
    return "failed"


def summarize_failures(results: tuple[ToolResultEnvelope, ...]) -> FailureSummary:
    return FailureSummary(
        denied=sum(item.status == "denied" for item in results),
        failed=sum(item.status == "failed" for item in results),
        timed_out=sum(item.status == "timeout" for item in results),
        cancelled=sum(item.status == "cancelled" for item in results),
        skipped=sum(item.status == "skipped" for item in results),
        reason_codes=tuple(sorted({item.error.code for item in results if item.error is not None})),
    )


def summarize_content(results: tuple[ToolResultEnvelope, ...]) -> ContentSummary:
    payload_results = [
        item
        for item in results
        if item.payload is not None or item.payload_descriptor.storage_mode == "restricted_ref"
    ]
    return ContentSummary(
        payload_result_count=len(payload_results),
        item_count=sum(item.payload_descriptor.item_count for item in payload_results),
        payload_hashes=tuple(
            sorted({item.payload_descriptor.content_hash for item in payload_results})
        ),
        source_count=sum(len(item.provenance) for item in results),
        classifications=tuple(
            sorted({item.payload_descriptor.data_classification for item in results})
        ),
    )


def _assert_unique(values: Iterable[str], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _assert_finite_scalars(values: Iterable[ScalarValue]) -> None:
    if any(isinstance(value, float) and not isfinite(value) for value in values):
        raise ValueError("payload scalar floats must be finite")


def _payload_item_count(payload: ToolPayload) -> int:
    if isinstance(payload, KnowledgeRevisionFullTextPayloadV1):
        return sum(len(document.chunks) for document in payload.documents)
    if isinstance(payload, (BusinessRecordsPayload, OrderRangeRecordsPayloadV1)):
        return len(payload.records)
    if isinstance(payload, AggregateMetricsPayload):
        return len(payload.metrics)
    if isinstance(payload, DocumentExcerptsPayload):
        return len(payload.excerpts)
    if isinstance(payload, PublicWebResultsPayloadV1):
        return len(payload.results)
    if isinstance(payload, AttachmentChunkFactsPayloadV1):
        return len(payload.excerpts)
    if isinstance(payload, AttachmentTargetedRetrievalPayloadV1):
        return len(payload.excerpts)
    return len(payload.selected_turn_refs)
