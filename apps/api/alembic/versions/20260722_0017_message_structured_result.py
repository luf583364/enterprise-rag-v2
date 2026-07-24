"""persist versioned structured message results

Revision ID: 20260722_0017
Revises: 20260721_0016
Create Date: 2026-07-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260722_0017"
down_revision: str | None = "20260721_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "chat_messages" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    if "structured_result_json" not in columns:
        op.add_column(
            "chat_messages",
            sa.Column("structured_result_json", sa.JSON(), nullable=True),
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "chat_messages" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("chat_messages")}
    if "structured_result_json" in columns:
        with op.batch_alter_table("chat_messages") as batch_op:
            batch_op.drop_column("structured_result_json")
