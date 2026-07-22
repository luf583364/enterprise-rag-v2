"""add owned session messages, revisions, and idempotency

Revision ID: 20260720_0013
Revises: 20260717_0012
Create Date: 2026-07-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260720_0013"
down_revision: str | None = "20260717_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "chat_sessions" in tables:
        _upgrade_sessions(inspector)
    if "chat_messages" in tables:
        _upgrade_messages(sa.inspect(op.get_bind()))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "chat_messages" in tables:
        _downgrade_messages(inspector)
    inspector = sa.inspect(op.get_bind())
    if "chat_sessions" in tables:
        _downgrade_sessions(inspector)


def _upgrade_sessions(inspector) -> None:
    columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
    if "owner_actor_id" not in columns:
        op.add_column(
            "chat_sessions",
            sa.Column("owner_actor_id", sa.String(length=64), nullable=True),
        )
    if "message_revision" not in columns:
        op.add_column(
            "chat_sessions",
            sa.Column(
                "message_revision",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("chat_sessions")}
    if "ix_chat_sessions_owner_actor_id" not in indexes:
        op.create_index(
            "ix_chat_sessions_owner_actor_id",
            "chat_sessions",
            ["owner_actor_id"],
            unique=False,
        )


def _upgrade_messages(inspector) -> None:
    columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    additions = (
        ("ordinal", sa.Column("ordinal", sa.Integer(), nullable=True)),
        (
            "idempotency_key",
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        ),
        ("actor_id", sa.Column("actor_id", sa.String(length=64), nullable=True)),
    )
    for name, column in additions:
        if name not in columns:
            op.add_column("chat_messages", column)

    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("chat_messages")}
    if "uq_chat_messages_session_ordinal" not in indexes:
        op.create_index(
            "uq_chat_messages_session_ordinal",
            "chat_messages",
            ["session_id", "ordinal"],
            unique=True,
        )
    if "uq_chat_messages_session_idempotency" not in indexes:
        op.create_index(
            "uq_chat_messages_session_idempotency",
            "chat_messages",
            ["session_id", "idempotency_key"],
            unique=True,
        )


def _downgrade_messages(inspector) -> None:
    indexes = {index["name"] for index in inspector.get_indexes("chat_messages")}
    for name in (
        "uq_chat_messages_session_idempotency",
        "uq_chat_messages_session_ordinal",
    ):
        if name in indexes:
            op.drop_index(name, table_name="chat_messages")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_messages")}
    for name in ("actor_id", "idempotency_key", "ordinal"):
        if name in columns:
            op.drop_column("chat_messages", name)


def _downgrade_sessions(inspector) -> None:
    indexes = {index["name"] for index in inspector.get_indexes("chat_sessions")}
    if "ix_chat_sessions_owner_actor_id" in indexes:
        op.drop_index("ix_chat_sessions_owner_actor_id", table_name="chat_sessions")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_sessions")}
    if "message_revision" in columns:
        op.drop_column("chat_sessions", "message_revision")
    if "owner_actor_id" in columns:
        op.drop_column("chat_sessions", "owner_actor_id")
