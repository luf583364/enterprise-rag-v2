"""add phone, position, timezone and language to users

Revision ID: 20260715_0010
Revises: 20260715_0009
Create Date: 2026-07-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260715_0010"
down_revision: str | None = "20260715_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = {
    "phone": sa.Column("phone", sa.String(length=32), nullable=True),
    "position": sa.Column("position", sa.String(length=128), nullable=True),
    "timezone": sa.Column(
        "timezone", sa.String(length=64), nullable=False, server_default="Asia/Shanghai"
    ),
    "language": sa.Column("language", sa.String(length=16), nullable=False, server_default="zh-CN"),
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "users" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("users")}
    for name, column in _COLUMNS.items():
        if name not in existing:
            op.add_column("users", column)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "users" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("users")}
    for name in _COLUMNS:
        if name in existing:
            op.drop_column("users", name)
