"""ORM row models for the app-state store.

Complex pydantic sub-objects (the mapping candidate, the inference result, the
specification dicts) are stored as JSON columns; the queryable D5 keys
(kb_id / company / product_model) are denormalized into columns so
`query_by_company` stays an exact structured filter, never a JSON scan.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.db import Base


class ApprovedMappingRow(Base):
    __tablename__ = "approved_mappings"

    # one approved mapping per (parser_family, table-shape signature)
    parser_family: Mapped[str] = mapped_column(String(64), primary_key=True)
    signature_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    mapping_id: Mapped[str] = mapped_column(String(64))
    candidate_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    reviewer: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[str] = mapped_column(String(64), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)


class PendingReviewRow(Base):
    __tablename__ = "pending_reviews"

    # a table *type* is queued once (keyed by signature), not once per table
    signature_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    parser_family: Mapped[str] = mapped_column(String(64), default="unknown")
    table_id: Mapped[str] = mapped_column(String(128))
    decision: Mapped[str] = mapped_column(String(32))
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    sample_headers_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    sample_title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    preview_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)


class TableFactRow(Base):
    __tablename__ = "table_facts"

    fact_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    file_id: Mapped[str] = mapped_column(String(64), index=True)
    company: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    product_model: Mapped[str | None] = mapped_column(String(256), nullable=True)
    fact_json: Mapped[dict[str, Any]] = mapped_column(JSON)


# ---------------------------------------------------------------------------
# P0 alignment rows (docs/decisions/p0_p4_alignment_plan.md). Design mirrors
# V1's proven knowledge_registry.db shape: KB / file / task as first-class
# rows, derived data (vectors) rebuildable from raw files (iron law #8).
# ---------------------------------------------------------------------------


class KnowledgeBaseRow(Base):
    __tablename__ = "knowledge_bases"

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    collection_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="active")  # active|deleted
    created_at: Mapped[str] = mapped_column(String(64), default="")


class IngestionJobRow(Base):
    """One row per uploaded file — V2 collapses V1's file+job split: the
    IngestionJob DTO *is* the file record (job_id doubles as the poll key)."""

    __tablename__ = "ingestion_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    file_id: Mapped[str] = mapped_column(String(64), index=True, unique=True)
    file_name: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(128), default="")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)  # IngestionStatus values
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True)  # P1 async progress
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality_stats_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[str] = mapped_column(String(64), default="")


class IngestLogRow(Base):
    __tablename__ = "ingest_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(String(64), index=True)
    ts: Mapped[str] = mapped_column(String(64), default="")
    stage: Mapped[str] = mapped_column(String(32), default="")
    message: Mapped[str] = mapped_column(Text, default="")


class VectorRecordRow(Base):
    """Brute-force persistent vector store row. Embedding stored as JSON
    list[float]; cosine scan happens in Python (fine at MVP scale, the
    VectorStore protocol hides this so a Chroma/Qdrant swap never touches
    callers). `metadata_json` carries file_id/enabled/company for `where`."""

    __tablename__ = "vector_records"

    collection: Mapped[str] = mapped_column(String(128), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    file_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    embedding_json: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)


class BadCaseRow(Base):
    __tablename__ = "bad_cases"

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    query: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(String(128), default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    promoted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SessionRow(Base):
    """P1: server-side sessions. session_type separates 智能对话/智能问答 pools
    (closes docs/migration/frontend_session_type_backend_gap.md)."""

    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_type: Mapped[str] = mapped_column(String(16), index=True)  # dialogue|qa
    workspace_mode: Mapped[str] = mapped_column(
        String(16), default="knowledge", server_default="knowledge"
    )
    title: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[str] = mapped_column(String(64), default="")


class MessageRow(Base):
    __tablename__ = "chat_messages"

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    workspace_mode: Mapped[str] = mapped_column(
        String(16), default="knowledge", server_default="knowledge"
    )
    role: Mapped[str] = mapped_column(String(16))  # user|assistant
    content: Mapped[str] = mapped_column(Text, default="")
    citations_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # → trace lookup
    created_at: Mapped[str] = mapped_column(String(64), default="")


class ReportJobRow(Base):
    """Durable on-demand report job; intentionally separate from ingestion_jobs."""

    __tablename__ = "report_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_request_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), index=True)
    report_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(String(64))


class ReportSnapshotRow(Base):
    """Immutable report content; only is_latest may change after insertion."""

    __tablename__ = "report_snapshots"

    report_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_type: Mapped[str] = mapped_column(String(64), index=True)
    period_type: Mapped[str] = mapped_column(String(16), index=True)
    period_start: Mapped[str] = mapped_column(String(10), index=True)
    period_end: Mapped[str] = mapped_column(String(10), index=True)
    data_as_of: Mapped[str] = mapped_column(String(64))
    template_id: Mapped[str] = mapped_column(String(64))
    template_version: Mapped[str] = mapped_column(String(32))
    metrics_snapshot_json: Mapped[list[Any]] = mapped_column(JSON)
    charts_snapshot_json: Mapped[list[Any]] = mapped_column(JSON)
    tables_snapshot_json: Mapped[list[Any]] = mapped_column(JSON)
    narrative: Mapped[str] = mapped_column(Text)
    source_query_ids_json: Mapped[list[Any]] = mapped_column(JSON)
    release_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workspace_mode: Mapped[str] = mapped_column(String(16), default="business")
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_by_role: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="ready")
    export_artifacts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, index=True)


class ExperimentRunRow(Base):
    """P3-1: one offline run of the frozen dataset against a config. The run
    itself is a pydantic `schemas.console.ExperimentRun` — stored as JSON since
    candidates/failures are nested and this table only needs to be queryable
    by run_id/created_at, not by individual metric (iron law #5: this table is
    written only by the offline experiment path, never by the live chat path)."""

    __tablename__ = "experiment_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)


# ---------------------------------------------------------------------------
# P7–P11 rows (docs/decisions/p7_p11_execution_plan.md). Additive; init_db
# create_all picks them up. Iron law #10: absence of any of these degrades
# gracefully (no outbox → direct sink write, no index version → kb_default).
# ---------------------------------------------------------------------------


class OutboxRow(Base):
    """P7-1: durable queue for the must-not-lose record class ONLY (db audit,
    policy deny, release ops, admin ops, external export — iron law #9).
    Enqueue commits before the response returns; a drain worker delivers to
    the sink and marks the row. Undelivered rows are never pruned."""

    __tablename__ = "observability_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # audit|release_op|trace_export
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    delivered_at: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class EvidenceRow(Base):
    """P7-2: what the model actually saw for one request. One pack per
    request_id; items are CitationItem-shaped (whitelisted preview text, never
    raw paths). content_hash = sha256 over ordered evidence preview texts,
    result_hash = sha256 over the final answer text — the post-hoc "did the
    answer change because evidence changed?" join."""

    __tablename__ = "evidence_packs"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    release_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    kb_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    standalone_query: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(80), default="")
    result_hash: Mapped[str] = mapped_column(String(80), default="")
    items_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String(64), default="", index=True)


class IndexVersionRow(Base):
    """P8: one immutable index build for one KB. Rebuild = new row + new
    collection (kb_{kb_id}_v{n}), never an overwrite; exactly one row per KB
    has status='active'. KBs with no rows resolve to legacy kb_default."""

    __tablename__ = "index_versions"

    index_id: Mapped[str] = mapped_column(String(96), primary_key=True)  # {kb_id}-v{n}
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    collection: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), index=True)  # building|ready|active|retired
    embedding_fingerprint: Mapped[str] = mapped_column(String(80), default="")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    validation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    activated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DatasetVersionRow(Base):
    """P10-1: content-addressed dataset versions. Registering identical bytes
    is idempotent (same sha256 → same version); the frozen behavior set is
    registered as frozen-v2-behavior@v1 at startup."""

    __tablename__ = "dataset_versions"

    version_id: Mapped[str] = mapped_column(String(96), primary_key=True)  # {dataset_id}@v{n}
    dataset_id: Mapped[str] = mapped_column(String(64), index=True)
    content_sha256: Mapped[str] = mapped_column(String(80), index=True)
    path: Mapped[str] = mapped_column(Text, default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    annotated_count: Mapped[int] = mapped_column(Integer, default=0)  # cases with relevant_ids
    created_at: Mapped[str] = mapped_column(String(64), default="")
