from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.infrastructure.persistence.db import make_engine


def test_0036_adds_and_removes_chat_attachment_job_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "chat-attachment-jobs.db"
    api_root = Path(__file__).resolve().parents[2]
    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(config, "20260831_0035")
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")

    command.upgrade(config, "20260908_0036")
    assert {"chat_attachment_jobs", "chat_attachment_job_events"}.issubset(
        inspect(engine).get_table_names()
    )

    command.downgrade(config, "20260831_0035")
    assert "chat_attachment_jobs" not in inspect(engine).get_table_names()
