"""Owner-approved cloud answering for built-in knowledge readers.

Revision ID: 20261022_0057
Revises: 20261019_0056

This grants model invocation, never resource access or permission to export sources.
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "20261022_0057"
down_revision = "20261019_0056"
branch_labels = depends_on = None

_ACTOR = "migration:20261022_0057"
_CAPABILITY = "network.external_model.use"
_ROLES = ("builtin:viewer", "builtin:analyst")


def upgrade() -> None:
    bind = op.get_bind()
    for role_id in _ROLES:
        role = bind.execute(
            sa.text("SELECT role_key, role_type FROM roles WHERE role_id=:role_id"),
            {"role_id": role_id},
        ).one_or_none()
        if role != (role_id.removeprefix("builtin:"), "BUILTIN"):
            raise RuntimeError("expected built-in knowledge reader role before 0057")
    for role_id in _ROLES:
        existing = bind.execute(
            sa.text(
                "SELECT 1 FROM role_capabilities WHERE role_id=:role_id AND capability_key=:key"
            ),
            {"role_id": role_id, "key": _CAPABILITY},
        ).first()
        if existing is None:
            bind.execute(
                sa.text(
                    "INSERT INTO role_capabilities "
                    "(role_id, capability_key, assigned_at, assigned_by, reason) "
                    "VALUES (:role_id, :key, :now, :actor, :reason)"
                ),
                {
                    "role_id": role_id,
                    "key": _CAPABILITY,
                    "now": datetime.now(UTC),
                    "actor": _ACTOR,
                    "reason": "负责人确认只读知识查询允许使用现有云端模型；保留资源与外发检查",
                },
            )
            _touch_role(bind, role_id)
    _invalidate_authorization(bind, "Knowledge reader cloud model use approved")


def downgrade() -> None:
    bind = op.get_bind()
    for role_id in _ROLES:
        removed = bind.execute(
            sa.text(
                "DELETE FROM role_capabilities WHERE role_id=:role_id "
                "AND capability_key=:key AND assigned_by=:actor"
            ),
            {"role_id": role_id, "key": _CAPABILITY, "actor": _ACTOR},
        )
        if removed.rowcount:
            _touch_role(bind, role_id)
    _invalidate_authorization(bind, "Knowledge reader cloud model use rolled back")


def _touch_role(bind, role_id: str) -> None:
    bind.execute(
        sa.text(
            "UPDATE roles SET version=version+1, updated_at=:now, updated_by=:actor "
            "WHERE role_id=:role_id"
        ),
        {"role_id": role_id, "now": datetime.now(UTC), "actor": _ACTOR},
    )


def _invalidate_authorization(bind, reason: str) -> None:
    changed = bind.execute(
        sa.text(
            "UPDATE authorization_state SET revision=revision+1, updated_at=:now, "
            "updated_by=:actor, reason=:reason WHERE state_id=1"
        ),
        {"now": datetime.now(UTC), "actor": _ACTOR, "reason": reason},
    )
    if changed.rowcount != 1:
        raise RuntimeError("authorization state singleton is missing before 0057")
