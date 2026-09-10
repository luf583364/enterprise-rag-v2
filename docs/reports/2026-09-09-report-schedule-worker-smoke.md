# Report schedule worker long-running smoke — 2026-09-09

## Result

`PASSED`. The real `ReportScheduleWorker.run()` loop ran for `300.016` seconds
against isolated SQLite state. It used two worker instances around an explicit
stop/restart boundary and retained one persisted nominal-period run.

The machine-readable record is
`docs/reports/2026-09-09-report-schedule-worker-smoke.json` (SHA-256
`bc91a7b47596729e0e8fbdb5c1a43f220495956d9d78905274702a224cc697a7`).

## Reproduction

Run from the repository root:

```powershell
python scripts/reporting/run_report_schedule_worker_smoke.py `
  --duration-seconds 300 `
  --interval-seconds 1 `
  --output docs/reports/2026-09-09-report-schedule-worker-smoke.json
```

The successful invocation took `312.406` seconds including migration, stop
checks, restart, cancellation, failure, and cleanup. Each scenario created a
temporary SQLite database, upgraded it through the sole Alembic head
`20260909_0042`, and deleted it after closing its connection pool. The script
did not read or modify `data/app.db`.

## Observed evidence

| Check | Observation |
| --- | --- |
| Real worker duration | `150.016s + 150.000s = 300.016s` |
| Persisted state advancement | run ended `generated`, revision `3` |
| Duplicate prevention | one run persisted; five-layer fixture invoked once |
| Stop | no coordinator calls after `stop()` during the stop observation window |
| Restart | a new coordinator and worker reused the same SQLite state and run ID |
| Cancellation | persisted `cancelled` / `SMOKE_CANCELLED`; zero delivery calls; no snapshot ref |
| Runtime failure | persisted `failed` / `CORE_EVIDENCE_MISSING`; zero delivery calls; no snapshot ref |

The persisted run ID was
`scheduled-run:f89f53411f14379d7c6c8bd1b29b0cc389728b51` before and after
restart.

## Evidence boundary

This is a local control-plane smoke, not a production end-to-end run. It uses
the real worker loop, `ReportScheduleCoordinator`,
`SqliteReportScheduleStore`, and Alembic migrations. Authorization, routing,
readiness, five-layer report generation, delivery, and status notices use the
existing focused-test fixture from
`apps/api/app/tests/test_report_schedule_coordinator.py`. The injected clock
makes one completed sales daily period due while wall time controls the actual
five-minute worker lifetime.

No real account received capabilities. Production Oracle access and production
in-app transport were not invoked. The generated-run portion proves one
persisted run and one generation across restart; it does not independently
prove production delivery idempotence. Cancellation and core failure each
prove that the coordinator never invoked even the fixture delivery port.

The smoke did not enable or generate the logistics family. Logistics
four-format acceptance remains pending the Owner's exact source, status, unit,
and sentinel decisions.
