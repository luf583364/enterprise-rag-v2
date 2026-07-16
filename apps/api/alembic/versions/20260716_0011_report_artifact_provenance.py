"""add report artifact render provenance

Revision ID: 20260716_0011
Revises: 20260715_0010
Create Date: 2026-07-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260716_0011"
down_revision: str | None = "20260715_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = {
    "snapshot_content_hash": sa.Column(
        "snapshot_content_hash", sa.String(length=64), nullable=True
    ),
    "render_input_hash": sa.Column("render_input_hash", sa.String(length=64), nullable=True),
    "template_id": sa.Column("template_id", sa.String(length=64), nullable=True),
    "template_version": sa.Column("template_version", sa.String(length=32), nullable=True),
    "renderer_version": sa.Column("renderer_version", sa.String(length=32), nullable=True),
    "artifact_sha256": sa.Column("artifact_sha256", sa.String(length=64), nullable=True),
    "media_type": sa.Column("media_type", sa.String(length=128), nullable=True),
    "byte_size": sa.Column("byte_size", sa.Integer(), nullable=True),
    "artifact_rendered_at": sa.Column("artifact_rendered_at", sa.String(length=64), nullable=True),
    "artifact_requested_by": sa.Column(
        "artifact_requested_by", sa.String(length=128), nullable=True
    ),
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    for name, column in _COLUMNS.items():
        if name not in existing:
            op.add_column("report_export_artifacts", column)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "report_export_artifacts" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("report_export_artifacts")}
    for name in reversed(tuple(_COLUMNS)):
        if name in existing:
            op.drop_column("report_export_artifacts", name)
