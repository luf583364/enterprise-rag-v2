"""Legacy jobs remain legacy; retained contexts cannot be dropped on rollback."""

from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import inspect, insert, text

from app.infrastructure.persistence.db import make_engine
from app.infrastructure.persistence.tables import SessionRow
from app.tests.test_chat_attachment_jobs_v1 import _record
from app.tests.test_model_access_store import _alembic_config


def test_0048_preserves_legacy_jobs_and_guards_retained_contexts(tmp_path):
    path = tmp_path / "original-job-migration.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260914_0047")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    old = dict(_record(datetime.now(UTC)).__dict__)
    old.pop("source_attachment_ref")
    old.pop("network_context")
    with engine.begin() as db:
        db.execute(
            insert(SessionRow).values(
                session_id="session-a", session_type="dialogue", owner_actor_id="actor-a"
            )
        )
        db.execute(
            text(
                "INSERT INTO chat_attachment_jobs ("
                + ",".join(old)
                + ") VALUES ("
                + ",".join(":" + name for name in old)
                + ")"
            ),
            old,
        )
    command.upgrade(config, "20260914_0048")
    with engine.begin() as db:
        row = db.execute(text("SELECT * FROM chat_attachment_jobs")).mappings().one()
        assert all(row[key] == value for key, value in old.items())
        assert row["source_attachment_ref"] is None and row["network_context_json"] is None
        db.execute(
            text(
                "UPDATE chat_attachment_jobs SET source_attachment_ref='att_saved', network_context_json='{}'"
            )
        )
    with pytest.raises(RuntimeError, match="retained attachment job contexts"):
        command.downgrade(config, "20260914_0047")
    assert "network_context_json" in {
        item["name"] for item in inspect(engine).get_columns("chat_attachment_jobs")
    }
    with engine.begin() as db:
        db.execute(
            text(
                "UPDATE chat_attachment_jobs SET source_attachment_ref=NULL, network_context_json=NULL"
            )
        )
    command.downgrade(config, "20260914_0047")
    assert "network_context_json" not in {
        item["name"] for item in inspect(engine).get_columns("chat_attachment_jobs")
    }
    with engine.connect() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM chat_attachment_jobs")) == 1
    engine.dispose()
