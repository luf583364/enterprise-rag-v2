# Shared Relative Time and Report Design

## Goal

Support user-defined relative business periods and make report requests reuse
the exact period already approved for analysis.

## Data flow

```text
User query
  -> Query Routing / deterministic time resolver(source cutoff)
  -> TimeRange
  -> governed analytics plan and execution
  -> frozen analysis payload(plan + evidence + trace)
  -> report snapshot/preview/export
```

The report delivery path is downstream of analysis. It is not allowed to read
the original query and reinterpret `上个月` independently.

## Implementation steps and checks

1. Extend the single time resolver with bounded relative expressions.
   Test Gregorian boundaries, leap dates, cross-year month/quarter shifts and
   disabled fail-closed behavior.
2. Pass the feature boundary into Goal Routing, analysis planning and bounded
   follow-up resolution. Test the same query produces the same `TimeRange` at
   each boundary.
3. Classify explicit period+report queries as analytics/report delivery, then
   automatically freeze the completed governed analysis for authenticated
   users. Test the report snapshot period equals the analysis plan period.
4. Mirror `FF_V2_RELATIVE_TIME_V1` in `.env`, `.env.example` and both YAML
   files. Local verification is on; safe examples are off.
5. Run targeted, backend full, frontend full and production-build gates.

## Non-goals

- No customer fiscal/4-4-5 calendar is guessed in v1.
- No report-time database query bypasses the existing analytics/evidence path.
- No LLM may override the deterministic range or source cutoff.
