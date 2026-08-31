"""Make knowledge-base ownership part of vector-record identity.

Revision ID: 20260828_0034
Revises: 20260826_0033
Create Date: 2026-08-28

The vector backend may remain physically shared, but two knowledge bases must
never share a mutable record identity. Existing rows are backfilled from their
provider-neutral ``metadata_json.kb_id`` value; legacy rows without one receive
the empty compatibility scope and are therefore never returned by a scoped KB
query.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0034"
down_revision: str | None = "20260826_0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "vector_records"
_STAGING = "vector_records_kb_scoped"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _TABLE not in tables:
        _create_scoped_table(_TABLE)
        _create_scoped_indexes()
        return

    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns(_TABLE)}
    if "kb_id" in columns:
        _assert_scoped_schema(inspector)
        return

    required = {
        "collection",
        "record_id",
        "file_id",
        "text",
        "metadata_json",
        "embedding_json",
    }
    if required - columns:
        raise RuntimeError("unexpected vector_records schema; refusing unsafe migration")

    _create_scoped_table(_STAGING)
    old = sa.Table(_TABLE, sa.MetaData(), autoload_with=bind)
    target = sa.Table(_STAGING, sa.MetaData(), autoload_with=bind)
    payload: list[dict[str, object]] = []
    for row in bind.execute(sa.select(old)).mappings():
        metadata = _metadata(row.get("metadata_json"))
        kb_id = _normalized_kb_id(metadata.get("kb_id"))
        payload.append(
            {
                "collection": row["collection"],
                "kb_id": kb_id,
                "record_id": row["record_id"],
                "file_id": row.get("file_id"),
                "text": row["text"],
                "metadata_json": metadata,
                "embedding_json": row.get("embedding_json"),
            }
        )
    for start in range(0, len(payload), 500):
        bind.execute(target.insert(), payload[start : start + 500])

    for index in sa.inspect(bind).get_indexes(_TABLE):
        if index.get("name"):
            op.drop_index(str(index["name"]), table_name=_TABLE)
    op.drop_table(_TABLE)
    op.rename_table(_STAGING, _TABLE)
    _create_scoped_indexes()


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    columns = {item["name"] for item in inspector.get_columns(_TABLE)}
    if "kb_id" not in columns:
        return

    source = sa.Table(_TABLE, sa.MetaData(), autoload_with=bind)
    duplicate = bind.execute(
        sa.select(source.c.collection, source.c.record_id, sa.func.count())
        .group_by(source.c.collection, source.c.record_id)
        .having(sa.func.count() > 1)
        .limit(1)
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "cannot downgrade vector KB isolation: record identities now overlap across KBs"
        )

    op.create_table(
        _STAGING,
        sa.Column("collection", sa.String(length=128), nullable=False),
        sa.Column("record_id", sa.String(length=256), nullable=False),
        sa.Column("file_id", sa.String(length=64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("embedding_json", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("collection", "record_id"),
    )
    target = sa.Table(_STAGING, sa.MetaData(), autoload_with=bind)
    rows = [
        {
            "collection": row["collection"],
            "record_id": row["record_id"],
            "file_id": row.get("file_id"),
            "text": row["text"],
            "metadata_json": row["metadata_json"],
            "embedding_json": row.get("embedding_json"),
        }
        for row in bind.execute(sa.select(source)).mappings()
    ]
    for start in range(0, len(rows), 500):
        bind.execute(target.insert(), rows[start : start + 500])

    for index in sa.inspect(bind).get_indexes(_TABLE):
        if index.get("name"):
            op.drop_index(str(index["name"]), table_name=_TABLE)
    op.drop_table(_TABLE)
    op.rename_table(_STAGING, _TABLE)
    op.create_index("ix_vector_records_file_id", _TABLE, ["file_id"])


def _create_scoped_table(name: str) -> None:
    op.create_table(
        name,
        sa.Column("collection", sa.String(length=128), nullable=False),
        sa.Column("kb_id", sa.String(length=64), nullable=False),
        sa.Column("record_id", sa.String(length=256), nullable=False),
        sa.Column("file_id", sa.String(length=64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("embedding_json", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("collection", "kb_id", "record_id"),
    )


def _create_scoped_indexes() -> None:
    op.create_index("ix_vector_records_file_id", _TABLE, ["file_id"])
    op.create_index("ix_vector_records_kb_id", _TABLE, ["kb_id"])
    op.create_index(
        "ix_vector_records_collection_kb_file",
        _TABLE,
        ["collection", "kb_id", "file_id"],
    )


def _assert_scoped_schema(inspector: sa.Inspector) -> None:
    primary_key = tuple(inspector.get_pk_constraint(_TABLE).get("constrained_columns") or ())
    if primary_key != ("collection", "kb_id", "record_id"):
        raise RuntimeError("vector_records kb_id exists without the required composite identity")


def _metadata(value: object) -> dict[str, object]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        parsed = json.loads(value)
        if isinstance(parsed, Mapping):
            return dict(parsed)
    raise RuntimeError("vector record metadata is not a JSON object")


def _normalized_kb_id(value: object) -> str:
    kb_id = str(value).strip() if value is not None else ""
    if len(kb_id) > 64:
        raise RuntimeError("vector record kb_id exceeds the storage contract")
    return kb_id
