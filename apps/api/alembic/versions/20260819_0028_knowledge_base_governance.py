"""add knowledge-base governance fields and P0 QUERY grants

Revision ID: 20260819_0028
Revises: 20260819_0027
Create Date: 2026-08-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260819_0028"
down_revision: str | None = "20260819_0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GRANTS = "knowledge_base_access_grants"
_KB = "knowledge_bases"
_ACTIVE_RELEASE_INSERT = "trg_knowledge_bases_active_release_ready_insert"
_ACTIVE_RELEASE_UPDATE = "trg_knowledge_bases_active_release_ready_update"
_DEPARTMENT_GRANT_INSERT = "trg_kb_access_grants_department_insert"
_DEPARTMENT_GRANT_UPDATE = "trg_kb_access_grants_department_update"


def upgrade() -> None:
    bind = op.get_bind()
    if _KB not in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError("knowledge_bases must exist before 0028")

    columns = {column["name"] for column in sa.inspect(bind).get_columns(_KB)}
    if "owner_department_id" not in columns:
        op.add_column(
            _KB,
            sa.Column("owner_department_id", sa.String(length=64), nullable=True),
        )
    if "classification_status" not in columns:
        op.add_column(
            _KB,
            sa.Column(
                "classification_status",
                sa.String(length=24),
                nullable=False,
                server_default=sa.text("'PENDING'"),
            ),
        )
    if "governance_revision" not in columns:
        op.add_column(
            _KB,
            sa.Column(
                "governance_revision",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            ),
        )

    _drop_active_release_triggers()
    checks = {constraint["name"] for constraint in sa.inspect(bind).get_check_constraints(_KB)}
    foreign_keys = {constraint["name"] for constraint in sa.inspect(bind).get_foreign_keys(_KB)}
    with op.batch_alter_table(_KB) as batch:
        if "ck_knowledge_bases_classification_status" not in checks:
            batch.create_check_constraint(
                "ck_knowledge_bases_classification_status",
                "classification_status IN ('PENDING', 'CONFIRMED', 'SPLIT_REQUIRED', 'EXCLUDED')",
            )
        if "ck_knowledge_bases_governance_revision" not in checks:
            batch.create_check_constraint(
                "ck_knowledge_bases_governance_revision",
                "governance_revision >= 0",
            )
        if "ck_knowledge_bases_confirmed_owner" not in checks:
            batch.create_check_constraint(
                "ck_knowledge_bases_confirmed_owner",
                "classification_status != 'CONFIRMED' OR owner_department_id IS NOT NULL",
            )
        if "fk_knowledge_bases_owner_department" not in foreign_keys:
            batch.create_foreign_key(
                "fk_knowledge_bases_owner_department",
                "departments",
                ["owner_department_id"],
                ["department_id"],
                ondelete="RESTRICT",
            )
    _install_active_release_triggers()

    indexes = {index["name"] for index in sa.inspect(bind).get_indexes(_KB)}
    if "ix_knowledge_bases_owner_department_id" not in indexes:
        op.create_index(
            "ix_knowledge_bases_owner_department_id",
            _KB,
            ["owner_department_id"],
        )
    if "ix_knowledge_bases_classification_status" not in indexes:
        op.create_index(
            "ix_knowledge_bases_classification_status",
            _KB,
            ["classification_status"],
        )

    op.execute(
        sa.text(
            "UPDATE knowledge_bases SET classification_status='EXCLUDED' "
            "WHERE status='deleted' AND kb_id IN ('smoke', 'word')"
        )
    )
    _create_grant_table()
    _install_department_grant_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    if _GRANTS in set(sa.inspect(bind).get_table_names()):
        _drop_department_grant_triggers()
        op.drop_table(_GRANTS)
    if _KB not in set(sa.inspect(bind).get_table_names()):
        return
    _drop_active_release_triggers()
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes(_KB)}
    for index_name in (
        "ix_knowledge_bases_classification_status",
        "ix_knowledge_bases_owner_department_id",
    ):
        if index_name in indexes:
            op.drop_index(index_name, table_name=_KB)
    checks = {constraint["name"] for constraint in sa.inspect(bind).get_check_constraints(_KB)}
    foreign_keys = {constraint["name"] for constraint in sa.inspect(bind).get_foreign_keys(_KB)}
    columns = {column["name"] for column in sa.inspect(bind).get_columns(_KB)}
    with op.batch_alter_table(_KB) as batch:
        if "fk_knowledge_bases_owner_department" in foreign_keys:
            batch.drop_constraint("fk_knowledge_bases_owner_department", type_="foreignkey")
        for constraint_name in (
            "ck_knowledge_bases_confirmed_owner",
            "ck_knowledge_bases_governance_revision",
            "ck_knowledge_bases_classification_status",
        ):
            if constraint_name in checks:
                batch.drop_constraint(constraint_name, type_="check")
        for column_name in (
            "governance_revision",
            "classification_status",
            "owner_department_id",
        ):
            if column_name in columns:
                batch.drop_column(column_name)
    _install_active_release_triggers()


def _create_grant_table() -> None:
    if _GRANTS in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        _GRANTS,
        sa.Column("grant_id", sa.String(length=64), nullable=False),
        sa.Column("subject_type", sa.String(length=16), nullable=False),
        sa.Column("subject_id", sa.String(length=64), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=64), nullable=False),
        sa.Column("capability", sa.String(length=16), nullable=False, server_default="QUERY"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ACTIVE"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "subject_type IN ('DEPARTMENT', 'ORGANIZATION')",
            name="ck_kb_access_grants_subject_type",
        ),
        sa.CheckConstraint("capability = 'QUERY'", name="ck_kb_access_grants_capability"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_kb_access_grants_status",
        ),
        sa.CheckConstraint("revision >= 0", name="ck_kb_access_grants_revision"),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_bases.kb_id"],
            name="fk_kb_access_grants_knowledge_base",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("grant_id"),
        sa.UniqueConstraint(
            "subject_type",
            "subject_id",
            "knowledge_base_id",
            "capability",
            name="uq_kb_access_grants_subject_kb_capability",
        ),
    )
    op.create_index(
        "ix_knowledge_base_access_grants_subject_type",
        _GRANTS,
        ["subject_type"],
    )
    op.create_index(
        "ix_knowledge_base_access_grants_subject_id",
        _GRANTS,
        ["subject_id"],
    )
    op.create_index(
        "ix_knowledge_base_access_grants_knowledge_base_id",
        _GRANTS,
        ["knowledge_base_id"],
    )


def _drop_active_release_triggers() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_ACTIVE_RELEASE_INSERT}")
    op.execute(f"DROP TRIGGER IF EXISTS {_ACTIVE_RELEASE_UPDATE}")


def _install_active_release_triggers() -> None:
    op.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS {_ACTIVE_RELEASE_INSERT}
        BEFORE INSERT ON knowledge_bases
        WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM knowledge_base_releases r
            WHERE r.kb_id = NEW.kb_id
              AND r.release_id = NEW.active_release_id
              AND r.status = 'ready'
        )
        BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS {_ACTIVE_RELEASE_UPDATE}
        BEFORE UPDATE OF active_release_id, migration_state ON knowledge_bases
        WHEN NEW.active_release_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM knowledge_base_releases r
            WHERE r.kb_id = NEW.kb_id
              AND r.release_id = NEW.active_release_id
              AND r.status = 'ready'
        )
        BEGIN SELECT RAISE(ABORT, 'active release must be ready and belong to the KB'); END
        """
    )


def _install_department_grant_triggers() -> None:
    _drop_department_grant_triggers()
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_INSERT}
        BEFORE INSERT ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {_DEPARTMENT_GRANT_UPDATE}
        BEFORE UPDATE OF subject_type, subject_id ON {_GRANTS}
        WHEN NEW.subject_type = 'DEPARTMENT' AND NOT EXISTS (
            SELECT 1 FROM departments d WHERE d.department_id = NEW.subject_id
        )
        BEGIN SELECT RAISE(ABORT, 'department grant subject must be canonical'); END
        """
    )


def _drop_department_grant_triggers() -> None:
    op.execute(f"DROP TRIGGER IF EXISTS {_DEPARTMENT_GRANT_INSERT}")
    op.execute(f"DROP TRIGGER IF EXISTS {_DEPARTMENT_GRANT_UPDATE}")
