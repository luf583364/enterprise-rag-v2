from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.infrastructure.persistence.db import make_engine


def test_report_snapshot_v4_migration_upgrade_downgrade_and_indexes(tmp_path: Path) -> None:
    db_path = tmp_path / "report-v4-migration.db"
    config = _config(db_path)

    command.upgrade(config, "head")

    inspector = inspect(make_engine(f"sqlite:///{db_path}"))
    columns = {item["name"] for item in inspector.get_columns("report_snapshot_v4_records")}
    indexes = {item["name"] for item in inspector.get_indexes("report_snapshot_v4_records")}
    assert {
        "report_snapshot_id",
        "revision",
        "series_key",
        "idempotency_key",
        "snapshot_payload_json",
        "canonical_html",
        "supersedes_report_snapshot_id",
        "is_latest",
        "is_archived",
        "runtime_retry_metadata_json",
    }.issubset(columns)
    assert {
        "ix_report_snapshot_v4_series_revision",
        "ix_report_snapshot_v4_owner_created",
        "uq_report_snapshot_v4_latest_series",
    }.issubset(indexes)
    assert "report_snapshot_v4_request_links" in inspector.get_table_names()
    link_columns = {
        item["name"] for item in inspector.get_columns("report_snapshot_v4_request_links")
    }
    assert {
        "request_id",
        "actor_id",
        "report_snapshot_id",
        "report_snapshot_revision",
        "report_snapshot_hash",
        "associated_at",
    } == link_columns
    assert "ix_report_snapshot_v4_request_link_snapshot" in {
        item["name"] for item in inspector.get_indexes("report_snapshot_v4_request_links")
    }

    command.downgrade(config, "20260908_0037")
    assert (
        "report_snapshot_v4_records"
        not in inspect(make_engine(f"sqlite:///{db_path}")).get_table_names()
    )
    command.upgrade(config, "head")


def test_report_snapshot_v4_migration_refuses_lossy_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "report-v4-nonempty.db"
    config = _config(db_path)
    command.upgrade(config, "head")
    engine = make_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO report_snapshot_v4_records "
            "(report_snapshot_id, revision, series_key, idempotency_key, report_family, "
            "period_granularity, period_mode, period_start, period_end_exclusive, "
            "created_by, created_at, data_as_of, snapshot_payload_json, content_hash, "
            "canonical_html, canonical_html_sha256, template_id, template_version, "
            "renderer_version, status, is_latest, is_archived, runtime_retry_metadata_json) "
            "VALUES ('report-1', 1, :digest, :idem, 'sales_standard_v1', 'month', "
            "'completed', '2026-08-01T00:00:00+08:00', '2026-09-01T00:00:00+08:00', "
            "'actor-1', '2026-09-08T00:00:00+08:00', '2026-09-01T00:00:00+08:00', "
            "'{}', :digest, X'31', :digest, 'template-1', '1', 'renderer-1', "
            "'generated', 1, 0, '{}')",
            {"digest": "a" * 64, "idem": "b" * 64},
        )

    with pytest.raises(RuntimeError, match="nonempty ReportSnapshotV4"):
        command.downgrade(config, "20260908_0037")


def _config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return config
