# Shared Relative Time and Report Reuse v1

## Status

Accepted for local validation on 2026-07-21. Customer activation still
requires an owner-approved source cutoff/business calendar and metric binding.

2026-10-26 amendment: the owner approved
[the request-time reference decision](2026-10-26-business-relative-time-reference-proposed.md).
For ordinary natural-language requests entering QueryEnvelope, relative dates
use the trusted received_at in the declared timezone. This supersedes the
source-cutoff reference below for that path; source cutoff still describes
data coverage, and explicit offline references and frozen snapshots remain unchanged.
The historical decision below is retained for provenance, not as a competing clock rule.

## Context

Users express business periods as `上个月`, `去年`, `前年`, `上季度` and
`过去30天`. Analysis and report generation must not maintain separate parsers,
and a server wall clock cannot safely define these expressions for a delayed
snapshot or customer accounting period.

## Decision

Extend the single deterministic time contract in
`domain/analytics/time_model.py`. `FF_V2_RELATIVE_TIME_V1` enables only the
approved grammar. The resolver consumes a governed source reference date and
emits a typed `TimeRange`; it never selects metrics, sources, fields or SQL.

Query Routing, Goal resolution, descriptive analytics and bounded follow-ups
consume this same resolver. An explicit report request first executes the
governed analysis plan. The existing report delivery path then freezes that
verified analysis snapshot and its already-resolved range; the report layer
does not parse the query again and does not requery with a different period.

Approved v1 expressions are today/yesterday, current/previous week, current/
previous month, current/previous quarter, current/previous/two-years-prior
year, last-year same period and bounded rolling N-day/week/month/year windows.

## Consequences

### Positive

- Analysis and reports cannot disagree about the requested period.
- Results are reproducible against the same source cutoff.
- Explicit report requests reuse the frozen-report audit/provenance chain.
- Turning the flag off restores explicit-date behavior without changing
  report snapshots already created.

### Negative

- A customer fiscal calendar cannot be inferred from Gregorian rules; it must
  be supplied through a future owner-approved calendar provider.
- Relative report auto-generation requires an authenticated user because the
  persisted report is actor-owned.

## Failure and security rules

- Missing/untrusted source cutoff: clarify or refuse; never use server today.
- Disabled flag: relative syntax returns an unresolved time slot and must not
  widen to a year or default Smoke period.
- Range resolution cannot broaden role, tenant, source, row or field scope.
- Report snapshots retain plan, source query IDs, trace ID, release ID and
  data-as-of provenance.

## Alternatives considered

- Separate analysis/report parsers were rejected because their semantics can
  drift.
- LLM date arithmetic was rejected because it is non-deterministic and cannot
  override governed slots.
- Browser-side date resolution was rejected because client clocks and locales
  are not authoritative and cannot be reliably replayed.
