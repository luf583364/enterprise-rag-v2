"""add durable server-memory turn state

Revision ID: 20260720_0014
Revises: 20260720_0013
Create Date: 2026-07-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260720_0014"
down_revision: str | None = "20260720_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "chat_sessions" in tables:
        columns = {item["name"] for item in inspector.get_columns("chat_sessions")}
        if "active_correlation_id" not in columns:
            op.add_column(
                "chat_sessions",
                sa.Column("active_correlation_id", sa.String(length=96), nullable=True),
            )
        if "active_started_at" not in columns:
            op.add_column(
                "chat_sessions",
                sa.Column("active_started_at", sa.String(length=64), nullable=True),
            )
    if "chat_messages" in tables:
        columns = {item["name"] for item in inspector.get_columns("chat_messages")}
        if "delivery_status" not in columns:
            op.add_column(
                "chat_messages",
                sa.Column("delivery_status", sa.String(length=16), nullable=True),
            )
        if "error_code" not in columns:
            op.add_column(
                "chat_messages",
                sa.Column("error_code", sa.String(length=64), nullable=True),
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "chat_messages" in tables:
        columns = {item["name"] for item in inspector.get_columns("chat_messages")}
        for name in ("error_code", "delivery_status"):
            if name in columns:
                op.drop_column("chat_messages", name)
    if "chat_sessions" in tables:
        columns = {item["name"] for item in inspector.get_columns("chat_sessions")}
        for name in ("active_started_at", "active_correlation_id"):
            if name in columns:
                op.drop_column("chat_sessions", name)
