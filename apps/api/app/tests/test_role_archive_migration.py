from pathlib import Path

import pytest
import yaml
from alembic import command
from sqlalchemy import inspect, text

from app.core.config import FeatureFlags
from app.infrastructure.persistence.db import make_engine
from app.tests._configuration_surface_fixtures import (
    local_application_config,
    local_environment_text,
)
from app.tests.test_resource_authorization_v2_migration import _alembic_config


def test_role_archive_flag_defaults_and_configuration_mirrors(monkeypatch):
    monkeypatch.delenv("FF_V2_ROLE_ARCHIVE_V1", raising=False)
    assert FeatureFlags(_env_file=None).role_archive_v1 is False
    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_ROLE_ARCHIVE_V1=true" in local_environment_text(root)
    assert "FF_V2_ROLE_ARCHIVE_V1=false" in (root / ".env.example").read_text(encoding="utf-8")
    assert local_application_config(root)["feature_flags"]["role_archive_v1"] is True
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"]["role_archive_v1"] is False


def test_role_archive_migration_preserves_roles_and_clean_downgrade(tmp_path):
    path = tmp_path / "archive.db"
    config = _alembic_config(path)
    command.upgrade(config, "20261019_0055")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    with engine.connect() as connection:
        before = [
            dict(row)
            for row in connection.execute(text("SELECT * FROM roles ORDER BY role_id")).mappings()
        ]
    command.upgrade(config, "20261019_0056")
    with engine.connect() as connection:
        after = [
            dict(row)
            for row in connection.execute(text("SELECT * FROM roles ORDER BY role_id")).mappings()
        ]
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    assert [
        {k: v for k, v in row.items() if k not in {"archived_at", "deleted_at"}} for row in after
    ] == before
    assert all(row["archived_at"] is row["deleted_at"] is None for row in after)
    command.downgrade(config, "20261019_0055")
    assert not {"archived_at", "deleted_at"} & {
        c["name"] for c in inspect(engine).get_columns("roles")
    }
    with engine.connect() as connection:
        assert [
            dict(row)
            for row in connection.execute(text("SELECT * FROM roles ORDER BY role_id")).mappings()
        ] == before
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []


@pytest.mark.parametrize("deleted", [False, True])
def test_migration_refuses_to_discard_lifecycle_state(tmp_path, deleted):
    path = tmp_path / "retained.db"
    config = _alembic_config(path)
    command.upgrade(config, "head")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO roles(role_id,role_key,name,description,role_type,status,protected,version,created_at,created_by,updated_at,updated_by,archived_at,deleted_at) VALUES ('archive-test','archive-test','Archive','','CUSTOM','DISABLED',0,1,CURRENT_TIMESTAMP,'test',CURRENT_TIMESTAMP,'test',CURRENT_TIMESTAMP,:deleted)"
            ),
            {"deleted": "2026-10-19" if deleted else None},
        )
    with pytest.raises(RuntimeError, match="Cannot discard role archive/deletion history"):
        command.downgrade(config, "20261019_0055")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "20261019_0056"
        )
