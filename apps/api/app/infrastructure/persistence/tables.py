"""ORM row models for the app-state store.

Complex pydantic sub-objects (the mapping candidate, the inference result, the
specification dicts) are stored as JSON columns; the queryable D5 keys
(kb_id / company / product_model) are denormalized into columns so
`query_by_company` stays an exact structured filter, never a JSON scan.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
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
    owner_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    owner_display_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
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
    knowledge_metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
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
    """Conversation session; owned and legacy-unowned namespaces never mix."""

    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_type: Mapped[str] = mapped_column(String(16), index=True)  # dialogue|qa
    workspace_mode: Mapped[str] = mapped_column(
        String(16), default="knowledge", server_default="knowledge"
    )
    # Nullable only for pre-QR-02 legacy rows. Owned-mode creation always sets
    # this server-derived actor ID; it intentionally has no users FK because
    # the auditable legacy API-key principal is not a persisted user.
    owner_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    message_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active_correlation_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    active_started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[str] = mapped_column(String(64), default="")


class MessageRow(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "ordinal",
            name="uq_chat_messages_session_ordinal",
        ),
        UniqueConstraint(
            "session_id",
            "idempotency_key",
            name="uq_chat_messages_session_idempotency",
        ),
    )

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    workspace_mode: Mapped[str] = mapped_column(
        String(16), default="knowledge", server_default="knowledge"
    )
    role: Mapped[str] = mapped_column(String(16))  # user|assistant
    content: Mapped[str] = mapped_column(Text, default="")
    citations_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    structured_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # → trace lookup
    ordinal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivery_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), default="")


class UserRow(Base):
    """Human identity persisted independently of the selected business data source."""

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    position: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    language: Mapped[str] = mapped_column(String(16), default="zh-CN")
    role: Mapped[str] = mapped_column(String(32), index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class UserActivityRow(Base):
    """Account-level action trail (sign-in, password, profile, admin user CRUD).

    Deliberately separate from `AuditRecord`, which audits governed database
    queries: the two have different subjects (a user vs a query), different
    retention needs and different readers. `detail` is a short human label —
    credentials and payloads must never be written here."""

    __tablename__ = "user_activity_log"

    activity_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(48), index=True)
    module: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(16), index=True)
    detail: Mapped[str] = mapped_column(String(256), default="")
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), index=True)


class UserPreferenceRow(Base):
    """Account-level UI preferences; one row per user, written on first save.

    Only preferences that map to real behaviour live here — a toggle without a
    consumer would be a decorative lie."""

    __tablename__ = "user_preferences"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True
    )
    default_kb_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_size: Mapped[int] = mapped_column(Integer, default=20)
    streaming_output: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))


class AuthSessionRow(Base):
    """Server-side browser session; only the SHA-256 token digest is stored."""

    __tablename__ = "auth_sessions"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),)

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.user_id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[Any] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Any | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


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
    plans_snapshot_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    detail_projection_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    source_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metric_versions_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    release_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workspace_mode: Mapped[str] = mapped_column(String(16), default="business")
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_by_role: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="ready")
    export_artifacts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, index=True)


class ExportArtifactRow(Base):
    """One durable record per business report export attempt."""

    __tablename__ = "report_export_artifacts"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_report_export_artifact_idempotency"),
    )

    artifact_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(64), index=True)
    format: Mapped[str] = mapped_column(String(16), index=True)
    file_path: Mapped[str] = mapped_column(Text, default="")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    created_by: Mapped[str] = mapped_column(String(128))
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    snapshot_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    render_input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    template_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    template_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    renderer_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artifact_rendered_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    artifact_requested_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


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


class RestrictedReplaySnapshotRow(Base):
    """QR-05 encrypted replay payload plus non-sensitive lookup metadata.

    Plaintext query/history is deliberately absent from this schema. AES-GCM
    ciphertext and nonce are BLOBs; metadata is bound as authenticated AAD.
    """

    __tablename__ = "restricted_replay_snapshots"

    snapshot_ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    schema_version: Mapped[int] = mapped_column(Integer)
    classification: Mapped[str] = mapped_column(String(24))
    key_version: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(80))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    release_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class RestrictedReplayAccessAuditRow(Base):
    """Payload-free audit source of truth for restricted replay reads."""

    __tablename__ = "restricted_replay_access_audit"

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    snapshot_ref: Mapped[str] = mapped_column(String(80), index=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    purpose: Mapped[str] = mapped_column(String(40), index=True)
    outcome: Mapped[str] = mapped_column(String(16), index=True)
    reason_code: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64), index=True)


class ExecutionEvidenceComparisonRow(Base):
    """EE-11 payload-free Legacy/V1 comparison and optional safe graph."""

    __tablename__ = "execution_evidence_comparisons"

    comparison_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_run_id: Mapped[str] = mapped_column(String(80), index=True)
    verdict: Mapped[str] = mapped_column(String(40), index=True)
    comparability: Mapped[str] = mapped_column(String(24), index=True)
    release_id: Mapped[str] = mapped_column(String(80), index=True)
    runtime_data_profile_id: Mapped[str] = mapped_column(String(80), index=True)
    capability_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    data_control_block_count: Mapped[int] = mapped_column(Integer, default=0)
    latency_delta_ms: Mapped[int] = mapped_column(Integer, default=0)
    record_hash: Mapped[str] = mapped_column(String(80))
    record_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    graph_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class AnalysisShadowComparisonRow(Base):
    """Admin-only Evidence -> Analysis Shadow comparison."""

    __tablename__ = "analysis_shadow_comparisons"

    comparison_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_run_id: Mapped[str] = mapped_column(String(80), index=True)
    analysis_kind: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    capability_id: Mapped[str] = mapped_column(String(80), index=True)
    verdict: Mapped[str] = mapped_column(String(48), index=True)
    record_hash: Mapped[str] = mapped_column(String(80))
    record_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class AnalysisShadowReviewRow(Base):
    """AN-06 human review kept separate from immutable Shadow output."""

    __tablename__ = "analysis_shadow_reviews"
    __table_args__ = (
        UniqueConstraint(
            "comparison_id",
            name="uq_analysis_shadow_reviews_comparison_id",
        ),
    )

    review_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    comparison_id: Mapped[str] = mapped_column(
        String(80),
        ForeignKey("analysis_shadow_comparisons.comparison_id", ondelete="CASCADE"),
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer)
    judgement: Mapped[str] = mapped_column(String(24), index=True)
    reviewer_actor_id: Mapped[str] = mapped_column(String(64), index=True)
    fault_layers_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    record_hash: Mapped[str] = mapped_column(String(80))
    record_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    updated_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class PendingRouteStateRow(Base):
    """Safe QR-09 clarification state; raw query/history never enter this row."""

    __tablename__ = "pending_route_states"

    pending_state_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    conversation_session_id: Mapped[str] = mapped_column(String(64), index=True)
    route_plan_id: Mapped[str] = mapped_column(String(80), index=True)
    route_plan_revision: Mapped[int] = mapped_column(Integer)
    attempt: Mapped[int] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), index=True)
    state_hash: Mapped[str] = mapped_column(String(64))
    resume_token_hash: Mapped[str] = mapped_column(String(64))
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)
    closed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class IndexVersionRow(Base):
    """P8: one immutable index build for one KB. Rebuild = new row + new
    collection (kb_{kb_id}_v{n}), never an overwrite; exactly one row per KB
    has status='active'. KBs with no rows resolve to legacy kb_default."""

    __tablename__ = "index_versions"

    index_id: Mapped[str] = mapped_column(String(96), primary_key=True)  # {kb_id}-v{n}
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    collection: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(
        String(16), index=True
    )  # building|ready|active|retired|failed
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
