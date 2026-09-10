# ReportScheduleV1 and ReportRunV1

`report-schedule.v1` is one immutable revision of an organization-owned recurring report plan. It freezes the accountable owner, a published definition revision, template revision, effective recipient revision, timezone, typed recurrence, readiness deadline, bounded retry policy, and `latest_only` backfill policy.

The recurrence is a validated `daily`, `weekly`, or `monthly` domain value with local time and the matching weekday or day-of-month selector. Raw cron text is not accepted. Schedule states are `draft`, `active`, `paused`, `suspended`, and `archived`.

An active revision requires a `report-schedule-confirmation.v1` artifact that binds the same definition and template revisions and a V4 preview snapshot. A template upgrade therefore needs a new schedule revision and a new matching preview confirmation.

`report-run.v1` freezes the owner, organization, definition, recipient revision, locale, timezone, currency, and one completed nominal day/week/month. Run states are `planned`, `waiting_for_data`, `running`, `generated`, `delayed`, `failed`, and `cancelled`. Only `generated` carries a `report-snapshot.v4` reference. Delivery state is deliberately absent from the run.

Every coordinator attempt must re-resolve authorization, source scope, profile, template, and owner status. These contracts do not grant access and do not permit the scheduler to query data directly.

The server derives the latest due completed period from the active schedule revision, its activation time, timezone, and recurrence. Startup recovery scans persisted active schedules and persisted runs with `latest_only` semantics. The backfill command accepts only the expected schedule revision; clients cannot submit nominal periods, including future or not-yet-due periods.

Each scheduled Query Routing request ID is deterministically derived from the exact schedule ref, definition ref, and nominal period. The QueryEnvelope, RoutePlan request ref, and memory-free ContextPacket must carry that same identity or the adapter rejects the invocation before execution.
