from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.infrastructure.persistence.db import make_engine


_PREVIOUS = "20260828_0034"
_REVISION = "20260831_0035"


def test_0035_adds_explicit_api_boundary_capabilities_and_revision(tmp_path: Path) -> None:
    db_path = tmp_path / "api-boundary-capabilities.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")

    before_revision = _authorization_revision(engine)
    assert _bindings(engine) == set()

    command.upgrade(config, _REVISION)

    assert _bindings(engine) == {
        ("admin", "business.analytics.execute"),
        ("admin", "system.badcase.read"),
        ("analyst", "business.analytics.execute"),
    }
    assert _authorization_revision(engine) == before_revision + 1

    command.downgrade(config, _PREVIOUS)
    assert _bindings(engine) == set()
    assert _authorization_revision(engine) == before_revision + 2

    command.upgrade(config, _REVISION)
    assert _bindings(engine) == {
        ("admin", "business.analytics.execute"),
        ("admin", "system.badcase.read"),
        ("analyst", "business.analytics.execute"),
    }
    assert _authorization_revision(engine) == before_revision + 3


def test_0035_downgrade_preserves_preexisting_custom_binding(tmp_path: Path) -> None:
    db_path = tmp_path / "api-boundary-custom-binding.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PREVIOUS)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO role_capabilities "
                "(role_id, capability_key, assigned_at, assigned_by, reason) "
                "VALUES ('builtin:analyst', 'business.analytics.execute', "
                ":assigned_at, 'owner', 'preexisting owner decision')"
            ),
            {"assigned_at": "2026-08-30 00:00:00"},
        )

    command.upgrade(config, _REVISION)
    command.downgrade(config, _PREVIOUS)

    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT assigned_by FROM role_capabilities "
                "WHERE role_id='builtin:analyst' "
                "AND capability_key='business.analytics.execute'"
            )
        ).one()
    assert row == ("owner",)


def _bindings(engine) -> set[tuple[str, str]]:
    with engine.connect() as connection:
        return set(
            connection.execute(
                text(
                    "SELECT r.role_key, rc.capability_key FROM role_capabilities rc "
                    "JOIN roles r ON r.role_id = rc.role_id "
                    "WHERE rc.capability_key IN "
                    "('business.analytics.execute', 'system.badcase.read')"
                )
            ).all()
        )


def _authorization_revision(engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                text("SELECT revision FROM authorization_state WHERE state_id=1")
            ).scalar_one()
        )


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
