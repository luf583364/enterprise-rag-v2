from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect, text

from app.infrastructure.persistence.db import make_engine
from app.tests.test_resource_authorization_v2_migration import _alembic_config, _insert_legacy_rows


def test_migration_preserves_knowledge_grants_triggers_and_does_not_promote_users(tmp_path: Path):
    path = tmp_path / "enterprise.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260826_0032")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    _insert_legacy_rows(engine)
    command.upgrade(config, "20260909_0042")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO resource_grant_audit "
                "(audit_id,grant_id,actor_user_id,subject_type,subject_id,resource_type,knowledge_base_id,capability,action,reason,authorization_revision,previous_value_json,new_value_json,created_at) "
                "VALUES ('audit-existing','legacy-department-grant','user-1','DEPARTMENT','dept-1','KNOWLEDGE_BASE','kb-1','QUERY','RESOURCE_GRANT_CREATED','Existing history',1,'{}','{}','2026-09-11')"
            )
        )
    with engine.connect() as connection:
        before = (
            connection.execute(text("SELECT * FROM knowledge_base_access_grants")).mappings().all()
        )
        triggers_before = connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_base_access_grants' ORDER BY name"
            )
        ).all()
        audit_before = (
            connection.execute(text("SELECT * FROM resource_grant_audit")).mappings().all()
        )
    command.upgrade(config, "20260911_0043")
    with engine.connect() as connection:
        after = (
            connection.execute(text("SELECT * FROM knowledge_base_access_grants")).mappings().all()
        )
        assert [{k: v for k, v in row.items() if k != "database_source_id"} for row in after] == [
            dict(row) for row in before
        ]
        audit_after = (
            connection.execute(text("SELECT * FROM resource_grant_audit")).mappings().all()
        )
        assert [
            {k: v for k, v in row.items() if k != "database_source_id"} for row in audit_after
        ] == [dict(row) for row in audit_before]
        assert (
            connection.execute(
                text(
                    "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_base_access_grants' ORDER BY name"
                )
            ).all()
            == triggers_before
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
            connection.scalar(
                text("SELECT count(*) FROM roles WHERE role_key='super_admin' AND protected=1")
            )
            == 1
        )
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    assert "database_source_id" in {
        c["name"] for c in inspect(engine).get_columns("resource_grant_audit")
    }
    command.downgrade(config, "20260909_0042")
    command.upgrade(config, "20260911_0043")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM knowledge_base_access_grants")) == 1


def test_migration_refuses_to_drop_database_grant_history(tmp_path: Path):
    path = tmp_path / "database-grant.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260826_0032")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    _insert_legacy_rows(engine)
    command.upgrade(config, "20260911_0043")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_base_access_grants "
                "(grant_id,subject_type,subject_id,knowledge_base_id,database_source_id,resource_type,capability,status,grant_reason,revision,created_at,created_by,updated_at,updated_by) "
                "VALUES ('db-grant','DEPARTMENT','dept-1',NULL,'sales_db','DATABASE_SOURCE','QUERY','ACTIVE','Explicit DB access',0,'2026-09-11','user-1','2026-09-11','user-1')"
            )
        )
    with pytest.raises(RuntimeError, match="discard grants"):
        command.downgrade(config, "20260909_0042")
