"""Query-rule resource grants and audited durable lifecycle.

Revision ID: 20261019_0055
Revises: 20260930_0054
"""

import sqlalchemy as sa
from alembic import op
from datetime import UTC, datetime
from hashlib import sha256
import json

revision = "20261019_0055"
down_revision = "20260930_0054"
branch_labels = depends_on = None


def _triggers(bind):
    if bind.dialect.name != "sqlite":
        return []
    rows = list(
        bind.execute(
            sa.text(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('knowledge_base_access_grants','resource_grant_audit')"
            )
        )
    )
    for name, _ in rows:
        bind.exec_driver_sql('DROP TRIGGER "' + name.replace('"', '""') + '"')
    return [sql for _, sql in rows]


def _constraints(batch, table, *, extended):
    prefix = (
        "kb_access_grants" if table == "knowledge_base_access_grants" else "resource_grant_audit"
    )
    exact = (
        "ck_resource_access_grants_exact_resource"
        if table == "knowledge_base_access_grants"
        else "ck_resource_grant_audit_exact_resource"
    )
    batch.drop_constraint(f"ck_{prefix}_resource_type", type_="check")
    batch.drop_constraint(exact, type_="check")
    batch.create_check_constraint(
        f"ck_{prefix}_resource_type",
        "resource_type IN ('KNOWLEDGE_BASE', 'DATABASE_SOURCE', 'DATA_QUERY_RULE')"
        if extended
        else "resource_type IN ('KNOWLEDGE_BASE', 'DATABASE_SOURCE')",
    )
    clause = "(resource_type='KNOWLEDGE_BASE' AND knowledge_base_id IS NOT NULL AND database_source_id IS NULL{guard}) OR (resource_type='DATABASE_SOURCE' AND knowledge_base_id IS NULL AND database_source_id IS NOT NULL AND length(trim(database_source_id))>0{guard})".format(
        guard=" AND query_rule_id IS NULL" if extended else ""
    )
    if extended:
        clause += " OR (resource_type='DATA_QUERY_RULE' AND knowledge_base_id IS NULL AND database_source_id IS NULL AND query_rule_id IS NOT NULL AND length(trim(query_rule_id))>0)"
    batch.create_check_constraint(exact, clause)


def upgrade():
    bind = op.get_bind()
    triggers = _triggers(bind)
    for table in ("knowledge_base_access_grants", "resource_grant_audit"):
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.add_column(sa.Column("query_rule_id", sa.String(128), nullable=True))
            _constraints(batch, table, extended=True)
            batch.create_index(f"ix_{table}_query_rule_id", ["query_rule_id"])
            if table == "knowledge_base_access_grants":
                batch.create_unique_constraint(
                    "uq_resource_access_grants_subject_rule_capability",
                    ["subject_type", "subject_id", "query_rule_id", "capability"],
                )
    for sql in triggers:
        op.execute(sql)
    _migrate_existing_lf_grants(bind)
    op.create_table(
        "data_query_rule_states",
        sa.Column("rule_id", sa.String(128), primary_key=True),
        sa.Column("definition_hash", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.CheckConstraint("revision >= 0", name="ck_data_query_rule_revision"),
    )
    op.create_table(
        "data_query_rule_audit",
        sa.Column("audit_id", sa.String(80), primary_key=True),
        sa.Column("rule_id", sa.String(128), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(256), nullable=False),
        sa.Column("previous_value_json", sa.JSON, nullable=False),
        sa.Column("new_value_json", sa.JSON, nullable=False),
        sa.Column("authorization_revision", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_data_query_rule_audit_rule_id", "data_query_rule_audit", ["rule_id"])
    if bind.dialect.name == "sqlite":
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER trg_data_query_rule_audit_{action.lower()} BEFORE {action} ON data_query_rule_audit BEGIN SELECT RAISE(ABORT, 'query rule history is immutable'); END"
            )
        if bind.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("query rule migration foreign key check failed")


def _migrate_existing_lf_grants(bind):
    """Preserve only the already-published LF source's existing QUERY scope."""
    rows = list(
        bind.execute(
            sa.text(
                "SELECT * FROM knowledge_base_access_grants WHERE resource_type='DATABASE_SOURCE' AND database_source_id='sales_lf_2024_2025' AND capability='QUERY' AND status='ACTIVE'"
            )
        ).mappings()
    )
    if not rows:
        return
    now = datetime.now(UTC)
    actor = "migration:20261019_0055"
    bind.execute(
        sa.text(
            "UPDATE authorization_state SET revision=revision+1,updated_at=:now,updated_by=:actor,reason=:reason WHERE state_id=1"
        ),
        {"now": now, "actor": actor, "reason": "Preserve existing LF rule query scope"},
    )
    revision_value = bind.scalar(
        sa.text("SELECT revision FROM authorization_state WHERE state_id=1")
    )
    for source in rows:
        for rule_id in ("sales_amount_total", "sales_order_count", "sales_actual_payable_total"):
            row = dict(source)
            row.update(
                grant_id="rule-"
                + sha256(f"{source['grant_id']}:{rule_id}".encode()).hexdigest()[:48],
                database_source_id=None,
                query_rule_id=rule_id,
                resource_type="DATA_QUERY_RULE",
                revision=0,
                created_at=now,
                updated_at=now,
                created_by=actor,
                updated_by=actor,
                grant_reason="Migrated existing LF source QUERY scope",
            )
            columns = ",".join(row)
            bind.execute(
                sa.text(
                    f"INSERT INTO knowledge_base_access_grants ({columns}) VALUES ({','.join(':' + key for key in row)})"
                ),
                row,
            )
            lineage = {
                "source_grant_id": source["grant_id"],
                "query_rule_id": rule_id,
                "status": row["status"],
                "valid_from": str(row["valid_from"]) if row["valid_from"] else None,
                "valid_until": str(row["valid_until"]) if row["valid_until"] else None,
            }
            bind.execute(
                sa.text(
                    "INSERT INTO resource_grant_audit (audit_id,grant_id,actor_user_id,subject_type,subject_id,resource_type,knowledge_base_id,database_source_id,query_rule_id,capability,action,valid_from,valid_until,reason,authorization_revision,previous_value_json,new_value_json,created_at) VALUES (:audit,:grant,:actor,:subject_type,:subject_id,'DATA_QUERY_RULE',NULL,NULL,:rule,'QUERY','RESOURCE_GRANT_MIGRATED',:start,:end,:reason,:revision,'{}',:payload,:now)"
                ),
                {
                    "audit": "rule-migration-" + sha256(row["grant_id"].encode()).hexdigest()[:48],
                    "grant": row["grant_id"],
                    "actor": actor,
                    "subject_type": row["subject_type"],
                    "subject_id": row["subject_id"],
                    "rule": rule_id,
                    "start": row["valid_from"],
                    "end": row["valid_until"],
                    "reason": row["grant_reason"],
                    "revision": revision_value,
                    "payload": json.dumps(lineage),
                    "now": now,
                },
            )


def downgrade():
    bind = op.get_bind()
    if any(
        bind.scalar(sa.text(f"SELECT count(*) FROM {table}"))
        for table in ("data_query_rule_states", "data_query_rule_audit")
    ) or any(
        bind.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE resource_type='DATA_QUERY_RULE'"))
        for table in ("knowledge_base_access_grants", "resource_grant_audit")
    ):
        raise RuntimeError("query rule downgrade would discard grants or audit history")
    op.drop_table("data_query_rule_audit")
    op.drop_table("data_query_rule_states")
    triggers = _triggers(bind)
    for table in ("resource_grant_audit", "knowledge_base_access_grants"):
        with op.batch_alter_table(table, recreate="always") as batch:
            _constraints(batch, table, extended=False)
            batch.drop_index(f"ix_{table}_query_rule_id")
            if table == "knowledge_base_access_grants":
                batch.drop_constraint(
                    "uq_resource_access_grants_subject_rule_capability", type_="unique"
                )
            batch.drop_column("query_rule_id")
    for sql in triggers:
        op.execute(sql)
