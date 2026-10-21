from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text

from app.infrastructure.persistence.db import make_engine, init_db
from app.tests.test_resource_authorization_v2_migration import _alembic_config, _insert_legacy_rows


def test_rule_migration_preserves_previous_grants_and_backfills_exact_lf_scope(tmp_path: Path):
    path = tmp_path / "rules.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260826_0032")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    _insert_legacy_rows(engine)
    command.upgrade(config, "20260930_0054")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_base_access_grants (grant_id,subject_type,subject_id,knowledge_base_id,database_source_id,resource_type,capability,status,valid_from,valid_until,grant_reason,revision,created_at,created_by,updated_at,updated_by) VALUES ('lf-grant','DEPARTMENT','dept-1',NULL,'sales_lf_2024_2025','DATABASE_SOURCE','QUERY','ACTIVE','2026-10-01','2026-11-01','Existing approved LF scope',2,'2026-10-01','user-1','2026-10-01','user-1')"
            )
        )
        old = [
            dict(row)
            for row in connection.execute(
                text("SELECT * FROM knowledge_base_access_grants ORDER BY grant_id")
            ).mappings()
        ]
        triggers = connection.execute(
            text(
                "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_base_access_grants' ORDER BY name"
            )
        ).all()
    command.upgrade(config, "head")
    init_db(engine)
    with engine.connect() as connection:
        preserved = connection.execute(
            text(
                "SELECT * FROM knowledge_base_access_grants WHERE resource_type<>'DATA_QUERY_RULE' ORDER BY grant_id"
            )
        ).mappings()
        assert [{k: v for k, v in row.items() if k != "query_rule_id"} for row in preserved] == old
        rules = connection.execute(
            text(
                "SELECT query_rule_id,subject_type,subject_id,valid_from,valid_until,database_source_id FROM knowledge_base_access_grants WHERE resource_type='DATA_QUERY_RULE' ORDER BY query_rule_id"
            )
        ).all()
        assert rules == [
            (key, "DEPARTMENT", "dept-1", "2026-10-01", "2026-11-01", None)
            for key in ("sales_actual_payable_total", "sales_amount_total", "sales_order_count")
        ]
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM resource_grant_audit WHERE resource_type='DATA_QUERY_RULE'"
                )
            )
            == 3
        )
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM user_role_assignments WHERE role_id='builtin:super_admin'"
                )
            )
            == 0
        )
        assert (
            connection.execute(
                text(
                    "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_base_access_grants' ORDER BY name"
                )
            ).all()
            == triggers
        )
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    with pytest.raises(RuntimeError, match="discard grants or audit history"):
        command.downgrade(config, "20260930_0054")


def test_empty_rule_migration_can_rollback_and_reapply(tmp_path: Path):
    config = _alembic_config(tmp_path / "empty.db")
    command.upgrade(config, "head")
    command.downgrade(config, "20260930_0054")
    command.upgrade(config, "head")
