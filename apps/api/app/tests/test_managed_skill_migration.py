from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import FeatureFlags
from app.infrastructure.persistence.db import make_engine


def test_managed_skill_migration_preserves_existing_state_and_refuses_data_loss(tmp_path):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'skills.db'}")
    command.upgrade(config, "20261022_0058")
    engine = make_engine(config.get_main_option("sqlalchemy.url"))
    before = set(inspect(engine).get_table_names())
    command.upgrade(config, "20261022_0059")
    added = set(inspect(engine).get_table_names()) - before
    assert added == {
        "managed_skills",
        "managed_skill_versions",
        "managed_skill_package_files",
        "managed_skill_grants",
        "managed_skill_runs",
    }
    assert inspect(engine).get_unique_constraints("managed_skill_runs")[0]["column_names"] == [
        "actor_id",
        "workspace_id",
        "session_id",
        "idempotency_key",
    ]
    command.downgrade(config, "20261022_0058")
    command.upgrade(config, "20261022_0059")
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO managed_skills VALUES ('retained',1,'{}')")
    with pytest.raises(RuntimeError, match="retain skill versions"):
        command.downgrade(config, "20261022_0058")


def test_skill_flags_have_safe_code_defaults(monkeypatch):
    monkeypatch.delenv("FF_V2_MANAGED_SKILLS_V1", raising=False)
    monkeypatch.delenv("FF_V2_OFFICE_SKILL_EXECUTION_V1", raising=False)
    flags = FeatureFlags(_env_file=None)
    assert not flags.managed_skills_v1 and not flags.office_skill_execution_v1
