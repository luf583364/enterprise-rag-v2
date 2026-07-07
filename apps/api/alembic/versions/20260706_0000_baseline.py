"""baseline app-state schema before file content hashing"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260706_0000"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approved_mappings",
        sa.Column("parser_family", sa.String(64), primary_key=True),
        sa.Column("signature_hash", sa.String(64), primary_key=True),
        sa.Column("mapping_id", sa.String(64), nullable=False),
        sa.Column("candidate_json", sa.JSON(), nullable=False),
        sa.Column("reviewer", sa.String(128), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
    )
    op.create_table(
        "pending_reviews",
        sa.Column("signature_hash", sa.String(64), primary_key=True),
        sa.Column("parser_family", sa.String(64), nullable=False),
        sa.Column("table_id", sa.String(128), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("sample_headers_json", sa.JSON(), nullable=False),
        sa.Column("sample_title", sa.String(256), nullable=True),
        sa.Column("preview_html", sa.Text(), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False),
    )
    op.create_table(
        "table_facts",
        sa.Column("fact_id", sa.String(256), primary_key=True),
        sa.Column("kb_id", sa.String(64), nullable=False),
        sa.Column("file_id", sa.String(64), nullable=False),
        sa.Column("company", sa.String(256), nullable=True),
        sa.Column("product_model", sa.String(256), nullable=True),
        sa.Column("fact_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_table_facts_kb_id", "table_facts", ["kb_id"])
    op.create_index("ix_table_facts_file_id", "table_facts", ["file_id"])
    op.create_index("ix_table_facts_company", "table_facts", ["company"])
    op.create_table(
        "knowledge_bases",
        sa.Column("kb_id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("collection_name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("job_id", sa.String(64), primary_key=True),
        sa.Column("kb_id", sa.String(64), nullable=False),
        sa.Column("file_id", sa.String(64), nullable=False),
        sa.Column("file_name", sa.String(512), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("stage", sa.String(32), nullable=True),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("quality_stats_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_ingestion_jobs_kb_id", "ingestion_jobs", ["kb_id"])
    op.create_index("ix_ingestion_jobs_file_id", "ingestion_jobs", ["file_id"], unique=True)
    op.create_index("ix_ingestion_jobs_status", "ingestion_jobs", ["status"])
    op.create_table(
        "ingest_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("ts", sa.String(64), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
    )
    op.create_index("ix_ingest_logs_job_id", "ingest_logs", ["job_id"])
    op.create_table(
        "vector_records",
        sa.Column("collection", sa.String(128), primary_key=True),
        sa.Column("record_id", sa.String(256), primary_key=True),
        sa.Column("file_id", sa.String(64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("embedding_json", sa.JSON(), nullable=True),
    )
    op.create_index("ix_vector_records_file_id", "vector_records", ["file_id"])
    op.create_table(
        "bad_cases",
        sa.Column("case_id", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("label", sa.String(128), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("promoted_at", sa.String(64), nullable=True),
    )
    op.create_index("ix_bad_cases_status", "bad_cases", ["status"])
    op.create_table(
        "chat_sessions",
        sa.Column("session_id", sa.String(64), primary_key=True),
        sa.Column("session_type", sa.String(16), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_chat_sessions_session_type", "chat_sessions", ["session_type"])
    op.create_table(
        "chat_messages",
        sa.Column("message_id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations_json", sa.JSON(), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])
    op.create_table(
        "experiment_runs",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_experiment_runs_created_at", "experiment_runs", ["created_at"])
    op.create_table(
        "observability_outbox",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("delivered_at", sa.String(64), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
    )
    op.create_index("ix_observability_outbox_kind", "observability_outbox", ["kind"])
    op.create_index(
        "ix_observability_outbox_delivered_at", "observability_outbox", ["delivered_at"]
    )
    op.create_table(
        "evidence_packs",
        sa.Column("request_id", sa.String(64), primary_key=True),
        sa.Column("release_id", sa.String(64), nullable=True),
        sa.Column("kb_id", sa.String(64), nullable=True),
        sa.Column("standalone_query", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(80), nullable=False),
        sa.Column("result_hash", sa.String(80), nullable=False),
        sa.Column("items_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_evidence_packs_release_id", "evidence_packs", ["release_id"])
    op.create_index("ix_evidence_packs_created_at", "evidence_packs", ["created_at"])
    op.create_table(
        "index_versions",
        sa.Column("index_id", sa.String(96), primary_key=True),
        sa.Column("kb_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("collection", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("embedding_fingerprint", sa.String(80), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("validation_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("activated_at", sa.String(64), nullable=True),
    )
    op.create_index("ix_index_versions_kb_id", "index_versions", ["kb_id"])
    op.create_index("ix_index_versions_status", "index_versions", ["status"])
    op.create_table(
        "dataset_versions",
        sa.Column("version_id", sa.String(96), primary_key=True),
        sa.Column("dataset_id", sa.String(64), nullable=False),
        sa.Column("content_sha256", sa.String(80), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("annotated_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("ix_dataset_versions_dataset_id", "dataset_versions", ["dataset_id"])
    op.create_index(
        "ix_dataset_versions_content_sha256", "dataset_versions", ["content_sha256"]
    )


def downgrade() -> None:
    op.drop_index("ix_dataset_versions_content_sha256", table_name="dataset_versions")
    op.drop_index("ix_dataset_versions_dataset_id", table_name="dataset_versions")
    op.drop_table("dataset_versions")
    op.drop_index("ix_index_versions_status", table_name="index_versions")
    op.drop_index("ix_index_versions_kb_id", table_name="index_versions")
    op.drop_table("index_versions")
    op.drop_index("ix_evidence_packs_created_at", table_name="evidence_packs")
    op.drop_index("ix_evidence_packs_release_id", table_name="evidence_packs")
    op.drop_table("evidence_packs")
    op.drop_index("ix_observability_outbox_delivered_at", table_name="observability_outbox")
    op.drop_index("ix_observability_outbox_kind", table_name="observability_outbox")
    op.drop_table("observability_outbox")
    op.drop_index("ix_experiment_runs_created_at", table_name="experiment_runs")
    op.drop_table("experiment_runs")
    op.drop_index("ix_chat_messages_session_id", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_chat_sessions_session_type", table_name="chat_sessions")
    op.drop_table("chat_sessions")
    op.drop_index("ix_bad_cases_status", table_name="bad_cases")
    op.drop_table("bad_cases")
    op.drop_index("ix_vector_records_file_id", table_name="vector_records")
    op.drop_table("vector_records")
    op.drop_index("ix_ingest_logs_job_id", table_name="ingest_logs")
    op.drop_table("ingest_logs")
    op.drop_index("ix_ingestion_jobs_status", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_file_id", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_kb_id", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_table("knowledge_bases")
    op.drop_index("ix_table_facts_company", table_name="table_facts")
    op.drop_index("ix_table_facts_file_id", table_name="table_facts")
    op.drop_index("ix_table_facts_kb_id", table_name="table_facts")
    op.drop_table("table_facts")
    op.drop_table("pending_reviews")
    op.drop_table("approved_mappings")
