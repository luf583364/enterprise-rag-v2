from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.domain.authorization.capabilities import ROLE_CAPABILITY_KEYS
from app.domain.identity.models import UserRole
from app.infrastructure.persistence.db import init_db, make_engine


_PREVIOUS = "20260825_0030"
_REVISION = "20260825_0031"
_RBAC_TABLES = {
    "roles",
    "role_capabilities",
    "user_role_assignments",
    "authorization_state",
}
_POST_0031_BINDINGS = {
    UserRole.ADMIN: {
        "business.analytics.execute",
        "system.badcase.read",
    },
    UserRole.ANALYST: {"business.analytics.execute", "network.external_model.use"},
    UserRole.VIEWER: {"network.external_model.use"},
}
_FROZEN_0031_ROLE_CAPABILITY_KEYS = {
    role: ROLE_CAPABILITY_KEYS[role] - _POST_0031_BINDINGS[role]
    for role in (UserRole.ADMIN, UserRole.ANALYST, UserRole.VIEWER)
}


def test_0031_backfills_builtin_roles_capabilities_and_constraints(tmp_path: Path) -> None:
    db_path = tmp_path / "formal-rbac.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_users(engine, ("admin", "analyst", "viewer"))

    command.upgrade(config, _REVISION)

    inspector = inspect(engine)
    assert _RBAC_TABLES <= set(inspector.get_table_names())
    assert {
        "assignment_id",
        "user_id",
        "role_id",
        "valid_from",
        "valid_until",
        "assigned_by",
        "assign_reason",
        "created_at",
        "updated_at",
    } == {item["name"] for item in inspector.get_columns("user_role_assignments")}
    assert "uq_user_role_assignments_user_role" in {
        item["name"] for item in inspector.get_unique_constraints("user_role_assignments")
    }
    assert {
        "ck_user_role_assignments_valid_window",
        "ck_user_role_assignments_assign_reason",
    } <= {item["name"] for item in inspector.get_check_constraints("user_role_assignments")}

    with engine.connect() as connection:
        roles = connection.execute(
            text(
                "SELECT role_id, role_key, role_type, status, protected, version "
                "FROM roles ORDER BY role_key"
            )
        ).all()
        assert roles == [
            ("builtin:admin", "admin", "BUILTIN", "ACTIVE", 1, 1),
            ("builtin:analyst", "analyst", "BUILTIN", "ACTIVE", 1, 1),
            ("builtin:viewer", "viewer", "BUILTIN", "ACTIVE", 1, 1),
        ]
        seeded_capabilities = {
            role_key: frozenset(
                connection.execute(
                    text(
                        "SELECT rc.capability_key FROM role_capabilities rc "
                        "JOIN roles r ON r.role_id = rc.role_id "
                        "WHERE r.role_key = :role_key ORDER BY rc.capability_key"
                    ),
                    {"role_key": role_key},
                ).scalars()
            )
            for role_key in ("admin", "analyst", "viewer")
        }
        assert seeded_capabilities == {
            role.value: _FROZEN_0031_ROLE_CAPABILITY_KEYS[role]
            for role in (UserRole.ADMIN, UserRole.ANALYST, UserRole.VIEWER)
        }
        assert connection.execute(text("SELECT count(*) FROM role_capabilities")).scalar_one() == 44
        assignments = connection.execute(
            text(
                "SELECT u.role, r.role_key, a.valid_until, a.assign_reason "
                "FROM users u JOIN user_role_assignments a ON a.user_id = u.user_id "
                "JOIN roles r ON r.role_id = a.role_id ORDER BY u.role"
            )
        ).all()
        assert assignments == [
            ("admin", "admin", None, "Backfilled from users.role"),
            ("analyst", "analyst", None, "Backfilled from users.role"),
            ("viewer", "viewer", None, "Backfilled from users.role"),
        ]
        assert connection.execute(
            text("SELECT state_id, revision FROM authorization_state")
        ).one() == (1, 1)

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO authorization_state "
                    "(state_id, revision, updated_at, updated_by, reason) "
                    "VALUES (2, 1, :now, 'test', 'invalid singleton')"
                ),
                {"now": "2026-08-25 00:00:00"},
            )
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO user_role_assignments "
                    "(assignment_id, user_id, role_id, valid_from, valid_until, assigned_by, "
                    "assign_reason, created_at, updated_at) VALUES "
                    "('invalid-window', 'user-viewer', 'builtin:admin', :start, :end, "
                    "'test', 'invalid window', :start, :start)"
                ),
                {
                    "start": "2026-08-25 00:00:00",
                    "end": "2026-08-24 00:00:00",
                },
            )
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM roles WHERE role_id='builtin:admin'"))
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE user_id='user-admin'"))


def test_0031_unknown_legacy_role_fails_before_any_ddl(tmp_path: Path) -> None:
    db_path = tmp_path / "unknown-legacy-role.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_users(engine, ("operator",))

    with pytest.raises(RuntimeError, match="unknown legacy users.role"):
        command.upgrade(config, _REVISION)

    assert not (_RBAC_TABLES & set(inspect(engine).get_table_names()))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _PREVIOUS
        )


def test_0031_upgrade_downgrade_and_reupgrade_preserve_legacy_projection(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "formal-rbac-roundtrip.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_users(engine, ("admin", "analyst", "viewer"))

    command.upgrade(config, _REVISION)
    command.downgrade(config, _PREVIOUS)

    assert not (_RBAC_TABLES & set(inspect(engine).get_table_names()))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT role FROM users ORDER BY role")).scalars().all() == [
            "admin",
            "analyst",
            "viewer",
        ]
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _PREVIOUS
        )

    command.upgrade(config, _REVISION)
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM user_role_assignments")).scalar_one() == 3
        )
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _REVISION
        )


def test_0031_accepts_exact_historical_bootstrap_seed(tmp_path: Path) -> None:
    db_path = tmp_path / "formal-rbac-create-all.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _init_pre_super_admin_bootstrap(engine)
    with engine.begin() as connection:
        for role, capability_keys in _POST_0031_BINDINGS.items():
            for capability_key in capability_keys:
                connection.execute(
                    text(
                        "DELETE FROM role_capabilities "
                        "WHERE role_id = :role_id AND capability_key = :capability_key"
                    ),
                    {
                        "role_id": f"builtin:{role.value}",
                        "capability_key": capability_key,
                    },
                )
    config = _alembic_config(db_path)
    command.stamp(config, _PREVIOUS)

    command.upgrade(config, _REVISION)

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM roles")).scalar_one() == 3
        assert connection.execute(text("SELECT count(*) FROM role_capabilities")).scalar_one() == 44
        assert connection.execute(
            text("SELECT state_id, revision FROM authorization_state")
        ).one() == (1, 1)
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _REVISION
        )


def test_0031_accepts_exact_known_forward_bootstrap_seed(tmp_path: Path) -> None:
    db_path = tmp_path / "formal-rbac-forward-create-all.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _init_pre_super_admin_bootstrap(engine)
    config = _alembic_config(db_path)
    command.stamp(config, _PREVIOUS)

    command.upgrade(config, _REVISION)

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM role_capabilities")).scalar_one() == 47
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _REVISION
        )


def test_0031_rejects_unknown_forward_bootstrap_binding(tmp_path: Path) -> None:
    db_path = tmp_path / "formal-rbac-unknown-forward-create-all.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _init_pre_super_admin_bootstrap(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO role_capabilities "
                "(role_id, capability_key, assigned_at, assigned_by, reason) "
                "VALUES ('builtin:admin', 'unknown.future.capability', "
                ":assigned_at, 'test', 'must fail closed')"
            ),
            {"assigned_at": "2026-08-31 00:00:00"},
        )
    config = _alembic_config(db_path)
    command.stamp(config, _PREVIOUS)

    with pytest.raises(RuntimeError, match="does not match the frozen bootstrap seed"):
        command.upgrade(config, _REVISION)


def test_0031_rejects_current_super_admin_seed_as_historical_bootstrap(tmp_path: Path) -> None:
    db_path = tmp_path / "formal-rbac-current-create-all.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    config = _alembic_config(db_path)
    command.stamp(config, _PREVIOUS)

    with pytest.raises(RuntimeError, match="does not match the frozen bootstrap seed"):
        command.upgrade(config, _REVISION)

    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _PREVIOUS
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM roles WHERE role_id = 'builtin:super_admin'")
            ).scalar_one()
            == 1
        )


@pytest.mark.parametrize("unsafe_change", ["custom", "multi", "projection"])
def test_0031_downgrade_refuses_lossy_rbac_state(
    tmp_path: Path,
    unsafe_change: str,
) -> None:
    db_path = tmp_path / f"unsafe-downgrade-{unsafe_change}.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    _insert_legacy_users(engine, ("admin",))
    command.upgrade(config, _REVISION)

    with engine.begin() as connection:
        if unsafe_change == "custom":
            connection.execute(
                text(
                    "INSERT INTO roles "
                    "(role_id, role_key, name, description, role_type, status, protected, "
                    "version, created_at, created_by, updated_at, updated_by) VALUES "
                    "('custom:reviewer', 'custom-reviewer', 'Reviewer', '', 'CUSTOM', "
                    "'ACTIVE', 0, 1, :now, 'test', :now, 'test')"
                ),
                {"now": "2026-08-25 00:00:00"},
            )
        elif unsafe_change == "multi":
            connection.execute(
                text(
                    "INSERT INTO user_role_assignments "
                    "(assignment_id, user_id, role_id, valid_from, valid_until, assigned_by, "
                    "assign_reason, created_at, updated_at) VALUES "
                    "('second-role', 'user-admin', 'builtin:analyst', :now, NULL, "
                    "'test', 'second role', :now, :now)"
                ),
                {"now": "2026-08-25 00:00:00"},
            )
        else:
            connection.execute(text("UPDATE users SET role='analyst' WHERE user_id='user-admin'"))

    with pytest.raises(RuntimeError, match="downgrade"):
        command.downgrade(config, _PREVIOUS)

    assert _RBAC_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            _REVISION
        )


def _init_pre_super_admin_bootstrap(engine) -> None:
    # These fixtures represent the three-role bootstrap accepted by 0031.
    # Remove the later 0043 role and 0057 reader model use so this fixture keeps
    # representing 0031's historical bootstrap, rather than broadening its gate.
    init_db(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM role_capabilities WHERE capability_key='network.external_model.use' "
                "AND role_id IN ('builtin:viewer', 'builtin:analyst')"
            )
        )
        connection.execute(
            text("DELETE FROM role_capabilities WHERE role_id = 'builtin:super_admin'")
        )
        connection.execute(text("DELETE FROM roles WHERE role_id = 'builtin:super_admin'"))


def _insert_legacy_users(engine, roles: tuple[str, ...]) -> None:
    with engine.begin() as connection:
        for role in roles:
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(user_id, username, display_name, role, password_hash, is_active, "
                    "must_change_password, failed_login_count, created_at, updated_at, "
                    "created_by, timezone, language) VALUES "
                    "(:user_id, :username, :username, :role, 'hash', 1, 0, 0, "
                    ":now, :now, NULL, 'Asia/Shanghai', 'zh-CN')"
                ),
                {
                    "user_id": f"user-{role}",
                    "username": f"user-{role}",
                    "role": role,
                    "now": "2026-08-25 00:00:00",
                },
            )


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    script_location = Path(__file__).resolve().parents[2] / "alembic"
    config.set_main_option("script_location", str(script_location))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
