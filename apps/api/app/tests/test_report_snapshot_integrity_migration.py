from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, Table, select

from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.tests._report_export_fixtures import sample_snapshot


_PRE_V3_REVISION = "20260821_0029"
_HEAD_REVISION = "20260908_0037"


def test_pre_v3_report_survives_upgrade_downgrade_and_reupgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "report-history-migration.db"
    config = _alembic_config(db_path)
    command.upgrade(config, _PRE_V3_REVISION)
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    snapshot = sample_snapshot()
    legacy_table = Table(
        "report_snapshots",
        MetaData(),
        autoload_with=engine,
    )
    payload = snapshot.model_dump(mode="json")
    values = {
        "report_id": snapshot.report_id,
        "report_type": snapshot.report_type,
        "period_type": snapshot.period_type,
        "period_start": snapshot.period_start.isoformat(),
        "period_end": snapshot.period_end.isoformat(),
        "data_as_of": snapshot.data_as_of.isoformat(),
        "template_id": snapshot.template_id,
        "template_version": snapshot.template_version,
        "metrics_snapshot_json": payload["metrics_snapshot"],
        "charts_snapshot_json": payload["charts_snapshot"],
        "tables_snapshot_json": payload["tables_snapshot"],
        "narrative": snapshot.narrative,
        "source_query_ids_json": list(snapshot.source_query_ids),
        "narratives_snapshot_json": payload["narratives_snapshot"],
        "plans_snapshot_json": payload["plans_snapshot"],
        "detail_projection_json": payload["detail_projection"],
        "source_snapshot_json": payload["source_snapshot"],
        "metric_versions_json": payload["metric_versions"],
        "trace_id": snapshot.trace_id,
        "release_id": snapshot.release_id,
        "workspace_mode": snapshot.workspace_mode,
        "created_at": snapshot.created_at.isoformat(),
        "created_by": snapshot.created_by,
        "created_by_role": snapshot.created_by_role,
        "status": snapshot.status,
        "export_artifacts_json": dict(snapshot.export_artifacts),
        "content_hash": snapshot.content_hash,
        "is_latest": snapshot.is_latest,
    }
    with engine.begin() as connection:
        connection.execute(legacy_table.insert().values(**values))

    command.upgrade(config, _HEAD_REVISION)
    restored = SqliteReportStore(make_session_factory(engine)).get_snapshot(snapshot.report_id)
    assert restored == snapshot

    command.downgrade(config, _PRE_V3_REVISION)
    downgraded_table = Table(
        "report_snapshots",
        MetaData(),
        autoload_with=engine,
    )
    with engine.connect() as connection:
        assert (
            connection.scalar(
                select(downgraded_table.c.report_id).where(
                    downgraded_table.c.report_id == snapshot.report_id
                )
            )
            == snapshot.report_id
        )

    command.upgrade(config, _HEAD_REVISION)
    restored_again = SqliteReportStore(make_session_factory(engine)).get_snapshot(
        snapshot.report_id
    )
    assert restored_again == snapshot


def _alembic_config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return config
