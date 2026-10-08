"""Local development bootstrap; never runs during API import or a request."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from app.core.config import get_settings

API_ROOT = Path(__file__).resolve().parents[1]


def migration_config(database: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(API_ROOT / "alembic"))
    config.set_main_option(
        "sqlalchemy.url", ("sqlite:///" + database.as_posix()).replace("%", "%%")
    )
    return config


def local_database_path(url: str) -> Path:
    parsed = make_url(url)
    if (
        parsed.get_backend_name() != "sqlite"
        or not parsed.database
        or parsed.database == ":memory:"
        or parsed.query
    ):
        raise RuntimeError(
            "Automatic development migrations require a file-backed local SQLite database."
        )
    return Path(parsed.database).resolve()


def revisions(database: Path) -> tuple[str, ...]:
    if not database.exists():
        return ()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if tables and "alembic_version" not in tables:
            raise RuntimeError(
                "Existing database has no Alembic revision; refusing an implicit stamp."
            )
        if "alembic_version" not in tables:
            return ()
        return tuple(
            sorted(row[0] for row in connection.execute("SELECT version_num FROM alembic_version"))
        )


@contextmanager
def migration_lock(database: Path):
    database.parent.mkdir(parents=True, exist_ok=True)
    with database.with_suffix(database.suffix + ".startup.lock").open("a+b") as lock:
        lock.seek(0, 2)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def check_integrity(database: Path) -> None:
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise RuntimeError("SQLite integrity check failed.")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("SQLite foreign key check failed.")


def prepare_database(database: Path, *, check_only: bool = False) -> dict:
    config = migration_config(database)
    scripts = ScriptDirectory.from_config(config)
    heads = scripts.get_heads()
    if len(heads) != 1:
        raise RuntimeError("Expected one Alembic head; resolve migration branches before startup.")
    head = heads[0]
    with migration_lock(database):
        current = revisions(database)
        if len(current) > 1:
            raise RuntimeError("Multiple database revisions require explicit repair.")
        if current:
            scripts.get_revision(current[0])  # Unknown/ahead versions must fail, never downgrade.
        result = {"current": list(current), "head": head, "state": "current"}
        if current == (head,):
            return result
        if check_only:
            return {**result, "state": "needs_upgrade"}

        backup = None
        if database.exists():
            backup_dir = database.parent / "backups" / "startup"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            backup = backup_dir / f"{database.stem}-{stamp}.db"
            deadline = time.monotonic() + 60

            def progress(_status: int, _remaining: int, _total: int) -> None:
                if time.monotonic() > deadline:
                    raise TimeoutError("Database backup exceeded 60 seconds.")

            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(backup)) as target:
                    source.backup(target, pages=1024, progress=progress)
            check_integrity(backup)
            print(f"Database backup: {backup}", flush=True)
            rehearsal = backup.with_suffix(".rehearsal.db")
            shutil.copyfile(backup, rehearsal)
            command.upgrade(migration_config(rehearsal), head)
            check_integrity(rehearsal)
            if revisions(rehearsal) != (head,):
                raise RuntimeError("Migration rehearsal did not reach the expected head.")
            rehearsal.unlink()
        try:
            command.upgrade(config, head)
            check_integrity(database)
            if revisions(database) != (head,):
                raise RuntimeError("Database did not reach the expected head.")
        except Exception as exc:
            raise RuntimeError(
                f"Migration failed; API startup blocked. Preserved backup: {backup}"
            ) from exc
        return {**result, "state": "updated", "backup": str(backup) if backup else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = prepare_database(
        local_database_path(get_settings().database_url), check_only=args.check
    )
    print(json.dumps(result), flush=True)
    return 10 if result["state"] == "needs_upgrade" else 0


if __name__ == "__main__":
    raise SystemExit(main())
