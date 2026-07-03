# P2 Report

Date: 2026-07-03

Implemented directly by Claude (user instruction: "你来完成p2" — same direct-implementation
mode as P1, after briefly considering handing P2 to Codex).

## Completed

- P2-1 query detail: `GET /api/observability/queries/{request_id}` joins the sink's
  `read_queries()` window with `read_audit()` filtered by `request_id`; 404 for an
  unknown id. No span-level fabrication — only real sink fields.
- P2-2 bad-candidates: `GET /api/observability/bad-candidates` screens the recent
  query window for `refused==True`, zero hits on `doc`/`hybrid` routes, or
  `latency_ms>5000`, tagging each with `candidate_reason` and returning newest-first.
  Read-only — no capture-to-queue endpoint exists (matches the docstring: capturing
  stays a human/offline action).
- P2-3 router-report: `GET /api/observability/router-report` aggregates the sink
  window into per-route `{count, share, refusal_rate, p50_ms, p95_ms}` plus a
  per-day `{count, refusal_rate}` breakdown.
- P2-4 reject flow: extended `BadCaseRecord.status` to `"pending"|"promoted"|"rejected"`
  (contract change, mirrored below); added `reject()` to both `BadCaseStore` (in-memory)
  and `SqliteBadCaseStore`; `POST /api/observability/badcases/{id}/reject` (API-key
  gated, same as promote). While implementing this I found `promote()` had **no status
  guard at all** — it would silently re-promote an already-rejected or already-promoted
  case. Fixed by adding a `BadCaseNotPending` exception (raised by both `promote()` and
  `reject()` when the case isn't `pending`), mapped to `409 {code: "not_pending"}` in
  both routes. This isn't scope creep — the P2-4 docstring I wrote when framing the
  phase already specified "promote on a rejected case 409s," so this was a real gap
  against my own already-committed contract, not a new requirement.
- Gate tests: replaced all three placeholder bodies in `test_gate_p2.py`
  (`test_p2_1_query_detail`, `test_p2_2_bad_candidates`, `test_p2_4_reject_badcase`)
  with real flows per their docstrings, per the BLOCKERS.md ruling from the P0 review.
  Zero skips remain in that file (6/6 pass: 3 contract pins + 3 acceptance).
- Frontend contracts: `console/api/types.ts` gained `QueryDetail` and `BadCandidate`;
  `console/api/index.ts` gained `getQueryDetail`, `getBadCandidates`, `rejectBadCase`
  (each with a real mock branch under `VITE_AI_CONSOLE_MOCK=true`, per iron law #2's
  mirror checklist); `mock/observability.ts` gained `badCandidatesMock`;
  `types/observability.ts`'s `BadCaseStatus` gained `"rejected"`.
- Frontend pages: `TracesPage.vue` now fetches the P2-1 detail endpoint on row select
  and renders the joined audit rows in a new "关联 DB 审计" section (reusing the
  existing `.evidence-list`/`.panel-title` classes — no new CSS). `BadCasesPage.vue`
  gained a 队列/候选 tab switch (候选 lazy-loads `getBadCandidates()` on first visit,
  read-only) and a Reject button next to Promote in the action strip (small new
  `.tab-switch`/`.action-buttons` CSS, scoped and self-contained).

## Contract Mirror Changes

- `domain/observability/badcase.py` `BadCaseRecord.status`: `Literal["pending","promoted"]`
  → `Literal["pending","promoted","rejected"]`. Mirrored in
  `apps/web/src/types/observability.ts` (`BadCaseStatus`).
- New `BadCaseNotPending` exception (domain) → `409 {code:"not_pending", status}` in
  both `promote_badcase` and `reject_badcase` routes. This changes `promote`'s
  behavior on an already-promoted/rejected case from "silently succeeds" to "409" —
  verified no existing test relied on the old (unguarded) behavior before adding it.
- `api/observability.py`: `GET .../queries/{id}`, `GET .../bad-candidates`,
  `GET .../router-report`, `POST .../badcases/{id}/reject` — all changed from
  unconditional 501 to real 200/404/409 responses. The P0-era contract-pin test
  (`{200, 404, 501}` / `{200, 501}`) still passes since it always allowed 200.
- No SSE event schema fields changed. No backend API paths removed or renamed.

## Gate Commands

### P2 Gate

```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p2.py -v
```
```text
collected 6 items
app\tests\test_gate_p2.py ......                                         [100%]
6 passed, 1 warning in 1.07s
```

Zero skips (was 3 skipped acceptance tests + 3 contract pins before this phase).

### Backend

```powershell
.venv\Scripts\python -m pytest
```
```text
exit 0, 0 failed (full suite; only pre-existing out-of-scope P3 skips remain)
```

```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
167 files already formatted
All checks passed!
```

### Frontend

```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
```
```text
vue-tsc: exit 0
eslint: exit 0
vitest: 5 files passed, 12 tests passed
build: vite built successfully (ChartPanel >500kB warning is pre-existing, unrelated)
```

## Manual Validation

Same methodology as P1: a **real running uvicorn process** (not TestClient) on an
isolated scratch port (5299 — port 5100 is held by a process this session didn't
start; left untouched), with an actual process kill + restart against the same
SQLite file + JSONL log dir.

```text
APP_ENV=test, FF_V2_UI/CHAT_API/TABLE_FACTS/OBSERVABILITY=true
PERSISTENCE_BACKEND=sqlite, DATABASE_URL=.../p2_validation/p2_manual.db
OBSERVABILITY_LOG_DIR=.../p2_validation/query_log
```

```text
# two real /api/chat calls populate the JsonlSink with genuine QueryLogRecords
POST /api/chat {"message":"今天天气怎么样",...}       → 200, route=chat
POST /api/chat {"message":"帮我总结一下这段话",...}    → 200, route=chat

GET /api/observability/queries/{request_id}          → 200 {"query":{...},"audit":[]}
GET /api/observability/queries/unknown-id             → 404
GET /api/observability/router-report
  → {"routes":[{"route":"chat","count":2,"share":1.0,"refusal_rate":0.0,
                "p50_ms":0,"p95_ms":0}],
     "days":[{"date":"2026-07-03","count":2,"refusal_rate":0.0}]}
GET /api/observability/bad-candidates                  → [] (correct: chat route
  isn't hit-sensitive, neither call was refused/slow)

# two bad cases seeded directly into the same sqlite file from a second process
# (no live capture endpoint exists — matches the "capture is a human action" design)
POST /api/observability/badcases/{case1}/reject         → 200 status=rejected
GET  /api/observability/badcases?status=pending          → only case2 (case1 gone)
POST /api/observability/badcases/{case1}/promote         → 409 not_pending
POST /api/observability/badcases/{case1}/reject (again)  → 409 not_pending

# kill process, restart against the SAME db file + log dir, no reseeding:
GET /api/observability/badcases      → both case1 (rejected) and case2 (pending) intact
GET /api/observability/queries        → both chat records intact
GET /api/observability/router-report  → identical aggregation, unchanged
```

### Browser verification — not performed this phase

`VITE_AI_CONSOLE_MOCK=false` in-browser click-through of `/admin/traces` and
`/admin/bad-cases` (screenshots/DOM digest) was not attempted. Two blockers, both
about not touching things outside this session's control while other work is active:

1. The frontend dev server's Vite proxy (`apps/web/vite.config.ts`) is hardcoded to
   `127.0.0.1:5100`, which — same as during P1 — is held by a process this session
   didn't start and that reports `observability:false` on `/readyz`, so it can't
   serve these routes anyway. Pointing the proxy at the scratch backend would mean
   editing a *tracked* config file while a concurrent frontend redesign appears to be
   actively using this same dev server.
2. `apps/web/.env.local` currently pins `VITE_AI_CONSOLE_MOCK=true` for local dev;
   flipping it for the verification window and restarting the dev server risks
   interrupting whatever that concurrent session is doing with it right now.

In place of a browser pass: all four new/changed endpoints were verified against a
real server as shown above (this is what the page's fetch calls actually hit), plus
the full frontend gate (vue-tsc/eslint/vitest/build) is green with the new code
compiled in. If you'd like the in-browser check specifically, say so and I'll either
point Vite at the scratch backend and revert after, or wait until the other session's
dev-server usage is clear.

## Notes / Gaps

- `TracesPage.vue` and `BadCasesPage.vue` — same situation as `AppShell.vue`/
  `KnowledgeView.vue` in P1: both files are also mid-flight with an unrelated,
  in-progress concurrent redesign pass (new CSS custom properties, responsive
  breakpoints — visible via `git diff --stat`: TracesPage is 104 changed lines where
  roughly half is my P2-1 wiring; BadCasesPage is 253 where roughly half is my P2-2/
  P2-4 wiring). Left **uncommitted** for the same reason as before: not mine to
  commit. The P2 code in them is present, compiles, lints, and is what the live
  validation above exercised end-to-end through its API calls.
- `promote`/`reject` now share the same `pending`-only guard; a case can only ever
  leave `pending` once, in one direction.
- Remaining skipped backend tests are for P3 and pre-existing out-of-scope gates.
