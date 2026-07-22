"""add encrypted restricted replay snapshots

Revision ID: 20260720_0015
Revises: 20260720_0014
Create Date: 2026-07-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260720_0015"
down_revision: str | None = "20260720_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "restricted_replay_snapshots" not in tables:
        op.create_table(
            "restricted_replay_snapshots",
            sa.Column("snapshot_ref", sa.String(length=80), nullable=False),
            sa.Column("request_id", sa.String(length=64), nullable=False),
            sa.Column("trace_id", sa.String(length=64), nullable=False),
            sa.Column("actor_id", sa.String(length=64), nullable=False),
            sa.Column("workspace_id", sa.String(length=64), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False),
            sa.Column("classification", sa.String(length=24), nullable=False),
            sa.Column("key_version", sa.String(length=32), nullable=False),
            sa.Column("content_hash", sa.String(length=80), nullable=False),
            sa.Column("nonce", sa.LargeBinary(), nullable=False),
            sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
            sa.Column("release_id", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.Column("expires_at", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("snapshot_ref"),
        )
        for name in (
            "request_id",
            "trace_id",
            "actor_id",
            "workspace_id",
            "release_id",
            "created_at",
            "expires_at",
        ):
            op.create_index(
                f"ix_restricted_replay_snapshots_{name}",
                "restricted_replay_snapshots",
                [name],
                unique=False,
            )
    if "restricted_replay_access_audit" not in tables:
        op.create_table(
            "restricted_replay_access_audit",
            sa.Column("audit_id", sa.String(length=80), nullable=False),
            sa.Column("snapshot_ref", sa.String(length=80), nullable=False),
            sa.Column("actor_id", sa.String(length=64), nullable=False),
            sa.Column("purpose", sa.String(length=40), nullable=False),
            sa.Column("outcome", sa.String(length=16), nullable=False),
            sa.Column("reason_code", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("audit_id"),
        )
        for name in ("snapshot_ref", "actor_id", "purpose", "outcome", "created_at"):
            op.create_index(
                f"ix_restricted_replay_access_audit_{name}",
                "restricted_replay_access_audit",
                [name],
                unique=False,
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "restricted_replay_access_audit" in tables:
        op.drop_table("restricted_replay_access_audit")
    if "restricted_replay_snapshots" in tables:
        op.drop_table("restricted_replay_snapshots")
