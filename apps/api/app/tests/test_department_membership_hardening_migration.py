from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.infrastructure.persistence.db import init_db, make_engine


_PREVIOUS = "20260825_0031"
_REVISION = "20260826_0032"


def test_0032_hardens_existing_memberships_without_changing_the_v1_projection(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "department-membership-hardening.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_department_membership(engine)

    command.upgrade(config, _REVISION)

    inspector = inspect(engine)
    assert {
        "parent_id",
        "sort_order",
    } <= {column["name"] for column in inspector.get_columns("departments")}
    assert {
        "membership_type",
        "access_enabled",
        "valid_from",
        "valid_until",
        "assigned_by",
        "assign_reason",
    } <= {column["name"] for column in inspector.get_columns("user_department_memberships")}
    assert {
        "audit_id",
        "entity_type",
        "entity_id",
        "action",
        "actor_user_id",
        "department_id",
        "target_user_id",
        "membership_id",
        "old_parent_id",
        "new_parent_id",
        "previous_value_json",
        "new_value_json",
        "reason",
        "authorization_revision",
        "created_at",
    } == {column["name"] for column in inspector.get_columns("department_membership_audit")}
    user_fk = next(
        item
        for item in inspector.get_foreign_keys("user_department_memberships")
        if item["constrained_columns"] == ["user_id"]
    )
    assert user_fk["options"].get("ondelete") == "RESTRICT"

    with engine.connect() as connection:
        assert connection.execute(
            text(
                "SELECT is_primary, membership_type, access_enabled, assigned_by, assign_reason "
                "FROM user_department_memberships WHERE membership_id = 'membership-1'"
            )
        ).one() == (
            1,
            "PRIMARY",
            0,
            "legacy-admin",
            "Migrated from legacy Department membership",
        )
        # This migration creates no new business-resource grant facts.
        assert (
            connection.execute(
                text("SELECT count(*) FROM knowledge_base_access_grants")
            ).scalar_one()
            == 0
        )

    command.downgrade(config, _PREVIOUS)
    command.upgrade(config, _REVISION)
    with engine.connect() as connection:
        assert connection.execute(
            text(
                "SELECT is_primary, membership_type, access_enabled "
                "FROM user_department_memberships WHERE membership_id = 'membership-1'"
            )
        ).one() == (1, "PRIMARY", 0)


def test_0032_downgrade_refuses_to_drop_hardened_membership_data(tmp_path: Path) -> None:
    db_path = tmp_path / "department-membership-lossless.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_department_membership(engine)
    command.upgrade(config, _REVISION)

    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE user_department_memberships SET access_enabled = 1 "
                "WHERE membership_id = 'membership-1'"
            )
        )

    with pytest.raises(RuntimeError, match="would discard hardened Membership authority data"):
        command.downgrade(config, _PREVIOUS)
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def test_0032_accepts_the_current_create_all_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "department-membership-create-all.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    config = _alembic_config(db_path)
    command.stamp(config, _PREVIOUS)

    command.upgrade(config, _REVISION)

    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def _insert_legacy_department_membership(engine) -> None:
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
                "updated_at, created_by, updated_by) VALUES "
                "('dept-1', 'sales', 'Sales', 'ACTIVE', 0, :now, :now, 'legacy-admin', "
                "'legacy-admin')"
            ),
            {"now": "2026-08-26 00:00:00"},
        )
        connection.execute(
            text(
                "INSERT INTO user_department_memberships "
                "(membership_id, user_id, department_id, is_primary, status, revision, "
                "created_at, updated_at, created_by, updated_by) VALUES "
                "('membership-1', 'user-1', 'dept-1', 1, 'ACTIVE', 0, :now, :now, "
                "'legacy-admin', 'legacy-admin')"
            ),
            {"now": "2026-08-26 00:00:00"},
        )


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    config.set_main_option("script_location", str(script_location))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
