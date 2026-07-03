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
    title: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[str] = mapped_column(String(64), default="")


class MessageRow(Base):
    __tablename__ = "chat_messages"

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user|assistant
    content: Mapped[str] = mapped_column(Text, default="")
    citations_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # → trace lookup
    created_at: Mapped[str] = mapped_column(String(64), default="")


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
