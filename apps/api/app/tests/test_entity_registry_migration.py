from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.infrastructure.persistence.db import make_engine


def _config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config


def test_entity_registry_migration_is_additive_and_release_snapshot_is_immutable(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "entity-registry-migration.db"
    config = _config(db_path)

    command.upgrade(config, "20260812_0022")
    before = inspect(make_engine(f"sqlite:///{db_path.as_posix()}")).get_table_names()
    assert "entity_registry_releases" not in before

    command.upgrade(config, "head")
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    table_names = inspect(engine).get_table_names()
    assert {
        "entity_registry_drafts",
        "entity_registry_releases",
        "entity_registry_runtime_pointer",
        "entity_registry_audit",
    } <= set(table_names)

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO entity_registry_releases "
                "(release_id, release_version, content_sha256, entity_content_version, snapshot_json, idempotency_key, "
                "published_at, published_by, change_summary) VALUES "
                "('release-1', 1, :hash, 'bindings-v1', :snapshot, 'key-1', '2026-08-13T00:00:00+00:00', 'admin', '')"
            ),
            {"hash": "a" * 64, "snapshot": "{}"},
        )
    with pytest.raises(IntegrityError, match="immutable"):
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE entity_registry_releases SET change_summary = 'changed'")
            )

    command.downgrade(config, "20260812_0022")
    after = inspect(make_engine(f"sqlite:///{db_path.as_posix()}")).get_table_names()
    assert "entity_registry_releases" not in after
