"""Extend the single grant authority to database sources and seed super admin.

Revision ID: 20260911_0043
Revises: 20260909_0042

No account is promoted and no business resource grant is created by this revision.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "20260911_0043"
down_revision = "20260909_0042"
branch_labels = depends_on = None

_GRANTS = "knowledge_base_access_grants"
_AUDIT = "resource_grant_audit"
_ACTOR = "migration:20260911_0043"
_ROLE = "builtin:super_admin"
_NOW = datetime(2026, 9, 11, tzinfo=UTC)


def upgrade() -> None:
    bind = op.get_bind()
    triggers = _save_triggers(bind)
    for table, prefix in ((_GRANTS, "kb_access_grants"), (_AUDIT, "resource_grant_audit")):
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.add_column(sa.Column("database_source_id", sa.String(128), nullable=True))
            batch.alter_column("knowledge_base_id", existing_type=sa.String(64), nullable=True)
            batch.drop_constraint(f"ck_{prefix}_resource_type", type_="check")
            batch.create_check_constraint(
                f"ck_{prefix}_resource_type",
                "resource_type IN ('KNOWLEDGE_BASE', 'DATABASE_SOURCE')",
            )
            batch.create_check_constraint(
                "ck_resource_access_grants_exact_resource"
                if table == _GRANTS
                else "ck_resource_grant_audit_exact_resource",
                "(resource_type = 'KNOWLEDGE_BASE' AND knowledge_base_id IS NOT NULL AND database_source_id IS NULL) OR "
                "(resource_type = 'DATABASE_SOURCE' AND knowledge_base_id IS NULL AND database_source_id IS NOT NULL AND length(trim(database_source_id)) > 0)",
            )
            batch.create_index(f"ix_{table}_database_source_id", ["database_source_id"])
            if table == _GRANTS:
                batch.create_unique_constraint(
                    "uq_resource_access_grants_subject_db_capability",
                    ["subject_type", "subject_id", "database_source_id", "capability"],
                )
    for sql in triggers:
        op.execute(sql)
    roles = sa.table(
        "roles",
        *[
            sa.column(name)
            for name in (
                "role_id",
                "role_key",
                "name",
                "description",
                "role_type",
                "status",
                "protected",
                "version",
                "created_at",
                "created_by",
                "updated_at",
                "updated_by",
            )
        ],
    )
    bind.execute(
        roles.insert().values(
            role_id=_ROLE,
            role_key="super_admin",
            name="超级管理员",
            description="显式授予全部知识库与已登记数据库查询，保留所有数据控制",
            role_type="BUILTIN",
            status="ACTIVE",
            protected=True,
            version=1,
            created_at=_NOW,
            created_by=_ACTOR,
            updated_at=_NOW,
            updated_by=_ACTOR,
        )
    )
    bindings = sa.table(
        "role_capabilities",
        *[
            sa.column(name)
            for name in (
                "role_id",
                "capability_key",
                "assigned_at",
                "assigned_by",
                "reason",
            )
        ],
    )
    keys = set(
        bind.execute(
            sa.text("SELECT capability_key FROM role_capabilities WHERE role_id='builtin:admin'")
        ).scalars()
    ) | {"authorization.resource.query_all", "report.schedule.manage", "report.template.manage"}
    bind.execute(
        bindings.insert(),
        [
            dict(
                role_id=_ROLE,
                capability_key=key,
                assigned_at=_NOW,
                assigned_by=_ACTOR,
                reason="Explicit super administrator role; no user assignment",
            )
            for key in sorted(keys)
        ],
    )
    _bump_revision(bind, "Enterprise resource authorization role catalog added")
    if bind.dialect.name == "sqlite" and bind.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("enterprise resource migration foreign key check failed")


def downgrade() -> None:
    bind = op.get_bind()
    has_database_history = any(
        bind.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE resource_type='DATABASE_SOURCE'"))
        for table in (_GRANTS, _AUDIT)
    )
    has_assignments = bind.scalar(
        sa.text("SELECT count(*) FROM user_role_assignments WHERE role_id=:role"), {"role": _ROLE}
    )
    if has_database_history or has_assignments:
        raise RuntimeError(
            "enterprise authorization downgrade would discard grants, audit history, or role assignments"
        )
    triggers = _save_triggers(bind)
    for table, prefix in ((_AUDIT, "resource_grant_audit"), (_GRANTS, "kb_access_grants")):
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.drop_constraint(
                "ck_resource_access_grants_exact_resource"
                if table == _GRANTS
                else "ck_resource_grant_audit_exact_resource",
                type_="check",
            )
            batch.drop_constraint(f"ck_{prefix}_resource_type", type_="check")
            batch.create_check_constraint(
                f"ck_{prefix}_resource_type", "resource_type='KNOWLEDGE_BASE'"
            )
            if table == _GRANTS:
                batch.drop_constraint(
                    "uq_resource_access_grants_subject_db_capability", type_="unique"
                )
            batch.drop_index(f"ix_{table}_database_source_id")
            batch.drop_column("database_source_id")
            batch.alter_column("knowledge_base_id", existing_type=sa.String(64), nullable=False)
    for sql in triggers:
        op.execute(sql)
    bind.execute(sa.text("DELETE FROM role_capabilities WHERE role_id=:role"), {"role": _ROLE})
    bind.execute(sa.text("DELETE FROM roles WHERE role_id=:role"), {"role": _ROLE})
    _bump_revision(bind, "Enterprise resource authorization role catalog rolled back")


def _save_triggers(bind) -> list[str]:
    if bind.dialect.name != "sqlite":
        return []
    rows = list(
        bind.execute(
            sa.text(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
                "AND tbl_name IN ('knowledge_base_access_grants', 'resource_grant_audit')"
            )
        )
    )
    for name, _sql in rows:
        bind.exec_driver_sql('DROP TRIGGER "' + name.replace('"', '""') + '"')
    return [sql for _name, sql in rows]


def _bump_revision(bind, reason: str) -> None:
    result = bind.execute(
        sa.text(
            "UPDATE authorization_state SET revision=revision+1, updated_at=:now, "
            "updated_by=:actor, reason=:reason WHERE state_id=1"
        ),
        {"now": _NOW, "actor": _ACTOR, "reason": reason},
    )
    if result.rowcount != 1:
        raise RuntimeError("authorization state singleton missing")
