"""add database-backed users and authentication sessions

Revision ID: 20260715_0007
Revises: 20260715_0006
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0007"
down_revision: str | None = "20260715_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=128), nullable=False),
            sa.Column("email", sa.String(length=254), nullable=True),
            sa.Column("department", sa.String(length=128), nullable=True),
            sa.Column("role", sa.String(length=32), nullable=False),
            sa.Column("password_hash", sa.String(length=512), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "must_change_password", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_by", sa.String(length=36), nullable=True),
            sa.PrimaryKeyConstraint("user_id"),
            sa.UniqueConstraint("username", name="uq_users_username"),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=False)
        op.create_index("ix_users_role", "users", ["role"], unique=False)
        op.create_index("ix_users_is_active", "users", ["is_active"], unique=False)
    if "auth_sessions" not in tables:
        op.create_table(
            "auth_sessions",
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.user_id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("session_id"),
            sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        )
        op.create_index(
            "ix_auth_sessions_token_hash", "auth_sessions", ["token_hash"], unique=False
        )
        op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"], unique=False)
        op.create_index(
            "ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"], unique=False
        )
        op.create_index(
            "ix_auth_sessions_revoked_at", "auth_sessions", ["revoked_at"], unique=False
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "auth_sessions" in tables:
        op.drop_table("auth_sessions")
    if "users" in tables:
        op.drop_table("users")
