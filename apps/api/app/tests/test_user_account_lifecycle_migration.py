from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import make_engine


_PREVIOUS = "20260819_0028"
_REVISION = "20260821_0029"


def test_0029_backfills_lifecycle_without_archiving_or_deleting_users(tmp_path: Path) -> None:
    db_path = tmp_path / "user-lifecycle.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as connection:
        for user_id, username, is_active in (
            ("active-admin", "admin", 1),
            ("disabled-user", "showcase_legacy", 0),
        ):
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(user_id, username, display_name, role, password_hash, is_active, "
                    "must_change_password, failed_login_count, created_at, updated_at, "
                    "created_by, timezone, language) VALUES "
                    "(:user_id, :username, :username, :role, 'hash', :is_active, 0, 0, "
                    ":now, :now, :created_by, 'Asia/Shanghai', 'zh-CN')"
                ),
                {
                    "user_id": user_id,
                    "username": username,
                    "role": "admin" if user_id == "active-admin" else "viewer",
                    "is_active": is_active,
                    "now": "2026-08-20 08:00:00",
                    "created_by": None if user_id == "active-admin" else "active-admin",
                },
            )
        connection.execute(
            text(
                "INSERT INTO user_activity_log "
                "(user_id, username, action, module, outcome, detail, created_at) VALUES "
                "('disabled-user', 'showcase_legacy', 'legacy_action', 'test', 'ok', '', :now)"
            ),
            {"now": "2026-08-20 08:00:00"},
        )

    # This test owns revision 0029. Later linear revisions have their own
    # migration tests and must not change the lifecycle revision assertion.
    command.upgrade(config, _REVISION)

    inspector = inspect(engine)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    activity_columns = {column["name"] for column in inspector.get_columns("user_activity_log")}
    assert {"status", "status_changed_at", "status_changed_by"} <= user_columns
    assert {
        "actor_user_id",
        "previous_status",
        "new_status",
        "reason",
        "metadata_json",
    } <= activity_columns
    assert "ix_users_status" in {item["name"] for item in inspector.get_indexes("users")}
    assert "ck_users_status_active_consistency" in {
        item["name"] for item in inspector.get_check_constraints("users")
    }
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT user_id, status, is_active, status_changed_at, status_changed_by "
                "FROM users ORDER BY user_id"
            )
        ).all()
        assert rows == [
            ("active-admin", "ACTIVE", 1, "2026-08-20 08:00:00", None),
            (
                "disabled-user",
                "DISABLED",
                0,
                "2026-08-20 08:00:00",
                "active-admin",
            ),
        ]
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == 2
        assert connection.execute(text("SELECT count(*) FROM user_activity_log")).scalar_one() == 1
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE users SET status='ARCHIVED' WHERE user_id='active-admin'")
            )

    command.downgrade(config, _PREVIOUS)
    downgraded = inspect(engine)
    assert "status" not in {column["name"] for column in downgraded.get_columns("users")}
    assert "actor_user_id" not in {
        column["name"] for column in downgraded.get_columns("user_activity_log")
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == 2
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _PREVIOUS
        )

    command.upgrade(config, _REVISION)
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    config.set_main_option("script_location", str(script_location))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
