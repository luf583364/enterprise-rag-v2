"""add canonical departments and user department memberships

Revision ID: 20260819_0027
Revises: 20260816_0026
Create Date: 2026-08-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260819_0027"
down_revision: str | None = "20260816_0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEPARTMENTS = "departments"
_MEMBERSHIPS = "user_department_memberships"
_ACTIVE_PRIMARY_INDEX = "uq_user_department_memberships_active_primary"


def upgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    if _DEPARTMENTS not in existing_tables:
        op.create_table(
            _DEPARTMENTS,
            sa.Column("department_id", sa.String(length=64), nullable=False),
            sa.Column("department_code", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=128), nullable=False),
            sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
            sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=False),
            sa.Column("updated_by", sa.String(length=64), nullable=False),
            sa.CheckConstraint(
                "status IN ('ACTIVE', 'INACTIVE')",
                name="ck_departments_status",
            ),
            sa.CheckConstraint("revision >= 0", name="ck_departments_revision"),
            sa.CheckConstraint(
                "department_code = lower(trim(department_code)) AND length(department_code) > 0",
                name="ck_departments_normalized_code",
            ),
            sa.CheckConstraint(
                "length(trim(display_name)) > 0",
                name="ck_departments_display_name",
            ),
            sa.PrimaryKeyConstraint("department_id"),
            sa.UniqueConstraint(
                "department_code",
                name="uq_departments_department_code",
            ),
        )
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    if _MEMBERSHIPS not in existing_tables:
        op.create_table(
            _MEMBERSHIPS,
            sa.Column("membership_id", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("department_id", sa.String(length=64), nullable=False),
            sa.Column("is_primary", sa.Boolean(), server_default="0", nullable=False),
            sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
            sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=False),
            sa.Column("updated_by", sa.String(length=64), nullable=False),
            sa.CheckConstraint(
                "status IN ('ACTIVE', 'INACTIVE')",
                name="ck_user_department_memberships_status",
            ),
            sa.CheckConstraint(
                "revision >= 0",
                name="ck_user_department_memberships_revision",
            ),
            sa.ForeignKeyConstraint(
                ["department_id"],
                ["departments.department_id"],
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["users.user_id"],
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("membership_id"),
            sa.UniqueConstraint(
                "user_id",
                "department_id",
                name="uq_user_department_memberships_user_department",
            ),
        )
        op.create_index(
            "ix_user_department_memberships_user_id",
            _MEMBERSHIPS,
            ["user_id"],
        )
        op.create_index(
            "ix_user_department_memberships_department_id",
            _MEMBERSHIPS,
            ["department_id"],
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(_MEMBERSHIPS)}
    if _ACTIVE_PRIMARY_INDEX not in indexes:
        op.create_index(
            _ACTIVE_PRIMARY_INDEX,
            _MEMBERSHIPS,
            ["user_id"],
            unique=True,
            sqlite_where=sa.text("is_primary = 1 AND status = 'ACTIVE'"),
        )


def downgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    if _MEMBERSHIPS in existing_tables:
        op.drop_table(_MEMBERSHIPS)
    if _DEPARTMENTS in existing_tables:
        op.drop_table(_DEPARTMENTS)
