import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command

from app.prepare_database import (
    check_integrity,
    local_database_path,
    migration_config,
    migration_lock,
    prepare_database,
    revisions,
)


def old_database(tmp_path: Path) -> Path:
    database = tmp_path / "state.db"
    command.upgrade(migration_config(database), "20260909_0042")
    return database


@pytest.mark.parametrize("layout", ["early", "current", "unverifiable"])
def test_upgrade_purge_receipt_layouts(tmp_path, layout):
    database = tmp_path / "purge.db"
    # Minimal snapshots of both published layouts, independent of the current 0063 DDL.
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE knowledge_base_purges (kb_id TEXT PRIMARY KEY)")
        if layout == "current":
            conn.execute("ALTER TABLE knowledge_base_purges ADD COLUMN file_stamps JSON NOT NULL")
            conn.execute("INSERT INTO knowledge_base_purges VALUES ('k', ?)", ('["original"]',))
        elif layout == "unverifiable":
            conn.execute("INSERT INTO knowledge_base_purges VALUES ('k')")
        conn.commit()
    command.stamp(migration_config(database), "20261216_0063")
    assert prepare_database(database, check_only=True)["state"] == "needs_upgrade"
    if layout == "unverifiable":
        before = database.read_bytes()
        with pytest.raises(RuntimeError, match="lack file stamps"):
            prepare_database(database)
        assert database.read_bytes() == before
        return
    result = prepare_database(database)
    assert revisions(Path(result["backup"])) == ("20261216_0063",)
    with closing(sqlite3.connect(database)) as conn:
        columns = conn.execute("PRAGMA table_info(knowledge_base_purges)").fetchall()
        assert [(row[2], row[3]) for row in columns if row[1] == "file_stamps"] == [("JSON", 1)]
        if layout == "current":
            row = conn.execute("SELECT file_stamps FROM knowledge_base_purges").fetchone()
            assert row == ('["original"]',)
    assert prepare_database(database)["state"] == "current"


def test_check_is_read_only_then_upgrade_backs_up_and_repeated_start_is_noop(tmp_path):
    database = old_database(tmp_path)
    before = database.read_bytes()
    assert prepare_database(database, check_only=True)["state"] == "needs_upgrade"
    assert database.read_bytes() == before
    assert not (tmp_path / "backups").exists()
    result = prepare_database(database)
    assert result["state"] == "updated"
    assert revisions(database) == (result["head"],)
    backup = Path(result["backup"])
    assert revisions(backup) == ("20260909_0042",)
    check_integrity(backup)
    with patch("app.prepare_database.command.upgrade") as upgrade:
        assert prepare_database(database)["state"] == "current"
        upgrade.assert_not_called()
    assert len(list(backup.parent.glob("*.db"))) == 1


def test_rehearsal_failure_never_changes_original(tmp_path):
    database = old_database(tmp_path)
    before = database.read_bytes()
    with patch(
        "app.prepare_database.command.upgrade", side_effect=RuntimeError("rehearsal failed")
    ):
        with pytest.raises(RuntimeError, match="rehearsal failed"):
            prepare_database(database)
    assert database.read_bytes() == before
    assert list((tmp_path / "backups/startup").glob("*.db"))


def test_backup_failure_never_starts_migration(tmp_path):
    database = old_database(tmp_path)
    (tmp_path / "backups").write_text("not a directory")
    with patch("app.prepare_database.command.upgrade") as upgrade:
        with pytest.raises(OSError):
            prepare_database(database)
        upgrade.assert_not_called()


def test_empty_database_is_initialized_through_migrations(tmp_path):
    database = tmp_path / "new.db"
    result = prepare_database(database)
    assert result["state"] == "updated"
    assert result["backup"] is None
    assert revisions(database) == (result["head"],)


def test_unversioned_existing_database_is_not_stamped(tmp_path):
    database = tmp_path / "old.db"
    with sqlite3.connect(database) as connection:
        connection.execute("create table important_data(value text)")
    with pytest.raises(RuntimeError, match="no Alembic revision"):
        prepare_database(database)


def test_unknown_revision_and_multiple_heads_are_rejected(tmp_path):
    database = tmp_path / "future.db"
    with sqlite3.connect(database) as connection:
        connection.execute("create table alembic_version(version_num text)")
        connection.execute("insert into alembic_version values ('future_revision')")
    with pytest.raises(Exception, match="future_revision"):
        prepare_database(database)
    with patch("app.prepare_database.ScriptDirectory.from_config") as scripts:
        scripts.return_value.get_heads.return_value = ["one", "two"]
        with pytest.raises(RuntimeError, match="one Alembic head"):
            prepare_database(database)


def test_concurrent_preparation_is_rejected_and_lock_is_released(tmp_path):
    database = tmp_path / "state.db"
    with migration_lock(database):
        with pytest.raises(OSError):
            with migration_lock(database):
                pytest.fail("Second migration acquired the lock")
    with migration_lock(database):
        pass


@pytest.mark.parametrize(
    "url", ["postgresql://localhost/db", "sqlite:///:memory:", "sqlite:///x?mode=ro"]
)
def test_automatic_migration_rejects_remote_or_nonfile_database(url):
    with pytest.raises(RuntimeError, match="local SQLite"):
        local_database_path(url)
