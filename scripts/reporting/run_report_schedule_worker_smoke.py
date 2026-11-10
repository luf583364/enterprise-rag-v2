#!/usr/bin/env python3
"""Run the real schedule worker against an isolated, migrated SQLite store."""

from __future__ import annotations

import argparse
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Any, Callable

from alembic import command
from alembic.config import Config


REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
for path in (REPO_ROOT, API_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.application.reporting.report_schedule_worker import ReportScheduleWorker  # noqa: E402
from app.tests.test_report_schedule_coordinator import (  # noqa: E402
    NOW,
    _Fixture as ScheduleFixture,
    _fixture as schedule_fixture,
)


ALEMBIC_HEAD = "20260909_0042"
ORGANIZATION_ID = "org-1"
SCHEDULE_ID = "schedule-1"


def _upgrade_isolated_database(directory: Path) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    database_path = directory / "schedule.db"
    config = Config()
    config.set_main_option("script_location", str(API_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    with sqlite3.connect(database_path) as connection:
        revision = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
    if revision is None or revision[0] != ALEMBIC_HEAD:
        raise AssertionError(
            f"isolated database is not at {ALEMBIC_HEAD}: {revision!r}"
        )
    return revision[0]


async def _run_for(worker: ReportScheduleWorker, seconds: float) -> float:
    started_at = monotonic()
    task = asyncio.create_task(worker.run())
    try:
        await asyncio.sleep(seconds)
    finally:
        await worker.stop()
        await task
    return monotonic() - started_at


async def _wait_until(
    predicate: Callable[[], bool],
    *,
    timeout_seconds: float = 10.0,
) -> None:
    deadline = monotonic() + timeout_seconds
    while monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("worker did not persist the expected state before timeout")


def _dispose_fixture_database(fixture: ScheduleFixture) -> None:
    fixture.store._sessions.kw["bind"].dispose()  # noqa: SLF001


async def _steady_restart_scenario(
    root: Path,
    *,
    duration_seconds: float,
    interval_seconds: float,
) -> dict[str, Any]:
    directory = root / "steady-restart"
    revision = _upgrade_isolated_database(directory)
    first = schedule_fixture(tmp_path=directory)
    first.clock.value = NOW + timedelta(hours=22)
    first.readiness_statuses.append("ready")

    first_worker = ReportScheduleWorker(
        coordinator=first.coordinator,
        organization_id=ORGANIZATION_ID,
        interval_seconds=interval_seconds,
    )
    first_elapsed = await _run_for(first_worker, duration_seconds / 2)
    calls_after_stop = tuple(first.calls)
    await asyncio.sleep(interval_seconds * 1.25)
    if tuple(first.calls) != calls_after_stop:
        raise AssertionError("stopped worker continued polling")

    first_runs = first.store.list_runs_for_schedule(SCHEDULE_ID)
    if len(first_runs) != 1 or first_runs[0].status != "generated":
        raise AssertionError(f"expected one generated persisted run: {first_runs!r}")

    restarted = ScheduleFixture(
        store=first.store,
        clock=first.clock,
        enabled=True,
        authorization_denial=None,
        runtime_failure=None,
        worker_id="smoke-worker-restarted",
    )
    restarted_worker = ReportScheduleWorker(
        coordinator=restarted.coordinator,
        organization_id=ORGANIZATION_ID,
        interval_seconds=interval_seconds,
    )
    second_elapsed = await _run_for(restarted_worker, duration_seconds / 2)
    restarted_runs = restarted.store.list_runs_for_schedule(SCHEDULE_ID)
    if len(restarted_runs) != 1 or restarted_runs[0].run_id != first_runs[0].run_id:
        raise AssertionError("restart created a duplicate nominal-period run")
    if first.calls.count("five_layer") + restarted.calls.count("five_layer") != 1:
        raise AssertionError("restart regenerated an already generated run")

    evidence = {
        "alembic_revision": revision,
        "worker_running_seconds": round(first_elapsed + second_elapsed, 3),
        "phase_running_seconds": [round(first_elapsed, 3), round(second_elapsed, 3)],
        "persisted_run_count": len(restarted_runs),
        "persisted_run_id": restarted_runs[0].run_id,
        "persisted_run_revision": restarted_runs[0].revision,
        "persisted_run_status": restarted_runs[0].status,
        "five_layer_generation_calls": first.calls.count("five_layer")
        + restarted.calls.count("five_layer"),
        "stopped_worker_stayed_stopped": tuple(first.calls) == calls_after_stop,
        "restart_reused_persisted_run": restarted_runs[0].run_id
        == first_runs[0].run_id,
    }
    _dispose_fixture_database(first)
    return evidence


async def _cancelled_scenario(root: Path, *, interval_seconds: float) -> dict[str, Any]:
    directory = root / "cancelled"
    revision = _upgrade_isolated_database(directory)
    fixture = schedule_fixture(tmp_path=directory, max_attempts=2)
    fixture.clock.value = NOW + timedelta(hours=22)
    fixture.readiness_statuses.append("not_ready")
    worker = ReportScheduleWorker(
        coordinator=fixture.coordinator,
        organization_id=ORGANIZATION_ID,
        interval_seconds=interval_seconds,
    )
    task = asyncio.create_task(worker.run())
    try:
        await _wait_until(
            lambda: (
                bool(fixture.store.list_runs_for_schedule(SCHEDULE_ID))
                and fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0].status
                == "waiting_for_data"
            )
        )
        waiting = fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0]
        fixture.coordinator.cancel(run_id=waiting.run_id, reason_code="SMOKE_CANCELLED")
        await _wait_until(
            lambda: (
                fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0].status
                == "cancelled"
            )
        )
    finally:
        await worker.stop()
        await task
    cancelled = fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0]
    if "delivery" in fixture.calls or cancelled.report_snapshot_ref is not None:
        raise AssertionError("cancelled run reached delivery")
    evidence = {
        "alembic_revision": revision,
        "persisted_run_status": cancelled.status,
        "outcome_reason_code": cancelled.outcome_reason_code,
        "delivery_calls": fixture.calls.count("delivery"),
        "report_snapshot_ref": cancelled.report_snapshot_ref,
    }
    _dispose_fixture_database(fixture)
    return evidence


async def _failed_scenario(root: Path, *, interval_seconds: float) -> dict[str, Any]:
    directory = root / "failed"
    revision = _upgrade_isolated_database(directory)
    fixture = schedule_fixture(
        tmp_path=directory,
        runtime_failure="CORE_EVIDENCE_MISSING",
    )
    fixture.clock.value = NOW + timedelta(hours=22)
    fixture.readiness_statuses.append("ready")
    worker = ReportScheduleWorker(
        coordinator=fixture.coordinator,
        organization_id=ORGANIZATION_ID,
        interval_seconds=interval_seconds,
    )
    task = asyncio.create_task(worker.run())
    try:
        await _wait_until(
            lambda: (
                bool(fixture.store.list_runs_for_schedule(SCHEDULE_ID))
                and fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0].status
                == "failed"
            )
        )
    finally:
        await worker.stop()
        await task
    failed = fixture.store.list_runs_for_schedule(SCHEDULE_ID)[0]
    if "delivery" in fixture.calls or failed.report_snapshot_ref is not None:
        raise AssertionError("failed run reached delivery")
    evidence = {
        "alembic_revision": revision,
        "persisted_run_status": failed.status,
        "outcome_reason_code": failed.outcome_reason_code,
        "delivery_calls": fixture.calls.count("delivery"),
        "report_snapshot_ref": failed.report_snapshot_ref,
    }
    _dispose_fixture_database(fixture)
    return evidence


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    started_at = monotonic()
    with TemporaryDirectory(
        prefix="report-schedule-worker-smoke-", ignore_cleanup_errors=True
    ) as temporary:
        root = Path(temporary)
        steady = await _steady_restart_scenario(
            root,
            duration_seconds=args.duration_seconds,
            interval_seconds=args.interval_seconds,
        )
        cancelled = await _cancelled_scenario(
            root, interval_seconds=args.interval_seconds
        )
        failed = await _failed_scenario(root, interval_seconds=args.interval_seconds)
    evidence = {
        "schema_version": "report-schedule-worker-smoke-v1",
        "result": "passed",
        "elapsed_seconds": round(monotonic() - started_at, 3),
        "configuration": {
            "requested_worker_running_seconds": args.duration_seconds,
            "interval_seconds": args.interval_seconds,
            "database": "temporary isolated SQLite",
            "expected_alembic_head": ALEMBIC_HEAD,
            "report_family": "sales_standard_v1 fixture only",
        },
        "steady_restart": steady,
        "cancelled": cancelled,
        "failed": failed,
        "boundaries": {
            "real": [
                "ReportScheduleWorker.run loop",
                "ReportScheduleCoordinator",
                "SqliteReportScheduleStore",
                "Alembic migrations through 0042",
            ],
            "test_fixture": [
                "authorization",
                "routing",
                "readiness",
                "five-layer report runtime",
                "delivery",
                "status notices",
            ],
            "excluded": [
                "production account capabilities",
                "production Oracle data",
                "production in-app transport",
                "logistics report generation",
                "default data/app.db",
            ],
        },
    }
    if steady["worker_running_seconds"] < args.duration_seconds:
        raise AssertionError("real worker running time was shorter than requested")
    return evidence


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-seconds", type=float, default=300.0)
    parser.add_argument("--interval-seconds", type=float, default=1.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.duration_seconds < 300:
        parser.error("--duration-seconds must be at least 300")
    if args.interval_seconds <= 0 or args.interval_seconds > 60:
        parser.error("--interval-seconds must be within (0, 60]")
    return args


def main() -> int:
    args = _parse_args()
    evidence = asyncio.run(_run(args))
    rendered = json.dumps(evidence, ensure_ascii=False, indent=2)
    if args.output is not None:
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(f"{rendered}\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
