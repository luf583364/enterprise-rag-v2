"""Add durable async chat attachment jobs.

Revision ID: 20260908_0036
Revises: 20260831_0035
Create Date: 2026-09-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260908_0036"
down_revision: str | None = "20260831_0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_attachment_jobs",
        sa.Column("job_id", sa.String(64), primary_key=True),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("client_correlation_id", sa.String(96), nullable=False),
        sa.Column("file_name", sa.String(512), nullable=False),
        sa.Column("content_type", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("attachment_ref", sa.String(64), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
        sa.Column("deadline_at", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.String(64), nullable=False),
        sa.Column("worker_lease_expires_at", sa.String(64), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed')",
            name="ck_chat_attachment_jobs_status",
        ),
        sa.CheckConstraint(
            "stage IN ('queued', 'validating', 'parsing', 'persisting', 'ready', 'failed')",
            name="ck_chat_attachment_jobs_stage",
        ),
        sa.CheckConstraint(
            "progress >= 0 AND progress <= 100", name="ck_chat_attachment_jobs_progress"
        ),
        sa.CheckConstraint("size_bytes >= 0", name="ck_chat_attachment_jobs_size"),
        sa.CheckConstraint("length(content_sha256) = 64", name="ck_chat_attachment_jobs_sha256"),
        sa.CheckConstraint("revision >= 0", name="ck_chat_attachment_jobs_revision"),
        sa.CheckConstraint(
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
        sa.ForeignKeyConstraint(["session_id"], ["chat_sessions.session_id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "actor_id",
            "session_id",
            "client_correlation_id",
            name="uq_chat_attachment_jobs_owner_correlation",
        ),
    )
    for column in (
        "actor_id",
        "session_id",
        "status",
        "deadline_at",
        "expires_at",
        "worker_lease_expires_at",
    ):
        op.create_index(f"ix_chat_attachment_jobs_{column}", "chat_attachment_jobs", [column])

    op.create_table(
        "chat_attachment_job_events",
        sa.Column("event_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("from_status", sa.String(16), nullable=True),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("occurred_at", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["chat_attachment_jobs.job_id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_chat_attachment_job_events_job_id", "chat_attachment_job_events", ["job_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_chat_attachment_job_events_job_id", table_name="chat_attachment_job_events")
    op.drop_table("chat_attachment_job_events")
    for column in reversed(
        (
            "actor_id",
            "session_id",
            "status",
            "deadline_at",
            "expires_at",
            "worker_lease_expires_at",
        )
    ):
        op.drop_index(f"ix_chat_attachment_jobs_{column}", table_name="chat_attachment_jobs")
    op.drop_table("chat_attachment_jobs")
