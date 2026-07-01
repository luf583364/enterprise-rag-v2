# V2 cutover runbook (P5)

> Gate-driven, not date-driven. Each step advances only when its checks are green
> (owner's call). Rollback target is always ≤ 5–10 min.

## Preconditions (Definition of Done, from execution_plan.md P5)
- Full regression **P0=100% / P1≥95%**, CI green, no "编造事实未报警" left.
- All 43 risks (A1–I3) have regression guards; **shadow-compare vs V1 shows no
  regression** (`app/application/shadow_compare.py`).
- Raw assets migrated, derived indexes rebuilt, flywheel schema versioned,
  train/eval isolation routine.
- `v1_config` runtime coupling removed (V2 reads only its own config/.env).

## Rollout order (each step: watch query_event / bad-case, hold until stable)
1. **Pre-prod** — deploy V2 (`docker compose --profile v2 up -d`), smoke test
   (`scripts/maintenance/smoke_test.py`).
2. **Shadow** — V2 receives a copy of live requests, does **not** reply to users;
   compare route/evidence/latency vs V1 (`shadow_compare.summarize().passed`).
3. **Whitelist** — `GRAY_RELEASE_WHITELIST=<sessions>` → only those sessions hit V2.
4. **Percentage** — `GRAY_RELEASE_PERCENTAGE` 10 → 50 → 100 (sticky per session).
5. **100%** — V1 to cold standby (keep `v1-baseline`).

## Rollback (any anomaly)
- `FF_V2_CHAT_API=false` (chat 503 → client falls back to V1), **or** point Nginx
  `/api` + `/` back at the V1 upstream. Target 5–10 min. Drill this once before RC.

## Tags
`v1-baseline` → `v2-pX-demo` per phase → `v2.0.0-rc1` → (owner approves) `v2.0.0`.
