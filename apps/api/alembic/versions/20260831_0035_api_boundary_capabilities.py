"""Add explicit API-boundary capabilities to built-in roles.

Revision ID: 20260831_0035
Revises: 20260828_0034
Create Date: 2026-08-31

This is a data-only authorization migration.  Capabilities remain
code-authoritative; the persisted role bindings are updated so existing
databases enforce the same catalog as fresh ``create_all`` databases.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "20260831_0035"
down_revision: str | None = "20260828_0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ASSIGNED_AT = datetime(2026, 8, 31, tzinfo=UTC)
_MIGRATION_ACTOR = "migration:20260831_0035"
_BINDINGS = (
    ("builtin:admin", "business.analytics.execute"),
    ("builtin:admin", "system.badcase.read"),
    ("builtin:analyst", "business.analytics.execute"),
)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {"roles", "role_capabilities", "authorization_state"}
    missing = sorted(required - tables)
    if missing:
        raise RuntimeError("formal RBAC tables are required before 0035: " + ", ".join(missing))

    existing_roles = set(
        bind.execute(
            sa.text(
                "SELECT role_id FROM roles WHERE role_id IN ('builtin:admin', 'builtin:analyst')"
            )
        ).scalars()
    )
    if existing_roles != {"builtin:admin", "builtin:analyst"}:
        raise RuntimeError("builtin admin and analyst roles are required before 0035")

    for role_id, capability_key in _BINDINGS:
        exists = bind.execute(
            sa.text(
                "SELECT 1 FROM role_capabilities "
                "WHERE role_id = :role_id AND capability_key = :capability_key"
            ),
            {"role_id": role_id, "capability_key": capability_key},
        ).first()
        if exists is None:
            bind.execute(
                sa.text(
                    "INSERT INTO role_capabilities "
                    "(role_id, capability_key, assigned_at, assigned_by, reason) "
                    "VALUES (:role_id, :capability_key, :assigned_at, :assigned_by, :reason)"
                ),
                {
                    "role_id": role_id,
                    "capability_key": capability_key,
                    "assigned_at": _ASSIGNED_AT,
                    "assigned_by": _MIGRATION_ACTOR,
                    "reason": "Explicit API boundary authorization capability",
                },
            )

    _increment_authorization_revision(bind, reason="API boundary capabilities added")


def downgrade() -> None:
    bind = op.get_bind()
    for role_id, capability_key in _BINDINGS:
        bind.execute(
            sa.text(
                "DELETE FROM role_capabilities "
                "WHERE role_id = :role_id AND capability_key = :capability_key "
                "AND assigned_by = :assigned_by"
            ),
            {
                "role_id": role_id,
                "capability_key": capability_key,
                "assigned_by": _MIGRATION_ACTOR,
            },
        )
    _increment_authorization_revision(bind, reason="API boundary capabilities rolled back")


def _increment_authorization_revision(bind: sa.Connection, *, reason: str) -> None:
    result = bind.execute(
        sa.text(
            "UPDATE authorization_state SET revision = revision + 1, "
            "updated_at = :updated_at, updated_by = :updated_by, reason = :reason "
            "WHERE state_id = 1"
        ),
        {
            "updated_at": _ASSIGNED_AT,
            "updated_by": _MIGRATION_ACTOR,
            "reason": reason,
        },
    )
    if result.rowcount != 1:
        raise RuntimeError("authorization state singleton is missing before 0035")
