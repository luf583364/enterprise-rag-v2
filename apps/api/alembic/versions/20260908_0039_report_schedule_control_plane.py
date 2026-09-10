"""Add the governed report scheduling control plane.

Revision ID: 20260908_0039
Revises: 20260908_0038
Create Date: 2026-09-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260908_0039"
down_revision = "20260908_0038"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_definition_revisions",
        sa.Column("definition_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("report_family_id", sa.String(length=64), nullable=False),
        sa.Column("template_id", sa.String(length=256), nullable=False),
        sa.Column("template_revision", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("definition_id", "revision", name="pk_report_definition_revisions"),
        sa.CheckConstraint("revision >= 1", name="ck_report_definition_revision"),
    )
    op.create_index(
        "ix_report_definition_org_status",
        "report_definition_revisions",
        ["organization_id", "status"],
    )

    op.create_table(
        "report_recipient_revisions",
        sa.Column("recipient_revision_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint(
            "recipient_revision_id", "revision", name="pk_report_recipient_revisions"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_report_recipient_revision"),
    )

    op.create_table(
        "report_schedule_revisions",
        sa.Column("schedule_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("owner_actor_id", sa.String(length=256), nullable=False),
        sa.Column("definition_id", sa.String(length=256), nullable=False),
        sa.Column("definition_revision", sa.Integer(), nullable=False),
        sa.Column("recipient_revision_id", sa.String(length=256), nullable=False),
        sa.Column("recipient_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("schedule_id", "revision", name="pk_report_schedule_revisions"),
        sa.CheckConstraint("revision >= 1", name="ck_report_schedule_revision"),
    )
    op.create_index(
        "uq_report_schedule_current",
        "report_schedule_revisions",
        ["schedule_id"],
        unique=True,
        sqlite_where=sa.text("is_current = 1"),
    )
    op.create_index(
        "ix_report_schedule_due_scope",
        "report_schedule_revisions",
        ["organization_id", "status", "owner_actor_id"],
    )

    op.create_table(
        "report_runs",
        sa.Column("run_id", sa.String(length=256), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("schedule_id", sa.String(length=256), nullable=False),
        sa.Column("schedule_revision", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("owner_actor_id", sa.String(length=256), nullable=False),
        sa.Column("nominal_period_start", sa.String(length=64), nullable=False),
        sa.Column("nominal_period_end", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("lease_owner", sa.String(length=256), nullable=True),
        sa.Column("lease_expires_at", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("run_id", name="pk_report_runs"),
        sa.UniqueConstraint(
            "schedule_id",
            "schedule_revision",
            "nominal_period_start",
            "nominal_period_end",
            name="uq_report_run_nominal_period",
        ),
        sa.CheckConstraint("row_version >= 1", name="ck_report_run_row_version"),
        sa.CheckConstraint(
            "(lease_owner IS NULL AND lease_expires_at IS NULL) OR "
            "(lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_report_run_lease",
        ),
    )
    op.create_index(
        "ix_report_run_status_deadline",
        "report_runs",
        ["status", "lease_expires_at"],
    )

    op.create_table(
        "report_delivery_records",
        sa.Column("delivery_record_id", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=256), nullable=False),
        sa.Column("recipient_actor_id", sa.String(length=256), nullable=False),
        sa.Column("recipient_revision", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("queued_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint(
            "delivery_record_id", "revision", name="pk_report_delivery_records"
        ),
        sa.UniqueConstraint(
            "run_id",
            "recipient_actor_id",
            "channel",
            "revision",
            name="uq_report_delivery_recipient_revision",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_report_delivery_revision"),
    )
    op.create_index(
        "ix_report_delivery_recipient_status",
        "report_delivery_records",
        ["recipient_actor_id", "status"],
    )

    op.create_table(
        "report_control_audit_events",
        sa.Column("audit_event_id", sa.String(length=256), nullable=False),
        sa.Column("organization_id", sa.String(length=256), nullable=False),
        sa.Column("actor_id", sa.String(length=256), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=256), nullable=False),
        sa.Column("resource_revision", sa.Integer(), nullable=True),
        sa.Column("reason_code", sa.String(length=128), nullable=False),
        sa.Column("occurred_at", sa.String(length=64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("audit_event_id", name="pk_report_control_audit_events"),
    )
    op.create_index(
        "ix_report_control_audit_resource",
        "report_control_audit_events",
        ["resource_type", "resource_id", "occurred_at"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    tables = (
        "report_definition_revisions",
        "report_recipient_revisions",
        "report_schedule_revisions",
        "report_runs",
        "report_delivery_records",
        "report_control_audit_events",
    )
    nonempty = [
        table for table in tables if connection.scalar(sa.text(f"SELECT count(*) FROM {table}"))
    ]
    if nonempty:
        raise RuntimeError(
            "nonempty report scheduling control plane cannot be downgraded: " + ",".join(nonempty)
        )
    for table in reversed(tables):
        op.drop_table(table)
