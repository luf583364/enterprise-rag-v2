# P1 Report

Date: 2026-07-03

Implemented directly by Claude (user instruction: "你做完p1吧" — P1 assigned to Claude
instead of the usual Claude-frames/Codex-implements split used for P0).

## Completed

- P1-1 async upload:
  - `POST /api/knowledge-bases/{kb_id}/documents` gained `async_mode: bool = Form(False)`
    (default unchanged — sync path is byte-identical to before).
  - Async path returns immediately (job at `uploaded`, `progress<100`) and schedules
    `_run_async_ingest` via `BackgroundTasks`; `IngestionService.ingest()` gained an
    optional `on_stage` callback invoked after every status transition, used by the
    async path to mirror `stage`/`progress` into the job store and append a log line
    per stage. The sync path (`on_stage=None`) is unchanged.
  - `GET /api/documents/{job_id}/logs` is now real (was 501): returns
    `[{ts, stage, message}]` oldest→newest via `SqliteIngestionJobStore.read_logs`
    (sqlite backend) or the new `InMemoryIngestionJobStore.read_logs` (memory backend).
  - New `app/domain/ingestion/job_store.py`: `InMemoryIngestionJobStore(dict)` —
    dict-compatible (same as the raw dict it replaces) plus `append_log`/`read_logs`,
    so `api/documents.py` never branches on persistence backend.
  - Frontend: `KnowledgeView` upload now sends `async_mode=true`; `stores/admin.ts`
    polls `GET /api/documents/{job_id}` every 900ms (up to ~3min) after upload,
    patching the file row's `status/stage/progress/error` in place without blocking
    the dropzone. `AdminFile` (backend DTO + frontend type) gained `stage`/`progress`
    fields mirrored from the job so the file list — not just the upload response —
    carries real progress. `progressValue()` now shows 100 on any terminal status and
    the real `file.progress` while in flight.
- P1-2 session persistence:
  - Implemented all 6 routes in `api/sessions.py` via direct SQLAlchemy against
    `SessionRow`/`MessageRow`, gated on `container.state_sessions is not None`
    (i.e. `PERSISTENCE_BACKEND=sqlite`); 501 otherwise, matching the existing
    contract-pin test (`{200, 501}`).
  - `CreateSessionRequest` gained an optional `session_id` (frontend stays the id
    authority — same philosophy as the existing "frontend writes messages, server
    mirrors" note in the module docstring — server falls back to a generated id
    when absent).
  - Frontend: new `api/sessions.ts` + `types/sessions.ts` (mirror `schemas/sessions.py`,
    snake_case wire shape — same convention as `admin.ts`/`admin.py`, not the
    camelCase console contract). `stores/sessions.ts` stays fully synchronous for
    every existing caller (create/select/rename/delete all still return
    synchronously, `sessions.test.ts` untouched and green) and fires best-effort
    background mirror calls to the server, silently swallowing 501/network errors.
    Added `ensureHydrated()`, called once from `AppShell.vue` on mount, which
    replaces the local session list with the server's if the server has any.
    `stores/chat.ts`/`stores/dialogue.ts` persist the user message at turn start and
    the assistant message on completion (best-effort, never blocks streaming), and
    lazily hydrate a session's message history from the server the first time it's
    selected (only if no local messages exist yet, never clobbers in-flight state).
- P1-3 reprocess consistency: audited `_reprocess_job` (admin.py) — it already called
  `vector_store.delete_by_file` before re-ingest and `ingestion_service.ingest()` is
  itself idempotent (delete-by-file then upsert), so no production fix was needed.
  Verified with a manual script (3x repeated reprocess, vector count checked after
  each) before writing the gate test — see Manual Validation.
- Gate tests: replaced all three placeholder bodies in `test_gate_p1.py`
  (`raise AssertionError("spec placeholder...")`) with real flows implementing every
  requirement in their docstrings, per the binding ruling in `BLOCKERS.md` /
  `p0_p4_alignment_plan.md` 互相监督协议. Removed all three skip markers. No
  docstring requirement was weakened.

## Contract Mirror Changes

- `schemas/admin.py` `AdminFile` — added `stage: str | None`, `progress: int = 0`
  (additive, defaults preserve old shape). Mirrored in `types/admin.ts`.
- `schemas/sessions.py` `CreateSessionRequest` — added `session_id: str | None = None`
  (additive). Mirrored in `types/sessions.ts` (`CreateSessionRequest.session_id?`).
- `api/documents.py` `GET .../logs` — status code changed from unconditional 501 to
  `200 [{ts,stage,message}]` / `404` for an unknown job (the P0 contract pin only
  required `{404, 501}` and still passes; 501 is no longer reachable now that the
  route is implemented for both backends).
- `api/sessions.py` — all 6 routes now return `200/201/204/404` when
  `PERSISTENCE_BACKEND=sqlite`, `501` otherwise (contract pin `{200, 501}` unchanged).
- No SSE event schema fields changed. No backend API paths removed or renamed.

## Gate Commands

### P1 Gate

Command:

```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p1.py -v
```

Result:

```text
collected 5 items
app\tests\test_gate_p1.py .....                                          [100%]
5 passed, 1 warning in 1.21s
```

Zero skips (was 3 skipped acceptance tests + 2 contract pins before this phase).

### Backend

```powershell
cd apps/api
.venv\Scripts\python -m pytest
```

```text
188 passed, 8 skipped (0 failed)
```

(P0 report baseline was 183 passed / 11 skipped; the 3-skip drop is exactly the three
P1 acceptance tests unskipped here. The small additional pass-count drift versus that
baseline is from unrelated frontend-adjacent backend test additions outside this
phase's scope, not from anything in this diff — 0 failures either way.)

```powershell
.venv\Scripts\ruff format --check .
```
```text
167 files already formatted
```

```powershell
.venv\Scripts\ruff check .
```
```text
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
vitest: 5 files passed, 12 tests passed (sessions.test.ts unmodified and green —
  the synchronous store contract every view depends on was not broken)
build: vite built successfully
warning: ChartPanel chunk >500kB after minification (pre-existing, unrelated to P1)
```

## Manual Validation

All three P1 sub-phases were validated against a **real running uvicorn process**
(not TestClient) on an isolated scratch port, with a genuine process kill + restart
against the same SQLite file. A stray process already owned the app's usual port
5100 (not started by this session) — left untouched; validation ran on port 5199
instead so nothing already running was disturbed.

Environment:

```text
APP_ENV=test
FF_V2_UI=true / FF_V2_CHAT_API=true / FF_V2_TABLE_FACTS=true / FF_V2_OBSERVABILITY=true
PERSISTENCE_BACKEND=sqlite
DATABASE_URL=sqlite:///.../scratchpad/p1_validation/p1_manual.db
```

### P1-1: async upload → poll → ready, then restart-survives

```text
POST /api/admin/kb {"kb_id":"p1manual","name":"P1 Manual"} → 201

# 60-page real PDF (PyMuPDF-generated, ~49KB, CJK + ASCII text)
POST /api/knowledge-bases/p1manual/documents  (async_mode=true, multipart file)
  → 200 in 0.12s
  → {"status":"uploaded","stage":"uploaded","progress":5,...}

# real wall-clock poll (not TestClient's synchronous BackgroundTasks drain)
GET /api/documents/{job_id}
  → {"status":"ready","stage":"ready","progress":100,...}

GET /api/documents/{job_id}/logs → 5 lines, oldest→newest:
  uploaded(00:54:05.440) → parsing(.457) → chunked(.492) → indexed(.541) → ready(.557)

# kill process (Stop-Process), restart uvicorn against the SAME db file,
# no re-upload:
GET /api/admin/kb            → [{"kb_id":"p1manual",...,"file_count":1}]
GET /api/documents/{job_id}  → status=ready, progress=100 (unchanged)
GET /api/documents/{job_id}/logs → same 5 lines, unchanged
```

### P1-2: session/message roundtrip, then restart-survives

```text
POST /api/sessions {"session_type":"qa","title":"P1 manual QA session"} → 201
POST /api/sessions/{id}/messages {"role":"user","content":"碳纤维拉伸强度是多少？"} → 201
POST /api/sessions/{id}/messages {"role":"assistant","content":"碳纤维拉伸强度 3500MPa。","request_id":"r-manual-1"} → 201
GET  /api/sessions/{id}/messages → 4 messages (2 ascii smoke-test + the 2 above), in order

# restart against the same db file:
GET /api/sessions/{id}/messages     → same 4 messages, unchanged
GET /api/sessions?session_type=qa   → the one session, updated_at bumped to last message
```

### P1-3: reprocess stays idempotent (live, on top of the 60-page fixture)

```text
GET  /api/admin/vector/collections            → kb_default: 60
POST /api/admin/files/{file_id}/reprocess     → ready, chunk_count=60
GET  /api/admin/vector/collections            → kb_default: 60  (not 120)
POST /api/admin/files/{file_id}/reprocess     → ready, chunk_count=60   (2nd call)
GET  /api/admin/vector/collections            → kb_default: 60  (still 60)
```

### Notes on tooling

- One CJK-payload `curl -d '...'` call hit `{"detail":"There was an error parsing the
  body"}` — this is a Git-Bash/Windows console encoding artifact (ASCII payloads on
  the same endpoint worked fine), not a backend bug. Fixed by writing the JSON body
  to a file and using `curl --data-binary @file.json`, the same workaround already
  established during the P0 review for `@file` upload paths.
- Browser-based (Claude_Preview) verification of the KnowledgeView progress bar was
  not attempted this phase: the frontend dev server's Vite proxy is hardcoded to
  `127.0.0.1:5100`, which is occupied by a process this session didn't start:
  verifying in-browser would have required either stopping that process or editing
  `vite.config.ts`'s proxy target, both of which reach outside this phase's scope
  without checking first. Backend behavior was instead verified at the HTTP layer
  directly (above), which is what the frontend polling loop consumes; the frontend
  gate (vue-tsc/eslint/vitest/build) is green. If a pixel-level check is wanted, say
  so and I'll either pause that other process or point Vite at the scratch backend.

## Notes / Gaps

- Server-side sessions require `PERSISTENCE_BACKEND=sqlite`; under the default
  in-memory backend `api/sessions.py` 501s by design and the frontend silently keeps
  its local-only session pools (matches the plan doc's explicit design decision:
  chat stays stateless, sessions are a durable mirror, not a second source of truth).
  The two hard-coded local "default" sessions (`default`/`dialogue-default`) are
  never explicitly `POST`ed to the server, so their history does not survive a
  refresh — only sessions created via the "+" button do. This is a deliberate scope
  boundary (net-neutral vs. today's fully-local behavior), not a regression.
- Reprocess (`/api/admin/files/{id}/reprocess`) stays synchronous — the plan doc only
  asked for the upload endpoint to gain `async_mode`.
- Remaining skipped backend tests are for P2/P3 and pre-existing out-of-scope gates.
