from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.infrastructure.persistence.db import make_engine


def test_0026_creates_only_private_immutable_catalog_storage(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    config = _config(db_path)
    command.upgrade(config, "20260815_0025")

    command.upgrade(config, "20260816_0026")

    engine = make_engine(f"sqlite:///{db_path}")
    inspector = inspect(engine)
    assert "private_server_citation_catalogs" in inspector.get_table_names()
    assert {
        "catalog_id",
        "schema_version",
        "evidence_bundle_id",
        "evidence_bundle_revision",
        "evidence_bundle_hash",
        "catalog_hash",
        "created_at",
        "retain_until",
        "payload_json",
    } == {column["name"] for column in inspector.get_columns("private_server_citation_catalogs")}
    with engine.connect() as connection:
        triggers = set(
            connection.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='trigger' AND tbl_name='private_server_citation_catalogs'"
                )
            ).scalars()
        )
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert triggers == {
        "trg_private_server_citation_catalogs_immutable_update",
        "trg_private_server_citation_catalogs_immutable_delete",
    }
    assert revision == "20260816_0026"

    # The assertions above intentionally freeze the historical 0026 boundary.
    # Alembic's ``check`` command requires the database to be at the repository
    # head, so advance this temporary database through later additive revisions
    # before checking the current metadata.
    command.upgrade(config, "head")
    command.check(config)


def test_0026_empty_downgrade_round_trip_and_retained_data_refusal(tmp_path: Path) -> None:
    empty_path = tmp_path / "empty-round-trip.db"
    empty_config = _config(empty_path)
    command.upgrade(empty_config, "20260816_0026")
    command.downgrade(empty_config, "20260815_0025")
    assert (
        "private_server_citation_catalogs"
        not in inspect(make_engine(f"sqlite:///{empty_path}")).get_table_names()
    )
    command.upgrade(empty_config, "20260816_0026")

    retained_path = tmp_path / "retained.db"
    retained_config = _config(retained_path)
    command.upgrade(retained_config, "20260816_0026")
    engine = make_engine(f"sqlite:///{retained_path}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO private_server_citation_catalogs "
                "(catalog_id, schema_version, evidence_bundle_id, evidence_bundle_revision, "
                "evidence_bundle_hash, catalog_hash, created_at, retain_until, payload_json) "
                "VALUES ('catalog-1', 'server-citation-catalog.v1', 'bundle-1', 1, :hash, "
                ":hash, '2026-08-16T00:00:00+00:00', '2027-08-11T00:00:00+00:00', '{}')"
            ),
            {"hash": "a" * 64},
        )

    with pytest.raises(RuntimeError, match="private Citation catalog|retained"):
        command.downgrade(retained_config, "20260815_0025")

    assert "private_server_citation_catalogs" in inspect(engine).get_table_names()


def _config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
