# V1 ↔ V2 shadow comparison report (P5)

> Populated from `shadow_compare.summarize()` over mirrored traffic. The cutover
> gate is **no regression** (`passed: true`). Codex/ops: wire the V1 baseline
> capture + live mirror; this is the report shape.

## Summary (per shadow run)
| metric | value |
|---|---|
| total requests | — |
| regressed | — (gate: 0) |
| route mismatch | — |
| citation loss (v2 < v1) | — |
| latency p95 v1 / v2 | — / — |

## Regressions (must be empty to cut over)
| request_id | query | reason(s) | v1 route | v2 route | citation Δ | latency Δ |
|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — |

Regression = route mismatch, v2 lost citations, v2 refused where v1 answered, or
v2 slower beyond the latency threshold (`compare(latency_regress_ms=…)`).
