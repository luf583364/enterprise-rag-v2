from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import make_engine


_REVISION = "20260819_0027"


def test_0027_creates_canonical_department_schema_without_inferring_memberships(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "department-identity.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, "20260816_0026")
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users "
                "(user_id, username, display_name, email, department, role, password_hash, "
                "is_active, must_change_password, failed_login_count, created_at, updated_at, "
                "created_by, timezone, language) VALUES "
                "('user-1', 'legacy', 'Legacy', NULL, '销售部', 'analyst', 'hash', "
                "1, 0, 0, :now, :now, NULL, 'Asia/Shanghai', 'zh-CN')"
            ),
            {"now": "2026-08-19 00:00:00"},
        )

    command.upgrade(cfg, _REVISION)

    inspector = inspect(engine)
    assert {"departments", "user_department_memberships"} <= set(inspector.get_table_names())
    assert {
        "department_id",
        "department_code",
        "display_name",
        "status",
        "revision",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    } == {column["name"] for column in inspector.get_columns("departments")}
    assert {
        "membership_id",
        "user_id",
        "department_id",
        "is_primary",
        "status",
        "revision",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    } == {column["name"] for column in inspector.get_columns("user_department_memberships")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM departments")).scalar_one() == 0
        assert (
            connection.execute(
                text("SELECT count(*) FROM user_department_memberships")
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text("SELECT department FROM users WHERE user_id='user-1'")
            ).scalar_one()
            == "销售部"
        )
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == _REVISION
        )


def test_0027_enforces_membership_uniqueness_and_single_active_primary(tmp_path: Path) -> None:
    db_path = tmp_path / "department-constraints.db"
    cfg = _alembic_config(db_path)
    command.upgrade(cfg, _REVISION)
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users "
                "(user_id, username, display_name, role, password_hash, is_active, "
                "must_change_password, failed_login_count, created_at, updated_at, "
                "timezone, language) VALUES "
                "('user-1', 'analyst', 'Analyst', 'analyst', 'hash', 1, 0, 0, "
                ":now, :now, 'Asia/Shanghai', 'zh-CN')"
            ),
            {"now": "2026-08-19 00:00:00"},
        )
        for code in ("sales", "finance"):
            connection.execute(
                text(
                    "INSERT INTO departments "
                    "(department_id, department_code, display_name, status, revision, "
                    "created_at, updated_at, created_by, updated_by) VALUES "
                    "(:department_id, :code, :code, 'ACTIVE', 0, :now, :now, 'admin', 'admin')"
                ),
                {"department_id": f"dept-{code}", "code": code, "now": "2026-08-19"},
            )
        connection.execute(
            text(
                "INSERT INTO user_department_memberships "
                "(membership_id, user_id, department_id, is_primary, status, revision, "
                "created_at, updated_at, created_by, updated_by) VALUES "
                "('membership-1', 'user-1', 'dept-sales', 1, 'ACTIVE', 0, "
                ":now, :now, 'admin', 'admin')"
            ),
            {"now": "2026-08-19"},
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO user_department_memberships "
                    "(membership_id, user_id, department_id, is_primary, status, revision, "
                    "created_at, updated_at, created_by, updated_by) VALUES "
                    "('membership-duplicate', 'user-1', 'dept-sales', 0, 'INACTIVE', 0, "
                    ":now, :now, 'admin', 'admin')"
                ),
                {"now": "2026-08-19"},
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO user_department_memberships "
                    "(membership_id, user_id, department_id, is_primary, status, revision, "
                    "created_at, updated_at, created_by, updated_by) VALUES "
                    "('membership-2', 'user-1', 'dept-finance', 1, 'ACTIVE', 0, "
                    ":now, :now, 'admin', 'admin')"
                ),
                {"now": "2026-08-19"},
            )


def _alembic_config(db_path: Path) -> Config:
    cfg = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    cfg.set_main_option("script_location", str(script_location))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg
