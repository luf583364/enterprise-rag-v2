from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from app.application.report_service import ReportService, SmokeAnalyticsPlanExecutor
from app.domain.reporting.snapshot import ReportRequest, snapshot_content_hash
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
SMOKE_DB = Path(__file__).resolve().parents[2] / "data" / "sales_smoke.db"


def test_generate_snapshot_and_content_hash(tmp_path):
    service, _ = _service(tmp_path)

    snapshot = service.generate(_request())

    assert snapshot.period_start.isoformat() == "2025-12-01"
    assert snapshot.period_end.isoformat() == "2025-12-31"
    assert snapshot.data_as_of.tzinfo is not None
    assert snapshot.data_as_of.utcoffset() == timedelta(hours=8)
    assert snapshot.metrics_snapshot[0]["items"][0]["value"] == "33775.89"
    assert snapshot.plans_snapshot
    assert snapshot.detail_projection
    assert snapshot.source_snapshot["source_version"].startswith("sales_smoke.db:sha256:")
    assert snapshot.metric_versions["sales_amount_total"].startswith("ready:")
    assert snapshot.trace_id.startswith("report-trace-")
    assert snapshot.content_hash == snapshot_content_hash(
        snapshot.metrics_snapshot,
        snapshot.charts_snapshot,
        snapshot.tables_snapshot,
        snapshot.narrative,
        {
            "plans_snapshot": snapshot.plans_snapshot,
            "detail_projection": snapshot.detail_projection,
            "source_snapshot": snapshot.source_snapshot,
            "metric_versions": snapshot.metric_versions,
            "trace_id": snapshot.trace_id,
        },
    )


def test_regenerate_creates_new_version_without_mutating_old(tmp_path):
    moments = iter(
        [
            datetime(2026, 7, 14, 9, 0, tzinfo=SHANGHAI),
            datetime(2026, 7, 14, 9, 1, tzinfo=SHANGHAI),
        ]
    )
    service, store = _service(tmp_path, clock=lambda: next(moments))
    first = service.generate(_request())
    first_payload = first.model_dump(mode="json")

    second = service.generate(_request())
    first_reloaded = store.get_snapshot(first.report_id)

    assert second.report_id != first.report_id
    assert second.is_latest is True
    assert first_reloaded is not None
    assert first_reloaded.is_latest is False
    assert first_reloaded.content_hash == first_payload["content_hash"]
    assert first_reloaded.metrics_snapshot == first_payload["metrics_snapshot"]


def test_snapshot_survives_store_and_service_restart(tmp_path):
    service, _ = _service(tmp_path)
    snapshot = service.generate(_request())

    restarted, _ = _service(tmp_path)
    restored = restarted.get_report(snapshot.report_id)

    assert restored.model_dump(mode="json") == snapshot.model_dump(mode="json")


def test_supplemental_smoke_data_does_not_change_old_snapshot(tmp_path):
    smoke_copy = tmp_path / "sales_smoke.db"
    shutil.copy2(SMOKE_DB, smoke_copy)
    service, store = _service(tmp_path, smoke_database=smoke_copy)
    old = service.generate(_request())
    old_value = Decimal(old.metrics_snapshot[0]["items"][0]["value"])

    with sqlite3.connect(smoke_copy) as connection:
        source = connection.execute("SELECT * FROM sales_orders LIMIT 1").fetchone()
        columns = [item[1] for item in connection.execute("PRAGMA table_info(sales_orders)")]
        row = dict(zip(columns, source))
        row.update(
            sale_date="2025-12-20",
            order_id="SM2025129999",
            sales_amount="100.00",
            order_status="completed",
        )
        placeholders = ",".join("?" for _ in columns)
        connection.execute(
            f"INSERT INTO sales_orders ({','.join(columns)}) VALUES ({placeholders})",
            [row[column] for column in columns],
        )
        connection.commit()

    new = service.generate(_request())
    new_value = Decimal(new.metrics_snapshot[0]["items"][0]["value"])
    old_reloaded = store.get_snapshot(old.report_id)

    assert old_reloaded is not None
    assert Decimal(old_reloaded.metrics_snapshot[0]["items"][0]["value"]) == old_value
    assert old_reloaded.content_hash == old.content_hash
    assert new_value == old_value + Decimal("100.00")


def test_job_lifecycle_persists_success(tmp_path):
    service, _ = _service(tmp_path)
    job = service.create_job(_request())

    assert job.status == "pending"
    service.run_job(job.job_id)

    completed = service.get_job(job.job_id)
    assert completed.status == "succeeded"
    assert completed.report_id is not None
    assert service.get_report(completed.report_id).status == "ready"


def _service(tmp_path, *, clock=None, smoke_database=SMOKE_DB):
    database_url = f"sqlite:///{(tmp_path / 'reports.db').as_posix()}"
    engine = make_engine(database_url)
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))
    service = ReportService(
        store,
        analytics=SmokeAnalyticsPlanExecutor(smoke_database),
        release_id="release-test",
        clock=clock or (lambda: datetime(2026, 7, 14, 9, 0, tzinfo=SHANGHAI)),
    )
    return service, store


def _request() -> ReportRequest:
    return ReportRequest(
        report_type="sales_summary",
        period_type="month",
        anchor_date="2025-12-31",
        requested_by="owner",
        requested_by_role="system",
    )
