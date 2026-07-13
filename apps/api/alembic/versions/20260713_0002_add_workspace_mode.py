"""add workspace mode to persisted chat sessions and messages

Revision ID: 20260713_0002
Revises: 20260706_0001
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260713_0002"
down_revision = "20260706_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _add_workspace_mode_if_present("chat_sessions")
    _add_workspace_mode_if_present("chat_messages")


def downgrade() -> None:
    _drop_workspace_mode_if_present("chat_messages")
    _drop_workspace_mode_if_present("chat_sessions")


def _add_workspace_mode_if_present(table_name: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return
    if any(column["name"] == "workspace_mode" for column in inspector.get_columns(table_name)):
        return
    op.add_column(
        table_name,
        sa.Column("workspace_mode", sa.String(16), nullable=False, server_default="knowledge"),
    )


def _drop_workspace_mode_if_present(table_name: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return
    if not any(column["name"] == "workspace_mode" for column in inspector.get_columns(table_name)):
        return
    op.drop_column(table_name, "workspace_mode")
