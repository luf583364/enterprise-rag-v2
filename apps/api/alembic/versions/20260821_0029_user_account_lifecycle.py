"""add governed user account lifecycle

Revision ID: 20260821_0029
Revises: 20260819_0028
Create Date: 2026-08-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260821_0029"
down_revision: str | None = "20260819_0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USERS = "users"
_ACTIVITY = "user_activity_log"
_STATUS_INDEX = "ix_users_status"
_ACTOR_INDEX = "ix_user_activity_log_actor_user_id"
_CONSISTENCY_CHECK = "ck_users_status_active_consistency"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if _USERS not in tables or _ACTIVITY not in tables:
        raise RuntimeError("users and user_activity_log must exist before 0029")

    user_columns = {column["name"] for column in inspector.get_columns(_USERS)}
    if "status" not in user_columns:
        op.add_column(
            _USERS,
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default=sa.text("'ACTIVE'"),
            ),
        )
    if "status_changed_at" not in user_columns:
        op.add_column(
            _USERS,
            sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "status_changed_by" not in user_columns:
        op.add_column(
            _USERS,
            sa.Column("status_changed_by", sa.String(length=36), nullable=True),
        )

    op.execute(
        sa.text(
            "UPDATE users SET "
            "status = CASE WHEN is_active = 1 THEN 'ACTIVE' ELSE 'DISABLED' END, "
            "status_changed_at = COALESCE(status_changed_at, updated_at), "
            "status_changed_by = COALESCE(status_changed_by, created_by)"
        )
    )

    inspector = sa.inspect(bind)
    checks = {item["name"] for item in inspector.get_check_constraints(_USERS)}
    with op.batch_alter_table(_USERS) as batch:
        batch.alter_column(
            "status_changed_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        )
        if _CONSISTENCY_CHECK not in checks:
            batch.create_check_constraint(
                _CONSISTENCY_CHECK,
                "(status = 'ACTIVE' AND is_active = 1) OR "
                "(status IN ('DISABLED', 'ARCHIVED') AND is_active = 0)",
            )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_USERS)}
    if _STATUS_INDEX not in indexes:
        op.create_index(_STATUS_INDEX, _USERS, ["status"])

    activity_columns = {column["name"] for column in sa.inspect(bind).get_columns(_ACTIVITY)}
    additions = (
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("previous_status", sa.String(length=16), nullable=True),
        sa.Column("new_status", sa.String(length=16), nullable=True),
        sa.Column("reason", sa.String(length=256), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    for column in additions:
        if column.name not in activity_columns:
            op.add_column(_ACTIVITY, column)
    activity_indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_ACTIVITY)}
    if _ACTOR_INDEX not in activity_indexes:
        op.create_index(_ACTOR_INDEX, _ACTIVITY, ["actor_user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _ACTIVITY in tables:
        activity_indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_ACTIVITY)}
        if _ACTOR_INDEX in activity_indexes:
            op.drop_index(_ACTOR_INDEX, table_name=_ACTIVITY)
        activity_columns = {column["name"] for column in sa.inspect(bind).get_columns(_ACTIVITY)}
        with op.batch_alter_table(_ACTIVITY) as batch:
            for name in (
                "metadata_json",
                "reason",
                "new_status",
                "previous_status",
                "actor_user_id",
            ):
                if name in activity_columns:
                    batch.drop_column(name)

    if _USERS in tables:
        user_indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_USERS)}
        if _STATUS_INDEX in user_indexes:
            op.drop_index(_STATUS_INDEX, table_name=_USERS)
        checks = {item["name"] for item in sa.inspect(bind).get_check_constraints(_USERS)}
        user_columns = {column["name"] for column in sa.inspect(bind).get_columns(_USERS)}
        with op.batch_alter_table(_USERS) as batch:
            if _CONSISTENCY_CHECK in checks:
                batch.drop_constraint(_CONSISTENCY_CHECK, type_="check")
            for name in ("status_changed_by", "status_changed_at", "status"):
                if name in user_columns:
                    batch.drop_column(name)
