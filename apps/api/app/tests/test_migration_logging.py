"""Alembic commands must not silence application audit delivery alarms."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config


def test_migration_preserves_preexisting_application_loggers(tmp_path, monkeypatch):
    # These exist before Alembic when a migration runs in the API/test process.
    loggers = [
        logging.getLogger("app.application.data_services.db_service"),
        logging.getLogger("app.application.observability.outbox_worker"),
    ]
    for logger in loggers:
        monkeypatch.setattr(logger, "disabled", False)

    api_root = Path(__file__).resolve().parents[2]
    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'state.db'}")
    command.current(config)

    assert all(not logger.disabled for logger in loggers)
