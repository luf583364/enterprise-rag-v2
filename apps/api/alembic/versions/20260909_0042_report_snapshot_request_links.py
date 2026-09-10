"""Add durable request-to-ReportSnapshotV4 recovery links.

Revision ID: 20260909_0042
Revises: 20260909_0041
Create Date: 2026-09-09
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "20260909_0042"
down_revision = "20260909_0041"
branch_labels = depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_snapshot_v4_request_links",
        sa.Column("request_id", sa.String(length=256), nullable=False),
        sa.Column("actor_id", sa.String(length=256), nullable=False),
        sa.Column("report_snapshot_id", sa.String(length=256), nullable=False),
        sa.Column("report_snapshot_revision", sa.Integer(), nullable=False),
        sa.Column("report_snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("associated_at", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint(
            "request_id",
            "actor_id",
            name="pk_report_snapshot_v4_request_links",
        ),
        sa.ForeignKeyConstraint(
            ["report_snapshot_id", "report_snapshot_revision"],
            [
                "report_snapshot_v4_records.report_snapshot_id",
                "report_snapshot_v4_records.revision",
            ],
            name="fk_report_snapshot_v4_request_link_snapshot",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_report_snapshot_v4_request_link_snapshot",
        "report_snapshot_v4_request_links",
        ["report_snapshot_id", "report_snapshot_revision"],
    )
    _backfill_existing_requests()


def _backfill_existing_requests() -> None:
    bind = op.get_bind()
    records = sa.table(
        "report_snapshot_v4_records",
        sa.column("report_snapshot_id", sa.String()),
        sa.column("revision", sa.Integer()),
        sa.column("created_by", sa.String()),
        sa.column("created_at", sa.String()),
        sa.column("snapshot_payload_json", sa.JSON()),
        sa.column("content_hash", sa.String()),
    )
    links = sa.table(
        "report_snapshot_v4_request_links",
        sa.column("request_id", sa.String()),
        sa.column("actor_id", sa.String()),
        sa.column("report_snapshot_id", sa.String()),
        sa.column("report_snapshot_revision", sa.Integer()),
        sa.column("report_snapshot_hash", sa.String()),
        sa.column("associated_at", sa.String()),
    )
    latest: dict[tuple[str, str], dict[str, object]] = {}
    for row in bind.execute(sa.select(records)).mappings():
        payload = row["snapshot_payload_json"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        request_ref = payload.get("request_ref") if isinstance(payload, dict) else None
        request_id = request_ref.get("request_id") if isinstance(request_ref, dict) else None
        if not isinstance(request_id, str) or not request_id:
            continue
        key = (request_id, row["created_by"])
        candidate = {
            "request_id": request_id,
            "actor_id": row["created_by"],
            "report_snapshot_id": row["report_snapshot_id"],
            "report_snapshot_revision": row["revision"],
            "report_snapshot_hash": row["content_hash"],
            "associated_at": row["created_at"],
        }
        current = latest.get(key)
        if current is None or (
            candidate["associated_at"],
            candidate["report_snapshot_revision"],
        ) > (current["associated_at"], current["report_snapshot_revision"]):
            latest[key] = candidate
    if latest:
        bind.execute(links.insert(), list(latest.values()))


def downgrade() -> None:
    count = op.get_bind().scalar(sa.text("SELECT count(*) FROM report_snapshot_v4_request_links"))
    if count:
        raise RuntimeError(
            "nonempty ReportSnapshotV4 request links cannot be downgraded: "
            "preserve request recovery mappings"
        )
    op.drop_table("report_snapshot_v4_request_links")
