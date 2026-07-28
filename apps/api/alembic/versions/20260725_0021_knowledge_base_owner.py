"""bind each newly created knowledge base to its creator

Revision ID: 20260725_0021
Revises: 20260725_0020
Create Date: 2026-07-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260725_0021"
down_revision: str | None = "20260725_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "knowledge_bases" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("knowledge_bases")}
    if "owner_actor_id" not in columns:
        op.add_column(
            "knowledge_bases",
            sa.Column("owner_actor_id", sa.String(length=64), nullable=True),
        )
    if "owner_display_name" not in columns:
        op.add_column(
            "knowledge_bases",
            sa.Column("owner_display_name", sa.String(length=256), nullable=True),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("knowledge_bases")}
    if "ix_knowledge_bases_owner_actor_id" not in indexes:
        op.create_index(
            "ix_knowledge_bases_owner_actor_id",
            "knowledge_bases",
            ["owner_actor_id"],
            unique=False,
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "knowledge_bases" not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes("knowledge_bases")}
    if "ix_knowledge_bases_owner_actor_id" in indexes:
        op.drop_index("ix_knowledge_bases_owner_actor_id", table_name="knowledge_bases")
    columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("knowledge_bases")
    }
    if "owner_display_name" in columns:
        op.drop_column("knowledge_bases", "owner_display_name")
    if "owner_actor_id" in columns:
        op.drop_column("knowledge_bases", "owner_actor_id")
