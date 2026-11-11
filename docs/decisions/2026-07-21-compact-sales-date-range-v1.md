# Compact Sales Date Range v1

## Status

Accepted for local validation on 2026-07-21. Customer production activation
requires owner-approved sales date, amount, status and row-policy bindings.

2026-10-26 amendment: ordinary natural-language QueryEnvelope requests use
[the owner-approved trusted request-time reference](2026-10-26-business-relative-time-reference-proposed.md).
This replaces the source-cutoff clock rule below for user calendar intent.
Data coverage, explicit ranges, fixed snapshots and the existing feature flag
remain unchanged; this amendment does not authorize new metrics or data access.

## Context

Business users naturally write ranges such as `2020年3月5号-3月10号的销售数据`.
The legacy deterministic resolver required both years and the `日` suffix. If
the compact form reached the generic year parser, it could be widened to the
whole year, which is unsafe and factually different from the request.

## Decision

`FF_V2_COMPACT_DATE_RANGE_V1` gates a deterministic same-year range grammar and
the bounded `销售数据` sales-analysis alias. When enabled, Query Routing creates
an inclusive custom `TimeRange`; Execution uses the existing governed analytics
plan and registered `sales_amount_total` metric. No LLM-generated date or SQL is
accepted.

When disabled, the compact shape fails closed with a missing time range. It
must never fall through to the year-only parser. Existing supported full-date,
month, quarter and year expressions remain unchanged.

## Data control and rollback

- The range cannot select a source, metric, role, row policy or field mapping.
- The source cutoff remains the governed source reference date, never wall
  clock time.
- Local validation runs only against the isolated validation snapshot.
- Set the flag to `false` and restart the API to remove the new grammar and
  alias without changing existing analytics plans, logs or trace contracts.
