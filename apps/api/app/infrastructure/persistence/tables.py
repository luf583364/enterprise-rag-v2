"""ORM row models for the app-state store.

Complex pydantic sub-objects (the mapping candidate, the inference result, the
specification dicts) are stored as JSON columns; the queryable D5 keys
(kb_id / company / product_model) are denormalized into columns so
`query_by_company` stays an exact structured filter, never a JSON scan.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    DDL,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.db import Base


class PeriodSnapshotRow(Base):
    __tablename__ = "period_data_snapshots"
    scope_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)
    payload: Mapped[dict] = mapped_column(JSON)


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
    __table_args__ = (
        CheckConstraint(
            "(migration_state = 'legacy' AND active_release_id IS NULL) OR "
            "(migration_state = 'release_v1' AND active_release_id IS NOT NULL)",
            name="ck_knowledge_bases_release_pointer_state",
        ),
        CheckConstraint("row_version >= 0", name="ck_knowledge_bases_row_version"),
        CheckConstraint(
            "classification_status IN ('PENDING', 'CONFIRMED', 'SPLIT_REQUIRED', 'EXCLUDED')",
            name="ck_knowledge_bases_classification_status",
        ),
        CheckConstraint(
            "governance_revision >= 0",
            name="ck_knowledge_bases_governance_revision",
        ),
        CheckConstraint(
            "classification_status != 'CONFIRMED' OR owner_department_id IS NOT NULL",
            name="ck_knowledge_bases_confirmed_owner",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    owner_actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    owner_display_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    collection_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(
        String(32), default="active"
    )  # active|archived|purging|deleted
    created_at: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[str] = mapped_column(String(64), default="")
    active_release_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    emergency_disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    migration_state: Mapped[str] = mapped_column(
        String(16), default="legacy", server_default="legacy"
    )
    owner_department_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("departments.department_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    classification_status: Mapped[str] = mapped_column(
        String(24), default="PENDING", server_default="PENDING", index=True
    )
    governance_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class KnowledgeBaseFilePurgeRow(Base):
    """Persist the irreversible file fence across retries and process restarts."""

    __tablename__ = "knowledge_base_file_purges"
    kb_id: Mapped[str] = mapped_column(ForeignKey("knowledge_bases.kb_id"), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_content_version_id: Mapped[str] = mapped_column(String(256))
    actor_id: Mapped[str] = mapped_column(String(256))
    file_stamps: Mapped[list[str]] = mapped_column(JSON)
    started_at: Mapped[str] = mapped_column(String(64))
    completed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class KnowledgeBasePurgeRow(Base):
    """Durable reservation and completion receipt. Never store file contents here."""

    __tablename__ = "knowledge_base_purges"
    kb_id: Mapped[str] = mapped_column(ForeignKey("knowledge_bases.kb_id"), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(256))
    plan_hash: Mapped[str] = mapped_column(String(64))
    profile_ids: Mapped[list[str]] = mapped_column(JSON)
    file_stamps: Mapped[list[str]] = mapped_column(JSON)
    started_at: Mapped[str] = mapped_column(String(64))
    completed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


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
    callers). Knowledge-base ownership is a physical primary-key component;
    `metadata_json` repeats it for provider-neutral filtering and provenance."""

    __tablename__ = "vector_records"
    __table_args__ = (
        Index(
            "ix_vector_records_collection_kb_file",
            "collection",
            "kb_id",
            "file_id",
        ),
    )

    collection: Mapped[str] = mapped_column(String(128), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True, default="", index=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    file_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    embedding_json: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    embedding_fingerprint: Mapped[str | None] = mapped_column(String(256), nullable=True)


class BadCaseRow(Base):
    __tablename__ = "bad_cases"

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    query: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(String(128), default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    promoted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MessageFeedbackRow(Base):
    __tablename__ = "message_feedback"
    __table_args__ = (
        UniqueConstraint("actor_id", "message_id", name="uq_feedback_actor_message"),
        CheckConstraint("revision >= 1", name="ck_feedback_revision"),
        CheckConstraint("value IN ('like', 'dislike', 'withdrawn')", name="ck_feedback_value"),
    )
    feedback_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.user_id", ondelete="CASCADE")
    )
    message_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_messages.message_id", ondelete="CASCADE")
    )
    case_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("bad_cases.case_id", ondelete="SET NULL"), nullable=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    value: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    correction: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    text_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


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


class ChatAttachmentCatalogRow(Base):
    """Private catalog; deliberately survives session/job deletion for cleanup."""

    __tablename__ = "chat_attachment_catalog"
    __table_args__ = (
        CheckConstraint(
            "state IN ('staging','uploaded','ready','unavailable','delete_pending','deleted')",
            name="ck_attachment_catalog_state",
        ),
        CheckConstraint("size_bytes >= 0 AND revision >= 0", name="ck_attachment_catalog_bounds"),
        Index(
            "ix_attachment_catalog_owner_page", "actor_id", "state", "created_at", "attachment_ref"
        ),
        Index(
            "ix_attachment_catalog_session_page",
            "actor_id",
            "source_session_id",
            "created_at",
            "attachment_ref",
        ),
    )
    attachment_ref: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64))
    source_session_id: Mapped[str] = mapped_column(String(64))
    file_name: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(16))
    size_bytes: Mapped[int] = mapped_column(Integer)
    content_truncated: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(String(64))
    content_sha256: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    source_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    delete_requested_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cleanup_after: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cleanup_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_cleanup_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ChatAttachmentJobRow(Base):
    """Durable control state for one actor/session-bound attachment upload."""

    __tablename__ = "chat_attachment_jobs"
    __table_args__ = (
        UniqueConstraint(
            "actor_id",
            "session_id",
            "client_correlation_id",
            name="uq_chat_attachment_jobs_owner_correlation",
        ),
        CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed')",
            name="ck_chat_attachment_jobs_status",
        ),
        CheckConstraint(
            "stage IN ('queued', 'validating', 'parsing', 'persisting', 'ready', 'failed')",
            name="ck_chat_attachment_jobs_stage",
        ),
        CheckConstraint(
            "progress >= 0 AND progress <= 100", name="ck_chat_attachment_jobs_progress"
        ),
        CheckConstraint("size_bytes >= 0", name="ck_chat_attachment_jobs_size"),
        CheckConstraint("length(content_sha256) = 64", name="ck_chat_attachment_jobs_sha256"),
        CheckConstraint("revision >= 0", name="ck_chat_attachment_jobs_revision"),
        CheckConstraint(
            "(status = 'queued' AND stage = 'queued' AND progress = 0 "
            "AND attachment_ref IS NULL AND error_code IS NULL) OR "
            "(status = 'processing' AND ((stage = 'validating' AND progress = 20) OR "
            "(stage = 'parsing' AND progress = 60) OR "
            "(stage = 'persisting' AND progress = 90)) "
            "AND attachment_ref IS NULL AND error_code IS NULL) OR "
            "(status = 'ready' AND stage = 'ready' AND progress = 100 "
            "AND attachment_ref IS NOT NULL AND error_code IS NULL) OR "
            "(status = 'failed' AND stage = 'failed' "
            "AND attachment_ref IS NULL AND error_code IS NOT NULL)",
            name="ck_chat_attachment_jobs_terminal_shape",
        ),
    )

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_sessions.session_id", ondelete="CASCADE"), index=True
    )
    client_correlation_id: Mapped[str] = mapped_column(String(96))
    file_name: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64))
    source_attachment_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    network_context_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    progress: Mapped[int] = mapped_column(Integer)
    attachment_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(String(64))
    deadline_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)
    worker_lease_expires_at: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ChatAttachmentJobEventRow(Base):
    __tablename__ = "chat_attachment_job_events"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_attachment_jobs.job_id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16))
    stage: Mapped[str] = mapped_column(String(16))
    progress: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[str] = mapped_column(String(64))


class MessageRow(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index(
            "uq_chat_messages_session_ordinal",
            "session_id",
            "ordinal",
            unique=True,
        ),
        Index(
            "uq_chat_messages_session_idempotency",
            "session_id",
            "idempotency_key",
            unique=True,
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
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        CheckConstraint(
            "(status = 'ACTIVE' AND is_active = 1) OR "
            "(status IN ('DISABLED', 'ARCHIVED') AND is_active = 0)",
            name="ck_users_status_active_consistency",
        ),
    )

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
    status: Mapped[str] = mapped_column(
        String(16), default="ACTIVE", server_default="ACTIVE", index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    status_changed_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    status_changed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class RoleRow(Base):
    """Formal RBAC role definition; role keys are stable authorization identifiers."""

    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("role_key", name="uq_roles_role_key"),
        CheckConstraint(
            "role_key = lower(trim(role_key)) AND length(role_key) > 0",
            name="ck_roles_normalized_key",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_roles_name",
        ),
        CheckConstraint(
            "role_type IN ('BUILTIN', 'CUSTOM')",
            name="ck_roles_role_type",
        ),
        CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="ck_roles_status"),
        CheckConstraint("version >= 1", name="ck_roles_version"),
    )

    role_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role_key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(String(512), default="", server_default="")
    role_type: Mapped[str] = mapped_column(String(16), default="CUSTOM", server_default="CUSTOM")
    status: Mapped[str] = mapped_column(
        String(16), default="ACTIVE", server_default="ACTIVE", index=True
    )
    protected: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(64))
    archived_at: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RoleCapabilityRow(Base):
    """Assignment of a code-authoritative Capability key to a formal role."""

    __tablename__ = "role_capabilities"
    __table_args__ = (
        CheckConstraint(
            "capability_key = lower(trim(capability_key)) AND length(capability_key) > 0",
            name="ck_role_capabilities_normalized_key",
        ),
    )

    role_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("roles.role_id", name="fk_role_capabilities_role", ondelete="RESTRICT"),
        primary_key=True,
    )
    capability_key: Mapped[str] = mapped_column(String(128), primary_key=True, index=True)
    assigned_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    assigned_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(256))


class UserRoleAssignmentRow(Base):
    """Current many-role assignment; removal is audited before physical deletion."""

    __tablename__ = "user_role_assignments"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "role_id",
            name="uq_user_role_assignments_user_role",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_user_role_assignments_valid_window",
        ),
        CheckConstraint(
            "length(trim(assign_reason)) > 0",
            name="ck_user_role_assignments_assign_reason",
        ),
    )

    assignment_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.user_id", name="fk_user_role_assignments_user", ondelete="RESTRICT"),
        index=True,
    )
    role_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("roles.role_id", name="fk_user_role_assignments_role", ondelete="RESTRICT"),
        index=True,
    )
    valid_from: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_by: Mapped[str] = mapped_column(String(64))
    assign_reason: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))


class AuthorizationStateRow(Base):
    """Singleton monotonic authorization revision, independent from audit retention."""

    __tablename__ = "authorization_state"
    __table_args__ = (
        CheckConstraint("state_id = 1", name="ck_authorization_state_singleton"),
        CheckConstraint("revision >= 1", name="ck_authorization_state_revision"),
        CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_authorization_state_reason",
        ),
    )

    state_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(256))


class DepartmentRow(Base):
    """Canonical department authority; display labels never act as IDs."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("department_code", name="uq_departments_department_code"),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_departments_status",
        ),
        CheckConstraint("revision >= 0", name="ck_departments_revision"),
        CheckConstraint(
            "department_code = lower(trim(department_code)) AND length(department_code) > 0",
            name="ck_departments_normalized_code",
        ),
        CheckConstraint(
            "length(trim(display_name)) > 0",
            name="ck_departments_display_name",
        ),
        CheckConstraint("sort_order >= 0", name="ck_departments_sort_order"),
    )

    department_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    department_code: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(128))
    # The hierarchy is organizational metadata only in Batch 3.  It must not
    # be read as a Resource Grant or ScopeGrant input.
    parent_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "departments.department_id",
            name="fk_departments_parent_id",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(64))
    updated_by: Mapped[str] = mapped_column(String(64))


class UserDepartmentMembershipRow(Base):
    """P0 stores multiple memberships but authorizes only one active primary."""

    __tablename__ = "user_department_memberships"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "department_id",
            name="uq_user_department_memberships_user_department",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_user_department_memberships_status",
        ),
        CheckConstraint(
            "revision >= 0",
            name="ck_user_department_memberships_revision",
        ),
        CheckConstraint(
            "membership_type IN ('PRIMARY', 'SECONDARY')",
            name="ck_user_department_memberships_type",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_user_department_memberships_valid_window",
        ),
        CheckConstraint(
            "length(trim(assign_reason)) > 0",
            name="ck_user_department_memberships_assign_reason",
        ),
        Index(
            "uq_user_department_memberships_active_primary",
            "user_id",
            unique=True,
            sqlite_where=text("is_primary = 1 AND status = 'ACTIVE'"),
        ),
    )

    membership_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        # Organizational history is authority data.  A user may not be
        # physically purged while a Membership still references it.
        ForeignKey(
            "users.user_id",
            name="fk_user_department_memberships_user",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    department_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("departments.department_id", ondelete="RESTRICT"),
        index=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    membership_type: Mapped[str] = mapped_column(
        String(16),
        default="SECONDARY",
        server_default="SECONDARY",
    )
    # This is only future Resource Grant source eligibility.  No Batch 3
    # query path may consume it to grant a KB, datasource, or catalog access.
    access_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    valid_from: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE")
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    assigned_by: Mapped[str] = mapped_column(String(64), default="system", server_default="system")
    assign_reason: Mapped[str] = mapped_column(
        String(256),
        default="Unspecified membership assignment",
        server_default="Unspecified membership assignment",
    )
    created_by: Mapped[str] = mapped_column(String(64))
    updated_by: Mapped[str] = mapped_column(String(64))


class DepartmentMembershipAuditRow(Base):
    """Durable, payload-safe audit records for organizational authority changes."""

    __tablename__ = "department_membership_audit"
    __table_args__ = (
        CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_department_membership_audit_reason",
        ),
        CheckConstraint(
            "authorization_revision >= 1",
            name="ck_department_membership_audit_authorization_revision",
        ),
    )

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), index=True)
    entity_id: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    actor_user_id: Mapped[str] = mapped_column(String(36), index=True)
    department_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    target_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    membership_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    old_parent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_parent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    new_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(String(256))
    authorization_revision: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), index=True)


class KnowledgeBaseAccessGrantRow(Base):
    """Canonical P0/V2 resource-authorization facts; never a ScopeGrant."""

    __tablename__ = "knowledge_base_access_grants"
    __table_args__ = (
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "knowledge_base_id",
            "capability",
            name="uq_kb_access_grants_subject_kb_capability",
        ),
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "database_source_id",
            "capability",
            name="uq_resource_access_grants_subject_db_capability",
        ),
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "query_rule_id",
            "capability",
            name="uq_resource_access_grants_subject_rule_capability",
        ),
        CheckConstraint(
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION', 'USER')",
            name="ck_kb_access_grants_subject_type",
        ),
        CheckConstraint("capability = 'QUERY'", name="ck_kb_access_grants_capability"),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'REVOKED')",
            name="ck_kb_access_grants_status",
        ),
        CheckConstraint(
            "resource_type IN ('KNOWLEDGE_BASE', 'DATABASE_SOURCE', 'DATA_QUERY_RULE')",
            name="ck_kb_access_grants_resource_type",
        ),
        CheckConstraint(
            "(resource_type = 'KNOWLEDGE_BASE' AND knowledge_base_id IS NOT NULL AND database_source_id IS NULL AND query_rule_id IS NULL) OR "
            "(resource_type = 'DATABASE_SOURCE' AND knowledge_base_id IS NULL AND database_source_id IS NOT NULL AND length(trim(database_source_id)) > 0 AND query_rule_id IS NULL) OR "
            "(resource_type = 'DATA_QUERY_RULE' AND knowledge_base_id IS NULL AND database_source_id IS NULL AND query_rule_id IS NOT NULL AND length(trim(query_rule_id)) > 0)",
            name="ck_resource_access_grants_exact_resource",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_kb_access_grants_valid_window",
        ),
        CheckConstraint(
            "subject_type <> 'USER' OR valid_until IS NOT NULL",
            name="ck_kb_access_grants_user_valid_until",
        ),
        CheckConstraint(
            "(status = 'REVOKED' AND revoked_at IS NOT NULL AND "
            "revoked_by IS NOT NULL AND length(trim(revoked_by)) > 0) OR "
            "(status IN ('ACTIVE', 'INACTIVE') AND revoked_at IS NULL AND revoked_by IS NULL)",
            name="ck_kb_access_grants_revocation_state",
        ),
        CheckConstraint(
            "length(trim(grant_reason)) > 0",
            name="ck_kb_access_grants_grant_reason",
        ),
        CheckConstraint("revision >= 0", name="ck_kb_access_grants_revision"),
    )

    grant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(16), index=True)
    subject_id: Mapped[str] = mapped_column(String(64), index=True)
    knowledge_base_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "knowledge_bases.kb_id",
            name="fk_kb_access_grants_knowledge_base",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    database_source_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    query_rule_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    resource_type: Mapped[str] = mapped_column(
        String(32), default="KNOWLEDGE_BASE", server_default="KNOWLEDGE_BASE"
    )
    capability: Mapped[str] = mapped_column(String(16), default="QUERY", server_default="QUERY")
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE")
    valid_from: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Any | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    grant_reason: Mapped[str] = mapped_column(
        String(256),
        default="Unspecified resource grant",
        server_default="Unspecified resource grant",
    )
    revoked_at: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(64))


class ResourceGrantAuditRow(Base):
    """Immutable authorization-change history; it is not grant authority."""

    __tablename__ = "resource_grant_audit"
    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION', 'USER')",
            name="ck_resource_grant_audit_subject_type",
        ),
        CheckConstraint(
            "resource_type IN ('KNOWLEDGE_BASE', 'DATABASE_SOURCE', 'DATA_QUERY_RULE')",
            name="ck_resource_grant_audit_resource_type",
        ),
        CheckConstraint(
            "(resource_type = 'KNOWLEDGE_BASE' AND knowledge_base_id IS NOT NULL AND database_source_id IS NULL AND query_rule_id IS NULL) OR "
            "(resource_type = 'DATABASE_SOURCE' AND knowledge_base_id IS NULL AND database_source_id IS NOT NULL AND length(trim(database_source_id)) > 0 AND query_rule_id IS NULL) OR "
            "(resource_type = 'DATA_QUERY_RULE' AND knowledge_base_id IS NULL AND database_source_id IS NULL AND query_rule_id IS NOT NULL AND length(trim(query_rule_id)) > 0)",
            name="ck_resource_grant_audit_exact_resource",
        ),
        CheckConstraint(
            "capability = 'QUERY'",
            name="ck_resource_grant_audit_capability",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="ck_resource_grant_audit_valid_window",
        ),
        CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_resource_grant_audit_reason",
        ),
        CheckConstraint(
            "authorization_revision >= 1",
            name="ck_resource_grant_audit_authorization_revision",
        ),
    )

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    grant_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(
            "knowledge_base_access_grants.grant_id",
            name="fk_resource_grant_audit_grant",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        index=True,
    )
    subject_type: Mapped[str] = mapped_column(String(16), index=True)
    subject_id: Mapped[str] = mapped_column(String(64), index=True)
    resource_type: Mapped[str] = mapped_column(String(32), default="KNOWLEDGE_BASE")
    knowledge_base_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey(
            "knowledge_bases.kb_id",
            name="fk_resource_grant_audit_knowledge_base",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    database_source_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    query_rule_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    capability: Mapped[str] = mapped_column(String(16), default="QUERY")
    action: Mapped[str] = mapped_column(String(64), index=True)
    valid_from: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Any | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(String(256))
    authorization_revision: Mapped[int] = mapped_column(Integer, index=True)
    previous_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    new_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), index=True)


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
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    new_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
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
    narratives_snapshot_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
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
    schema_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    snapshot_payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class GoalReportArtifactRow(Base):
    """An immutable generic Goal HTML artifact; no invented period or as-of."""

    __tablename__ = "goal_report_artifact_records"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_goal_report_artifact_idempotency"),
        UniqueConstraint(
            "actor_id", "request_id", "report_goal_id", name="uq_goal_report_artifact_request"
        ),
        CheckConstraint("revision = 1", name="ck_goal_report_artifact_revision"),
        CheckConstraint(
            "byte_size > 0 AND byte_size <= 10485760", name="ck_goal_report_artifact_size"
        ),
        Index("ix_goal_report_artifact_owner_created", "actor_id", "created_at"),
    )

    report_snapshot_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    request_id: Mapped[str] = mapped_column(String(256), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(256), nullable=False)
    report_goal_id: Mapped[str] = mapped_column(String(256), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_html: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    canonical_html_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    template_id: Mapped[str] = mapped_column(String(256), nullable=False)
    template_version: Mapped[str] = mapped_column(String(64), nullable=False)
    renderer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


for _goal_report_action in ("UPDATE", "DELETE"):
    event.listen(
        GoalReportArtifactRow.__table__,
        "after_create",
        DDL(f"""CREATE TRIGGER trg_goal_report_artifacts_no_{_goal_report_action.lower()}
        BEFORE {_goal_report_action} ON goal_report_artifact_records
        BEGIN SELECT RAISE(ABORT, 'Goal report artifacts are immutable'); END""").execute_if(
            dialect="sqlite"
        ),
    )


class ReportSnapshotV4Row(Base):
    """Immutable V4 revision plus mutable lifecycle metadata and canonical HTML."""

    __tablename__ = "report_snapshot_v4_records"
    __table_args__ = (
        Index("ix_report_snapshot_v4_series_revision", "series_key", "revision"),
        Index("ix_report_snapshot_v4_owner_created", "created_by", "created_at"),
        Index(
            "uq_report_snapshot_v4_latest_series",
            "series_key",
            unique=True,
            sqlite_where=text("is_latest = 1"),
        ),
        UniqueConstraint("idempotency_key", name="uq_report_snapshot_v4_idempotency"),
        CheckConstraint("revision >= 1", name="ck_report_snapshot_v4_revision"),
        CheckConstraint("status = 'generated'", name="ck_report_snapshot_v4_generated"),
        CheckConstraint(
            "(is_archived = 0 AND archived_at IS NULL AND archived_by IS NULL) OR "
            "(is_archived = 1 AND archived_at IS NOT NULL AND archived_by IS NOT NULL)",
            name="ck_report_snapshot_v4_archive_metadata",
        ),
    )

    report_snapshot_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_key: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    report_family: Mapped[str] = mapped_column(String(64), nullable=False)
    period_granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    period_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    period_start: Mapped[str] = mapped_column(String(64), nullable=False)
    period_end_exclusive: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    data_as_of: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_html: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    canonical_html_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    template_id: Mapped[str] = mapped_column(String(256), nullable=False)
    template_version: Mapped[str] = mapped_column(String(64), nullable=False)
    renderer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    supersedes_report_snapshot_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    supersedes_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    archived_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    runtime_retry_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )


class HistoricalAnalysisArtifactRow(Base):
    """Owner-isolated, hash-closed Analysis output closure for ad-hoc reports."""

    __tablename__ = "historical_analysis_artifacts"
    __table_args__ = (
        Index(
            "ix_historical_analysis_owner_produced",
            "organization_id",
            "owner_actor_id",
            "produced_at",
        ),
        CheckConstraint("revision >= 1", name="ck_historical_analysis_revision"),
    )

    analysis_output_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    analysis_output_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    closure_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    scope_projection_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    produced_at: Mapped[str] = mapped_column(String(64), nullable=False)
    stored_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportSnapshotV4RequestLinkRow(Base):
    """Durable request lookup pointing at one immutable V4 revision."""

    __tablename__ = "report_snapshot_v4_request_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["report_snapshot_id", "report_snapshot_revision"],
            [
                "report_snapshot_v4_records.report_snapshot_id",
                "report_snapshot_v4_records.revision",
            ],
            ondelete="CASCADE",
            name="fk_report_snapshot_v4_request_link_snapshot",
        ),
        Index(
            "ix_report_snapshot_v4_request_link_snapshot",
            "report_snapshot_id",
            "report_snapshot_revision",
        ),
    )

    request_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    report_snapshot_id: Mapped[str] = mapped_column(String(256), nullable=False)
    report_snapshot_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    report_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    associated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportDefinitionRevisionRow(Base):
    """Immutable standard-report definition revision."""

    __tablename__ = "report_definition_revisions"
    __table_args__ = (
        Index("ix_report_definition_org_status", "organization_id", "status"),
        CheckConstraint("revision >= 1", name="ck_report_definition_revision"),
    )

    definition_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    report_family_id: Mapped[str] = mapped_column(String(64), nullable=False)
    template_id: Mapped[str] = mapped_column(String(256), nullable=False)
    template_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportRecipientRevisionRow(Base):
    """Immutable internal actor recipient set; contains no channel secret."""

    __tablename__ = "report_recipient_revisions"
    __table_args__ = (CheckConstraint("revision >= 1", name="ck_report_recipient_revision"),)

    recipient_revision_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportScheduleRevisionRow(Base):
    """Immutable schedule revision with one current pointer per schedule."""

    __tablename__ = "report_schedule_revisions"
    __table_args__ = (
        Index(
            "uq_report_schedule_current",
            "schedule_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
        Index(
            "ix_report_schedule_due_scope",
            "organization_id",
            "status",
            "owner_actor_id",
        ),
        CheckConstraint("revision >= 1", name="ck_report_schedule_revision"),
    )

    schedule_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    definition_id: Mapped[str] = mapped_column(String(256), nullable=False)
    definition_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    recipient_revision_id: Mapped[str] = mapped_column(String(256), nullable=False)
    recipient_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportRunRow(Base):
    """Durable scheduled run state with CAS version and worker lease."""

    __tablename__ = "report_runs"
    __table_args__ = (
        UniqueConstraint(
            "schedule_id",
            "schedule_revision",
            "nominal_period_start",
            "nominal_period_end",
            name="uq_report_run_nominal_period",
        ),
        Index("ix_report_run_status_deadline", "status", "lease_expires_at"),
        CheckConstraint("row_version >= 1", name="ck_report_run_row_version"),
        CheckConstraint(
            "(lease_owner IS NULL AND lease_expires_at IS NULL) OR "
            "(lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_report_run_lease",
        ),
    )

    run_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False)
    schedule_id: Mapped[str] = mapped_column(String(256), nullable=False)
    schedule_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    nominal_period_start: Mapped[str] = mapped_column(String(64), nullable=False)
    nominal_period_end: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    lease_expires_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportDeliveryRecordRow(Base):
    """Immutable in-app delivery effect revision."""

    __tablename__ = "report_delivery_records"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "recipient_actor_id",
            "channel",
            "revision",
            name="uq_report_delivery_recipient_revision",
        ),
        Index(
            "ix_report_delivery_recipient_status",
            "recipient_actor_id",
            "status",
        ),
        CheckConstraint("revision >= 1", name="ck_report_delivery_revision"),
    )

    delivery_record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(String(256), nullable=False)
    recipient_actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    recipient_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    queued_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ReportControlAuditEventRow(Base):
    """Append-only audit event for report control-plane mutations."""

    __tablename__ = "report_control_audit_events"
    __table_args__ = (
        Index(
            "ix_report_control_audit_resource",
            "resource_type",
            "resource_id",
            "occurred_at",
        ),
    )

    audit_event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    outcome: Mapped[str] = mapped_column(
        String(32), nullable=False, default="succeeded", server_default="succeeded"
    )
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class ExportArtifactRow(Base):
    """One durable record per business report export attempt."""

    __tablename__ = "report_export_artifacts"
    __table_args__ = (
        Index(
            "uq_report_export_artifact_idempotency",
            "idempotency_key",
            unique=True,
        ),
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


class PrivateServerCitationCatalogRow(Base):
    """Private durable KB lineage for Citation reproduction.

    This table is intentionally separate from ``EvidenceRow`` because that
    row's Citation-shaped payload is exposed by the observability API.
    """

    __tablename__ = "private_server_citation_catalogs"
    __table_args__ = (
        UniqueConstraint(
            "evidence_bundle_id",
            "evidence_bundle_revision",
            "evidence_bundle_hash",
            name="uq_private_server_citation_catalog_bundle",
        ),
        UniqueConstraint(
            "catalog_hash",
            name="uq_private_server_citation_catalog_hash",
        ),
        CheckConstraint(
            "evidence_bundle_revision >= 1",
            name="ck_private_server_citation_catalog_bundle_revision",
        ),
        CheckConstraint(
            "length(evidence_bundle_hash) = 64 AND length(catalog_hash) = 64",
            name="ck_private_server_citation_catalog_hashes",
        ),
    )

    catalog_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    evidence_bundle_id: Mapped[str] = mapped_column(String(256), index=True)
    evidence_bundle_revision: Mapped[int] = mapped_column(Integer)
    evidence_bundle_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    retain_until: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)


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


class PendingOriginalGoalContextRow(Base):
    """Short-lived encrypted source for one original V4 clarification chain."""

    __tablename__ = "pending_original_goal_contexts"
    __table_args__ = (
        UniqueConstraint(
            "original_request_id",
            "route_plan_id",
            "actor_id",
            "conversation_session_id",
            name="uq_pending_original_goal_context_chain",
        ),
    )

    context_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    initial_pending_state_id: Mapped[str] = mapped_column(String(256), index=True)
    original_request_id: Mapped[str] = mapped_column(String(256), index=True)
    route_plan_id: Mapped[str] = mapped_column(String(256), index=True)
    actor_id: Mapped[str] = mapped_column(String(256), index=True)
    conversation_session_id: Mapped[str] = mapped_column(String(256), index=True)
    query_envelope_hash: Mapped[str] = mapped_column(String(64))
    scope_seal_hash: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(64))
    key_version: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class GoalContinuationCheckpointRow(Base):
    """Encrypted Execution results; Routing holds only the opaque checkpoint ID."""

    __tablename__ = "goal_continuation_checkpoints"

    checkpoint_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    original_request_id: Mapped[str] = mapped_column(String(256), index=True)
    route_plan_id: Mapped[str] = mapped_column(String(256))
    actor_id: Mapped[str] = mapped_column(String(256))
    conversation_session_id: Mapped[str] = mapped_column(String(256))
    authority_hash: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[str] = mapped_column(String(64), index=True)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)


class GoalContinuationAuditRow(Base):
    """No document text, tool payload or credentials in continuation audit."""

    __tablename__ = "goal_continuation_audit"

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    checkpoint_id: Mapped[str] = mapped_column(String(80), index=True)
    actor_id: Mapped[str] = mapped_column(String(256))
    outcome: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(64))


class PendingOriginalGoalContextAuditRow(Base):
    """Payload-free audit of operational context reads; never a replay API."""

    __tablename__ = "pending_original_goal_context_audit"

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    pending_state_id: Mapped[str] = mapped_column(String(256), index=True)
    actor_id: Mapped[str] = mapped_column(String(256), index=True)
    outcome: Mapped[str] = mapped_column(String(16))
    reason_code: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64), index=True)


# ---------------------------------------------------------------------------
# Versioned Entity Registry v1. These rows are application-control-plane
# state only. EntitySourceBinding remains logical JSON; no physical datasource
# details, SQL, or credentials are persisted in this registry.
# ---------------------------------------------------------------------------


class EntityRegistryDraftRow(Base):
    """Mutable administration draft with optimistic-lock revision."""

    __tablename__ = "entity_registry_drafts"

    entity_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    draft_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    updated_at: Mapped[str] = mapped_column(String(64), index=True)


class EntityRegistryAssociationDraftRow(Base):
    """Association drafts published atomically with the existing entity registry."""

    __tablename__ = "entity_registry_association_drafts"
    association_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String(64))
    updated_by: Mapped[str] = mapped_column(String(128))


class EntityRegistryReleaseRow(Base):
    """Immutable normalized release snapshot. DB triggers enforce immutability."""

    __tablename__ = "entity_registry_releases"
    __table_args__ = (
        UniqueConstraint("release_version", name="uq_entity_registry_release_version"),
        UniqueConstraint("idempotency_key", name="uq_entity_registry_release_idempotency"),
    )

    release_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    release_version: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64), index=True)
    entity_content_version: Mapped[str] = mapped_column(String(128), index=True)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    published_at: Mapped[str] = mapped_column(String(64), index=True)
    published_by: Mapped[str] = mapped_column(String(128), index=True)
    change_summary: Mapped[str] = mapped_column(String(512), default="")


class EntityRegistryRuntimePointerRow(Base):
    """Exactly one V1 active-release pointer; it never stores draft content."""

    __tablename__ = "entity_registry_runtime_pointer"
    __table_args__ = (
        CheckConstraint(
            "pointer_id = 'entity_registry_v1'",
            name="ck_entity_registry_runtime_pointer_singleton",
        ),
    )

    pointer_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    active_release_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    active_release_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    entity_content_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[str] = mapped_column(String(64), index=True)
    updated_by: Mapped[str] = mapped_column(String(128))


class EntityRegistryAuditRow(Base):
    """Payload-safe administrative audit trail; snapshot contents are not duplicated."""

    __tablename__ = "entity_registry_audit"

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    action: Mapped[str] = mapped_column(String(48), index=True)
    actor_id: Mapped[str] = mapped_column(String(128), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    release_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(64), index=True)


class KnowledgeBaseDocumentRow(Base):
    """Stable document identity; legacy ``file_id`` maps to ``document_id``."""

    __tablename__ = "knowledge_base_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_documents_kb",
            ondelete="RESTRICT",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64))
    tombstoned_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    emergency_disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class DocumentRevisionRow(Base):
    """Immutable original-content revision."""

    __tablename__ = "document_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "document_id"],
            ["knowledge_base_documents.kb_id", "knowledge_base_documents.document_id"],
            name="fk_document_revisions_document",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "kb_id",
            "document_id",
            "revision_number",
            name="uq_document_revisions_number",
        ),
        UniqueConstraint(
            "kb_id",
            "document_id",
            "revision_id",
            "revision_number",
            "content_hash",
            name="uq_document_revisions_manifest_binding",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(64))
    revision_number: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int] = mapped_column(Integer)
    media_type: Mapped[str] = mapped_column(String(128))
    storage_ref: Mapped[str] = mapped_column(String(1024))
    created_at: Mapped[str] = mapped_column(String(64))
    retain_until: Mapped[str] = mapped_column(String(64))


class KnowledgeBaseContentVersionRow(Base):
    __tablename__ = "knowledge_base_content_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_content_versions_kb",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "version", name="uq_kb_content_versions_number"),
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_kb_content_versions_status",
        ),
        CheckConstraint(
            "(status = 'failed' AND failure_code IS NOT NULL) OR "
            "(status != 'failed' AND failure_code IS NULL)",
            name="ck_kb_content_versions_failure",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    manifest_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64))
    retain_until: Mapped[str] = mapped_column(String(64))
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class KnowledgeBaseContentManifestItemRow(Base):
    __tablename__ = "knowledge_base_content_manifest_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_kb_manifest_items_content_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "document_id", "revision_id", "revision_number", "content_hash"],
            [
                "document_revisions.kb_id",
                "document_revisions.document_id",
                "document_revisions.revision_id",
                "document_revisions.revision_number",
                "document_revisions.content_hash",
            ],
            name="fk_kb_manifest_items_revision",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "kb_id",
            "content_version_id",
            "ordinal",
            name="uq_kb_manifest_items_ordinal",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision_id: Mapped[str] = mapped_column(String(256))
    revision_number: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(512))
    enabled: Mapped[bool] = mapped_column(Boolean)
    ordinal: Mapped[int] = mapped_column(Integer)


class IndexVersionRow(Base):
    """P8: one immutable index build for one KB. Rebuild = new row + new
    collection (kb_{kb_id}_v{n}), never an overwrite; exactly one row per KB
    has status='active'. KBs with no rows resolve to legacy kb_default."""

    __tablename__ = "index_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_index_versions_content_version",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "index_id", name="uq_index_versions_kb_id_index_id"),
        UniqueConstraint("kb_id", "version", name="uq_index_versions_kb_id_version"),
        CheckConstraint(
            "schema_version != 'knowledge-base-document-index-version.v1' OR ("
            "version >= 1 AND chunk_count >= 0 AND "
            "status IN ('building', 'ready', 'failed') AND "
            "content_version_id IS NOT NULL AND content_manifest_hash IS NOT NULL AND "
            "retain_until IS NOT NULL AND ("
            "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
            "AND failure_code IS NULL) OR "
            "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)))",
            name="ck_index_versions_release_state",
        ),
    )

    index_id: Mapped[str] = mapped_column(String(256), primary_key=True)  # {kb_id}-v{n}
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    collection: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), index=True
    )  # building|ready|active|retired|failed
    embedding_fingerprint: Mapped[str] = mapped_column(String(256), default="")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    validation_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), default="")
    activated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schema_version: Mapped[str] = mapped_column(
        String(64), default="legacy-index-version.v0", server_default="legacy-index-version.v0"
    )
    content_version_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    content_manifest_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ready_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retain_until: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class KnowledgeBaseTableFactIndexVersionRow(Base):
    __tablename__ = "knowledge_base_table_fact_index_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_kb_table_fact_indexes_content_version",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "version", name="uq_kb_table_fact_indexes_number"),
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_kb_table_fact_indexes_status",
        ),
        CheckConstraint("version >= 1 AND fact_count >= 0", name="ck_kb_table_fact_indexes_size"),
        CheckConstraint(
            "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
            "AND failure_code IS NULL) OR "
            "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
            name="ck_kb_table_fact_indexes_state",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    table_fact_index_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    content_version_id: Mapped[str] = mapped_column(String(256))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    content_manifest_hash: Mapped[str] = mapped_column(String(64))
    artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fact_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(String(64))
    ready_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retain_until: Mapped[str] = mapped_column(String(64))
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class KnowledgeBaseProfileDraftRow(Base):
    __tablename__ = "knowledge_base_profile_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_profile_drafts_kb",
            ondelete="RESTRICT",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_draft_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text)
    routing_terms_json: Mapped[list[str]] = mapped_column(JSON)
    business_domains_json: Mapped[list[str]] = mapped_column(JSON)
    entity_types_json: Mapped[list[str]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(256))


class KnowledgeBaseProfileVersionRow(Base):
    __tablename__ = "knowledge_base_profile_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_profile_versions_kb",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "version", name="uq_kb_profile_versions_number"),
        CheckConstraint("version >= 1", name="ck_kb_profile_versions_version"),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text)
    routing_terms_json: Mapped[list[str]] = mapped_column(JSON)
    business_domains_json: Mapped[list[str]] = mapped_column(JSON)
    entity_types_json: Mapped[list[str]] = mapped_column(JSON)
    approved_by: Mapped[str] = mapped_column(String(256))
    approved_at: Mapped[str] = mapped_column(String(64))
    retain_until: Mapped[str] = mapped_column(String(64))


class KnowledgeBaseProfileIndexVersionRow(Base):
    __tablename__ = "knowledge_base_profile_index_versions"
    __table_args__ = (
        UniqueConstraint("version", name="uq_kb_profile_index_versions_number"),
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_kb_profile_index_versions_status",
        ),
        CheckConstraint("version >= 1", name="ck_kb_profile_index_versions_version"),
        CheckConstraint(
            "(status = 'ready' AND artifact_hash IS NOT NULL AND ready_at IS NOT NULL "
            "AND failure_code IS NULL) OR "
            "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
            name="ck_kb_profile_index_versions_state",
        ),
    )

    profile_index_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_fingerprint: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[str] = mapped_column(String(64))
    ready_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retain_until: Mapped[str] = mapped_column(String(64))
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class KnowledgeBaseProfileIndexMemberRow(Base):
    __tablename__ = "knowledge_base_profile_index_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_index_version_id"],
            ["knowledge_base_profile_index_versions.profile_index_version_id"],
            name="fk_kb_profile_index_members_index",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "profile_version_id"],
            [
                "knowledge_base_profile_versions.kb_id",
                "knowledge_base_profile_versions.profile_version_id",
            ],
            name="fk_kb_profile_index_members_profile",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "profile_index_version_id",
            "ordinal",
            name="uq_kb_profile_index_members_ordinal",
        ),
        CheckConstraint("ordinal >= 0", name="ck_kb_profile_index_members_ordinal"),
    )

    profile_index_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_version_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer)


class KnowledgeBaseReleaseRow(Base):
    __tablename__ = "knowledge_base_releases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_releases_kb",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_kb_releases_content_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "document_index_version_id"],
            ["index_versions.kb_id", "index_versions.index_id"],
            name="fk_kb_releases_document_index",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "table_fact_index_version_id"],
            [
                "knowledge_base_table_fact_index_versions.kb_id",
                "knowledge_base_table_fact_index_versions.table_fact_index_version_id",
            ],
            name="fk_kb_releases_table_fact_index",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "profile_version_id"],
            [
                "knowledge_base_profile_versions.kb_id",
                "knowledge_base_profile_versions.profile_version_id",
            ],
            name="fk_kb_releases_profile_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["profile_index_version_id"],
            ["knowledge_base_profile_index_versions.profile_index_version_id"],
            name="fk_kb_releases_profile_index",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["profile_index_version_id", "kb_id", "profile_version_id"],
            [
                "knowledge_base_profile_index_members.profile_index_version_id",
                "knowledge_base_profile_index_members.kb_id",
                "knowledge_base_profile_index_members.profile_version_id",
            ],
            name="fk_kb_releases_profile_index_member",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "release_id", name="uq_kb_releases_kb_id_release_id"),
        UniqueConstraint("kb_id", "release_number", name="uq_kb_releases_number"),
        CheckConstraint("release_number >= 1", name="ck_kb_releases_number"),
        CheckConstraint(
            "(status = 'ready' AND ready_at IS NOT NULL AND failure_code IS NULL) OR "
            "(status = 'failed' AND ready_at IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'building' AND ready_at IS NULL AND failure_code IS NULL)",
            name="ck_kb_releases_state",
        ),
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_kb_releases_status",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    release_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    release_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    content_version_id: Mapped[str] = mapped_column(String(256))
    document_index_version_id: Mapped[str] = mapped_column(String(256))
    table_fact_index_version_id: Mapped[str] = mapped_column(String(256))
    profile_version_id: Mapped[str] = mapped_column(String(256))
    profile_index_version_id: Mapped[str] = mapped_column(String(256))
    manifest_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(64))
    ready_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retain_until: Mapped[str] = mapped_column(String(64))
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ReleaseBusinessDateReviewRow(Base):
    """One immutable review payload for an exact KB Release."""

    __tablename__ = "release_business_date_reviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "release_id"],
            ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
            name="fk_release_business_date_review_release",
            ondelete="RESTRICT",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    release_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    release_manifest_hash: Mapped[str] = mapped_column(String(64))
    content_version_id: Mapped[str] = mapped_column(String(256))
    content_manifest_hash: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    review_hash: Mapped[str] = mapped_column(String(64))


class KnowledgeBaseChangeJobRow(Base):
    __tablename__ = "knowledge_base_change_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_change_jobs_kb",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "base_content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_kb_change_jobs_base_content",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "result_content_version_id"],
            [
                "knowledge_base_content_versions.kb_id",
                "knowledge_base_content_versions.content_version_id",
            ],
            name="fk_kb_change_jobs_result_content",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("kb_id", "idempotency_key", name="uq_kb_change_jobs_idempotency"),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_kb_change_jobs_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
            name="ck_kb_change_jobs_attempts",
        ),
        CheckConstraint("max_attempts <= 20", name="ck_kb_change_jobs_max_attempts"),
        CheckConstraint(
            "status != 'failed' OR error_json IS NULL "
            "OR COALESCE(json_extract(error_json, '$.retryable'), 0) = 0 "
            "OR attempt_count = max_attempts",
            name="ck_kb_change_jobs_retryable_terminal",
        ),
        CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND completed_at IS NULL "
            "AND error_json IS NULL AND result_content_version_id IS NULL) OR "
            "(status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL "
            "AND error_json IS NULL AND result_content_version_id IS NULL) OR "
            "(status = 'succeeded' AND started_at IS NOT NULL AND completed_at IS NOT NULL "
            "AND error_json IS NULL AND result_content_version_id IS NOT NULL) OR "
            "(status = 'failed' AND completed_at IS NOT NULL AND error_json IS NOT NULL "
            "AND result_content_version_id IS NULL) OR "
            "(status = 'cancelled' AND completed_at IS NOT NULL AND error_json IS NULL "
            "AND result_content_version_id IS NULL)",
            name="ck_kb_change_jobs_state",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    change_job_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(256))
    status: Mapped[str] = mapped_column(String(16))
    change_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    attempt_count: Mapped[int] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer)
    base_content_version_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    result_content_version_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completed_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )


class KnowledgeBaseActivationEventRow(Base):
    __tablename__ = "knowledge_base_activation_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kb_id", "previous_release_id"],
            ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
            name="fk_kb_activation_events_previous_release",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["kb_id", "release_id"],
            ["knowledge_base_releases.kb_id", "knowledge_base_releases.release_id"],
            name="fk_kb_activation_events_release",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "action IN ('activate', 'rollback')",
            name="ck_kb_activation_events_action",
        ),
        CheckConstraint(
            "resulting_row_version = expected_row_version + 1",
            name="ck_kb_activation_events_row_version",
        ),
        CheckConstraint(
            "expected_row_version >= 0",
            name="ck_kb_activation_events_expected_row_version",
        ),
        CheckConstraint(
            "action != 'rollback' OR previous_release_id IS NOT NULL",
            name="ck_kb_activation_events_rollback_previous",
        ),
        CheckConstraint(
            "previous_release_id IS NULL OR previous_release_id != release_id",
            name="ck_kb_activation_events_release_change",
        ),
    )

    kb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    activation_event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(16))
    previous_release_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    release_id: Mapped[str] = mapped_column(String(256))
    expected_row_version: Mapped[int] = mapped_column(Integer)
    resulting_row_version: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(String(256))
    reason: Mapped[str] = mapped_column(String(512))
    occurred_at: Mapped[str] = mapped_column(String(64))
    retain_until: Mapped[str] = mapped_column(String(64))


class KnowledgeBaseSchemaRepairRow(Base):
    """Internal marker used only to make sparse legacy migration repair reversible."""

    __tablename__ = "knowledge_base_schema_repairs"

    repair_key: Mapped[str] = mapped_column(String(128), primary_key=True)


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


# Migration-only historical rows. The corresponding Shadow/Comparison runtime
# paths are retired; keeping their exact schemas in metadata prevents Alembic
# from proposing destructive table removal.
class ExperimentRunHistoryRow(Base):
    __tablename__ = "experiment_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)


class ExecutionEvidenceComparisonHistoryRow(Base):
    __tablename__ = "execution_evidence_comparisons"

    comparison_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_run_id: Mapped[str] = mapped_column(String(80), index=True)
    verdict: Mapped[str] = mapped_column(String(40), index=True)
    comparability: Mapped[str] = mapped_column(String(24), index=True)
    release_id: Mapped[str] = mapped_column(String(80), index=True)
    runtime_data_profile_id: Mapped[str] = mapped_column(String(80), index=True)
    capability_ids_json: Mapped[list[Any]] = mapped_column(JSON)
    data_control_block_count: Mapped[int] = mapped_column(Integer)
    latency_delta_ms: Mapped[int] = mapped_column(Integer)
    record_hash: Mapped[str] = mapped_column(String(80))
    record_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    graph_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


class AnalysisShadowComparisonHistoryRow(Base):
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


class AnalysisShadowReviewHistoryRow(Base):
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
    fault_layers_json: Mapped[list[Any]] = mapped_column(JSON)
    record_hash: Mapped[str] = mapped_column(String(80))
    record_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(64), index=True)
    updated_at: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(64), index=True)


_SQLITE_IMMUTABILITY_DDL: tuple[tuple[object, str], ...] = (
    (
        KnowledgeBaseAccessGrantRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_access_grants_department_insert
        BEFORE INSERT ON knowledge_base_access_grants
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """,
    ),
    (
        KnowledgeBaseAccessGrantRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_access_grants_department_update
        BEFORE UPDATE OF subject_type, subject_id ON knowledge_base_access_grants
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """,
    ),
    (
        EntityRegistryReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_entity_registry_releases_immutable_update
        BEFORE UPDATE ON entity_registry_releases
        BEGIN SELECT RAISE(ABORT, 'entity registry releases are immutable'); END
        """,
    ),
    (
        KnowledgeBaseReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_knowledge_bases_active_release_ready_insert
        BEFORE INSERT ON knowledge_bases
        WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM knowledge_base_releases r
            WHERE r.kb_id = NEW.kb_id
              AND r.release_id = NEW.active_release_id
              AND r.status = 'ready'
        )
        BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END
        """,
    ),
    (
        KnowledgeBaseReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_knowledge_bases_active_release_ready_update
        BEFORE UPDATE OF active_release_id, migration_state ON knowledge_bases
        WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM knowledge_base_releases r
            WHERE r.kb_id = NEW.kb_id
              AND r.release_id = NEW.active_release_id
              AND r.status = 'ready'
        )
        BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END
        """,
    ),
    (
        EntityRegistryReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_entity_registry_releases_immutable_delete
        BEFORE DELETE ON entity_registry_releases
        BEGIN SELECT RAISE(ABORT, 'entity registry releases are immutable'); END
        """,
    ),
    (
        DocumentRevisionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_document_revisions_immutable_update
        BEFORE UPDATE ON document_revisions
        BEGIN SELECT RAISE(ABORT, 'document revisions are immutable'); END
        """,
    ),
    (
        DocumentRevisionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_document_revisions_immutable_delete
        BEFORE DELETE ON document_revisions
        BEGIN SELECT RAISE(ABORT, 'document revisions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseContentVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_content_versions_terminal_update
        BEFORE UPDATE ON knowledge_base_content_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal content versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseContentVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_content_versions_terminal_delete
        BEFORE DELETE ON knowledge_base_content_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal content versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseContentManifestItemRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_manifest_items_terminal_insert
        BEFORE INSERT ON knowledge_base_content_manifest_items
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_content_versions v
            WHERE v.kb_id = NEW.kb_id
              AND v.content_version_id = NEW.content_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END
        """,
    ),
    (
        KnowledgeBaseContentManifestItemRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_manifest_items_terminal_update
        BEFORE UPDATE ON knowledge_base_content_manifest_items
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_content_versions v
            WHERE v.kb_id = OLD.kb_id
              AND v.content_version_id = OLD.content_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END
        """,
    ),
    (
        KnowledgeBaseContentManifestItemRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_manifest_items_terminal_delete
        BEFORE DELETE ON knowledge_base_content_manifest_items
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_content_versions v
            WHERE v.kb_id = OLD.kb_id
              AND v.content_version_id = OLD.content_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal content manifests are immutable'); END
        """,
    ),
    (
        IndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_index_versions_release_terminal_update
        BEFORE UPDATE ON index_versions
        WHEN OLD.schema_version = 'knowledge-base-document-index-version.v1'
         AND OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal document index versions are immutable'); END
        """,
    ),
    (
        IndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_index_versions_release_terminal_delete
        BEFORE DELETE ON index_versions
        WHEN OLD.schema_version = 'knowledge-base-document-index-version.v1'
         AND OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal document index versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseTableFactIndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_table_fact_indexes_terminal_update
        BEFORE UPDATE ON knowledge_base_table_fact_index_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal table fact index versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseTableFactIndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_table_fact_indexes_terminal_delete
        BEFORE DELETE ON knowledge_base_table_fact_index_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal table fact index versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_versions_immutable_update
        BEFORE UPDATE ON knowledge_base_profile_versions
        BEGIN SELECT RAISE(ABORT, 'profile versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_versions_immutable_delete
        BEFORE DELETE ON knowledge_base_profile_versions
        BEGIN SELECT RAISE(ABORT, 'profile versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileIndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_indexes_terminal_update
        BEFORE UPDATE ON knowledge_base_profile_index_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal profile index versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileIndexVersionRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_indexes_terminal_delete
        BEFORE DELETE ON knowledge_base_profile_index_versions
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal profile index versions are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileIndexMemberRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_index_members_terminal_insert
        BEFORE INSERT ON knowledge_base_profile_index_members
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_profile_index_versions v
            WHERE v.profile_index_version_id = NEW.profile_index_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileIndexMemberRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_index_members_terminal_update
        BEFORE UPDATE ON knowledge_base_profile_index_members
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_profile_index_versions v
            WHERE v.profile_index_version_id = OLD.profile_index_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END
        """,
    ),
    (
        KnowledgeBaseProfileIndexMemberRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_profile_index_members_terminal_delete
        BEFORE DELETE ON knowledge_base_profile_index_members
        WHEN EXISTS (
            SELECT 1 FROM knowledge_base_profile_index_versions v
            WHERE v.profile_index_version_id = OLD.profile_index_version_id
              AND v.status IN ('ready', 'failed')
        )
        BEGIN SELECT RAISE(ABORT, 'terminal profile index members are immutable'); END
        """,
    ),
    (
        KnowledgeBaseReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_releases_terminal_update
        BEFORE UPDATE ON knowledge_base_releases
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal knowledge base releases are immutable'); END
        """,
    ),
    (
        KnowledgeBaseReleaseRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_releases_terminal_delete
        BEFORE DELETE ON knowledge_base_releases
        WHEN OLD.status IN ('ready', 'failed')
        BEGIN SELECT RAISE(ABORT, 'terminal knowledge base releases are immutable'); END
        """,
    ),
    (
        ReleaseBusinessDateReviewRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_release_business_date_reviews_no_update
        BEFORE UPDATE ON release_business_date_reviews
        BEGIN SELECT RAISE(ABORT, 'release business date reviews are immutable'); END
        """,
    ),
    (
        ReleaseBusinessDateReviewRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_release_business_date_reviews_no_delete
        BEFORE DELETE ON release_business_date_reviews
        BEGIN SELECT RAISE(ABORT, 'release business date reviews are immutable'); END
        """,
    ),
    (
        KnowledgeBaseChangeJobRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_change_jobs_terminal_update
        BEFORE UPDATE ON knowledge_base_change_jobs
        WHEN OLD.status IN ('succeeded', 'failed', 'cancelled')
        BEGIN SELECT RAISE(ABORT, 'terminal knowledge base change jobs are immutable'); END
        """,
    ),
    (
        KnowledgeBaseChangeJobRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_change_jobs_terminal_delete
        BEFORE DELETE ON knowledge_base_change_jobs
        WHEN OLD.status IN ('succeeded', 'failed', 'cancelled')
        BEGIN SELECT RAISE(ABORT, 'terminal knowledge base change jobs are immutable'); END
        """,
    ),
    (
        KnowledgeBaseActivationEventRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_activation_events_immutable_update
        BEFORE UPDATE ON knowledge_base_activation_events
        BEGIN SELECT RAISE(ABORT, 'knowledge base activation events are immutable'); END
        """,
    ),
    (
        KnowledgeBaseActivationEventRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_kb_activation_events_immutable_delete
        BEFORE DELETE ON knowledge_base_activation_events
        BEGIN SELECT RAISE(ABORT, 'knowledge base activation events are immutable'); END
        """,
    ),
    (
        PrivateServerCitationCatalogRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_private_server_citation_catalogs_immutable_update
        BEFORE UPDATE ON private_server_citation_catalogs
        BEGIN SELECT RAISE(ABORT, 'private server Citation catalogs are immutable'); END
        """,
    ),
    (
        PrivateServerCitationCatalogRow.__table__,
        """
        CREATE TRIGGER IF NOT EXISTS trg_private_server_citation_catalogs_immutable_delete
        BEFORE DELETE ON private_server_citation_catalogs
        BEGIN SELECT RAISE(ABORT, 'private server Citation catalogs are immutable'); END
        """,
    ),
)


def purge_guarded_ddl(table: Any, ddl: str) -> str:
    if "BEFORE DELETE ON" not in ddl or table.name not in {
        "document_revisions",
        "knowledge_base_content_versions",
        "knowledge_base_content_manifest_items",
        "index_versions",
        "knowledge_base_table_fact_index_versions",
        "knowledge_base_profile_versions",
        "knowledge_base_profile_index_versions",
        "knowledge_base_profile_index_members",
        "knowledge_base_releases",
        "knowledge_base_change_jobs",
    }:
        return ddl
    scope = "p.kb_id = OLD.kb_id"
    if table.name == "knowledge_base_profile_index_versions":
        scope = "OLD.profile_index_version_id IN (SELECT value FROM json_each(p.profile_ids))"
    # purge_commit exists only inside the final locked transaction, never between retries.
    guard = f"""NOT EXISTS (
        SELECT 1 FROM knowledge_base_purges p JOIN knowledge_bases k ON k.kb_id = p.kb_id
        WHERE k.status = 'purge_commit' AND p.completed_at IS NULL AND {scope}
    )"""
    if "WHEN " in ddl:
        return ddl.replace("WHEN ", f"WHEN {guard} AND ", 1)
    return ddl.replace("BEGIN SELECT", f"WHEN {guard} BEGIN SELECT", 1)


for _table, _ddl in _SQLITE_IMMUTABILITY_DDL:
    event.listen(
        _table, "after_create", DDL(purge_guarded_ddl(_table, _ddl)).execute_if(dialect="sqlite")
    )


class ModelAccessWorkspaceRow(Base):
    __tablename__ = "model_access_workspaces"

    workspace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    data_profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    draft_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    activation_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    state_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class ModelAccessReleaseRow(Base):
    __tablename__ = "model_access_releases"

    release_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    data_profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ModelAccessCredentialRow(Base):
    __tablename__ = "model_access_credentials"
    __table_args__ = (
        UniqueConstraint("workspace_id", "data_profile_id", "connection_id", "revision"),
    )

    credential_ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    data_profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ModelAccessAuditRow(Base):
    __tablename__ = "model_access_audit"

    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    data_profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(40), nullable=False)
    object_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(80), nullable=False, default="succeeded")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class ModelAccessObservationRow(Base):
    __tablename__ = "model_access_observations"

    workspace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    data_profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    observation_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


for _model_access_table in (ModelAccessReleaseRow, ModelAccessCredentialRow, ModelAccessAuditRow):
    for _operation in ("UPDATE", "DELETE"):
        event.listen(
            _model_access_table.__table__,
            "after_create",
            DDL(
                f"CREATE TRIGGER IF NOT EXISTS trg_{_model_access_table.__tablename__}_{_operation.lower()} "
                f"BEFORE {_operation} ON {_model_access_table.__tablename__} "
                "BEGIN SELECT RAISE(ABORT, 'model access history is immutable'); END"
            ).execute_if(dialect="sqlite"),
        )


class NetworkPolicyStateRow(Base):
    __tablename__ = "network_policy_state"

    workspace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    data_profile_version: Mapped[str] = mapped_column(String(256), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    network_cutover_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class SessionNetworkBindingRow(Base):
    __tablename__ = "session_network_bindings"

    # Like the attachment catalog, the immutable binding survives deletion of a
    # conversation. Reads join the owned session, so tombstones cannot authorize.
    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    data_profile_version: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class SessionNetworkBindingRevisionRow(Base):
    __tablename__ = "session_network_binding_revisions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    data_profile_version: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class EgressGrantRow(Base):
    __tablename__ = "egress_grants"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','REVOKED')", name="ck_egress_grant_status"),
        CheckConstraint("revision >= 1", name="ck_egress_grant_revision"),
        Index(
            "ix_egress_grants_source",
            "workspace_id",
            "data_profile_version",
            "source_kind",
            "source_id",
        ),
    )

    grant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    data_profile_version: Mapped[str] = mapped_column(String(256), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[str] = mapped_column(String(256), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    revoked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class NetworkTurnAdmissionRow(Base):
    __tablename__ = "network_turn_admissions"
    __table_args__ = (Index("ix_network_turn_session", "session_id", "request_id"),)

    workspace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    data_profile_version: Mapped[str] = mapped_column(String(256), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    source_version: Mapped[str] = mapped_column(String(256), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class NetworkPolicyAuditRow(Base):
    __tablename__ = "network_policy_audit"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    data_profile_version: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[str] = mapped_column(String(256), nullable=False)
    policy_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


_NETWORK_POLICY_DDL = []
for _network_table in (
    SessionNetworkBindingRow,
    SessionNetworkBindingRevisionRow,
    NetworkTurnAdmissionRow,
    NetworkPolicyAuditRow,
):
    for _operation in ("UPDATE", "DELETE"):
        _NETWORK_POLICY_DDL.append(
            (
                _network_table.__table__,
                f"CREATE TRIGGER IF NOT EXISTS trg_{_network_table.__tablename__}_{_operation.lower()} "
                f"BEFORE {_operation} ON {_network_table.__tablename__} "
                "BEGIN SELECT RAISE(ABORT, 'network policy history is immutable'); END",
            )
        )
_NETWORK_POLICY_DDL.extend(
    (
        (
            NetworkPolicyStateRow.__table__,
            "CREATE TRIGGER IF NOT EXISTS trg_network_policy_cutover_immutable "
            "BEFORE UPDATE OF network_cutover_at ON network_policy_state "
            "WHEN OLD.network_cutover_at IS NOT NULL AND NEW.network_cutover_at IS NOT OLD.network_cutover_at "
            "BEGIN SELECT RAISE(ABORT, 'network cutover is immutable'); END",
        ),
        (
            NetworkPolicyStateRow.__table__,
            "CREATE TRIGGER IF NOT EXISTS trg_network_policy_state_no_delete BEFORE DELETE ON network_policy_state "
            "BEGIN SELECT RAISE(ABORT, 'network policy state cannot be deleted'); END",
        ),
        (
            EgressGrantRow.__table__,
            "CREATE TRIGGER IF NOT EXISTS trg_egress_grants_identity_immutable "
            "BEFORE UPDATE OF payload,workspace_id,data_profile_version,source_kind,source_id,grant_id ON egress_grants "
            "BEGIN SELECT RAISE(ABORT, 'egress grant identity is immutable'); END",
        ),
        (
            EgressGrantRow.__table__,
            "CREATE TRIGGER IF NOT EXISTS trg_egress_grants_no_delete BEFORE DELETE ON egress_grants "
            "BEGIN SELECT RAISE(ABORT, 'egress grant history cannot be deleted'); END",
        ),
    )
)
for _table, _ddl in _NETWORK_POLICY_DDL:
    event.listen(_table, "after_create", DDL(_ddl).execute_if(dialect="sqlite"))


class DataQueryRuleStateRow(Base):
    __tablename__ = "data_query_rule_states"
    __table_args__ = (CheckConstraint("revision >= 0", name="ck_data_query_rule_revision"),)

    rule_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    definition_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)


class DataQueryRuleAuditRow(Base):
    __tablename__ = "data_query_rule_audit"

    audit_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    previous_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    new_value_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    authorization_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False)


for _operation in ("UPDATE", "DELETE"):
    event.listen(
        DataQueryRuleAuditRow.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER IF NOT EXISTS trg_data_query_rule_audit_{_operation.lower()} "
            f"BEFORE {_operation} ON data_query_rule_audit "
            "BEGIN SELECT RAISE(ABORT, 'query rule history is immutable'); END"
        ).execute_if(dialect="sqlite"),
    )
