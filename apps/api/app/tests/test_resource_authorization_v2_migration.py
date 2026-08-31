from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import make_engine


_PREVIOUS = "20260826_0032"
_REVISION = "20260826_0033"
_LEGACY_REASON = "Migrated from P0 QUERY grant"


def test_0033_extends_existing_grants_without_changing_legacy_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "resource-authorization-v2.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_rows(engine)

    command.upgrade(config, _REVISION)

    inspector = inspect(engine)
    assert {
        "resource_type",
        "valid_from",
        "valid_until",
        "grant_reason",
        "revoked_at",
        "revoked_by",
    } <= {column["name"] for column in inspector.get_columns("knowledge_base_access_grants")}
    assert {
        "audit_id",
        "grant_id",
        "actor_user_id",
        "subject_type",
        "subject_id",
        "resource_type",
        "knowledge_base_id",
        "capability",
        "action",
        "valid_from",
        "valid_until",
        "reason",
        "authorization_revision",
        "previous_value_json",
        "new_value_json",
        "created_at",
    } == {column["name"] for column in inspector.get_columns("resource_grant_audit")}
    grant_fk = next(
        item
        for item in inspector.get_foreign_keys("knowledge_base_access_grants")
        if item["constrained_columns"] == ["knowledge_base_id"]
    )
    assert grant_fk["options"].get("ondelete") == "RESTRICT"
    audit_fks = {
        item["name"]: item["options"].get("ondelete")
        for item in inspector.get_foreign_keys("resource_grant_audit")
    }
    assert audit_fks == {
        "fk_resource_grant_audit_grant": "RESTRICT",
        "fk_resource_grant_audit_knowledge_base": "RESTRICT",
    }
    with engine.connect() as connection:
        assert connection.execute(
            text(
                "SELECT subject_type, subject_id, resource_type, status, valid_from, valid_until, "
                "grant_reason, revoked_at, revoked_by FROM knowledge_base_access_grants "
                "WHERE grant_id='legacy-department-grant'"
            )
        ).one() == (
            "DEPARTMENT",
            "dept-1",
            "KNOWLEDGE_BASE",
            "ACTIVE",
            None,
            None,
            _LEGACY_REASON,
            None,
            None,
        )

    command.downgrade(config, _PREVIOUS)
    command.upgrade(config, _REVISION)
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT subject_type, subject_id FROM knowledge_base_access_grants")
        ).one() == ("DEPARTMENT", "dept-1")


def test_0033_enforces_user_windows_subject_integrity_and_audit_history(tmp_path: Path) -> None:
    db_path = tmp_path / "resource-authorization-v2-constraints.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_rows(engine)
    command.upgrade(config, _REVISION)

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO knowledge_base_access_grants "
                    "(grant_id, subject_type, subject_id, knowledge_base_id, capability, status, "
                    "resource_type, grant_reason, revision, created_at, created_by, updated_at, updated_by) "
                    "VALUES ('missing-window', 'USER', 'user-1', 'kb-1', 'QUERY', 'ACTIVE', "
                    "'KNOWLEDGE_BASE', 'Temporary exception', 0, :now, 'user-1', :now, 'user-1')"
                ),
                {"now": "2026-08-26 00:00:00"},
            )

    with pytest.raises(IntegrityError, match="user grant subject must be canonical"):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO knowledge_base_access_grants "
                    "(grant_id, subject_type, subject_id, knowledge_base_id, capability, status, "
                    "resource_type, valid_until, grant_reason, revision, created_at, created_by, "
                    "updated_at, updated_by) VALUES "
                    "('unknown-user', 'USER', 'missing-user', 'kb-1', 'QUERY', 'ACTIVE', "
                    "'KNOWLEDGE_BASE', :until, 'Temporary exception', 0, :now, 'user-1', :now, 'user-1')"
                ),
                {"now": "2026-08-26 00:00:00", "until": "2026-08-27 00:00:00"},
            )

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO knowledge_base_access_grants "
                "(grant_id, subject_type, subject_id, knowledge_base_id, capability, status, "
                "resource_type, valid_until, grant_reason, revision, created_at, created_by, "
                "updated_at, updated_by) VALUES "
                "('user-grant', 'USER', 'user-1', 'kb-1', 'QUERY', 'ACTIVE', "
                "'KNOWLEDGE_BASE', :until, 'Temporary exception', 0, :now, 'user-1', :now, 'user-1')"
            ),
            {"now": "2026-08-26 00:00:00", "until": "2026-08-27 00:00:00"},
        )
        connection.execute(
            text(
                "INSERT INTO resource_grant_audit "
                "(audit_id, grant_id, actor_user_id, subject_type, subject_id, resource_type, "
                "knowledge_base_id, capability, action, valid_from, valid_until, reason, "
                "authorization_revision, previous_value_json, new_value_json, created_at) VALUES "
                "('audit-1', 'user-grant', 'user-1', 'USER', 'user-1', 'KNOWLEDGE_BASE', "
                "'kb-1', 'QUERY', 'CREATE', NULL, :until, 'Temporary exception', 2, '{}', '{}', :now)"
            ),
            {"now": "2026-08-26 00:00:00", "until": "2026-08-27 00:00:00"},
        )

    with pytest.raises(RuntimeError, match="would discard Resource Grant audit history"):
        command.downgrade(config, _PREVIOUS)
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def test_0033_downgrade_refuses_v2_grant_metadata_even_without_audit(tmp_path: Path) -> None:
    db_path = tmp_path / "resource-authorization-v2-downgrade.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_rows(engine)
    command.upgrade(config, _REVISION)

    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE knowledge_base_access_grants SET grant_reason='Changed in V2' "
                "WHERE grant_id='legacy-department-grant'"
            )
        )

    with pytest.raises(RuntimeError, match="would discard Resource Authorization V2 grant data"):
        command.downgrade(config, _PREVIOUS)


def _insert_legacy_rows(engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users "
                "(user_id, username, display_name, role, password_hash, status, is_active, "
                "status_changed_at, must_change_password, failed_login_count, created_at, "
                "updated_at, timezone, language) VALUES "
                "('user-1', 'user-1', 'User 1', 'viewer', 'hash', 'ACTIVE', 1, :now, "
                "0, 0, :now, :now, 'Asia/Shanghai', 'zh-CN')"
            ),
            {"now": "2026-08-26 00:00:00"},
        )
        connection.execute(
            text(
                "INSERT INTO departments "
                "(department_id, department_code, display_name, status, revision, created_at, "
                "updated_at, created_by, updated_by, sort_order) VALUES "
                "('dept-1', 'sales', 'Sales', 'ACTIVE', 0, :now, :now, 'user-1', 'user-1', 0)"
            ),
            {"now": "2026-08-26 00:00:00"},
        )
        connection.execute(
            text(
                "INSERT INTO knowledge_bases "
                "(kb_id, name, collection_name, status, created_at, updated_at, active_release_id, "
                "row_version, emergency_disabled, migration_state, classification_status, governance_revision) "
                "VALUES ('kb-1', 'KB 1', 'kb_1', 'active', :now, :now, NULL, 0, 0, 'legacy', "
                "'PENDING', 0)"
            ),
            {"now": "2026-08-26 00:00:00"},
        )
        connection.execute(
            text(
                "INSERT INTO knowledge_base_access_grants "
                "(grant_id, subject_type, subject_id, knowledge_base_id, capability, status, "
                "revision, created_at, created_by, updated_at, updated_by) VALUES "
                "('legacy-department-grant', 'DEPARTMENT', 'dept-1', 'kb-1', 'QUERY', 'ACTIVE', "
                "0, :now, 'user-1', :now, 'user-1')"
            ),
            {"now": "2026-08-26 00:00:00"},
        )


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    config.set_main_option("script_location", str(script_location))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
