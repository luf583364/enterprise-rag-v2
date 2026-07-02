# P0 Report

Date: 2026-07-02

## Completed

- P0-1 persistence:
  - Implemented `SqliteKnowledgeRegistry`.
  - Implemented dict-compatible `SqliteIngestionJobStore` and `SqliteQualityStatsStore`.
  - Implemented `SqliteVectorStore`.
  - Implemented `SqliteBadCaseStore`.
  - Shared lexical fallback now handles CJK substring/token containment in one place (`memory_store._overlap_score`), reused by sqlite.
- P0-2 dialogue:
  - Implemented `_generate_reply` generator branch with plain chat prompt, no retrieval, no DB and no citations.
  - Wired `generator=container.generator` in `/api/chat` stream and non-stream paths.
  - Replaced the frontend `dialogue` store "not connected" stub with `/api/chat` SSE calls without `kb_id`.
- P0-3 overview:
  - Implemented `OverviewService.build`.
  - Wired `/api/admin/overview` to real aggregation.

## Contract Mirror Changes

- No SSE event schema fields changed.
- No DTO field names changed.
- No backend API paths changed.
- `apps/api/app/tests/test_gate_p0.py`: removed only the three P0 skip markers; assertions were not changed.
- Frontend contract use stayed on existing `apps/web/src/types/events.ts` and `apps/web/src/api/chat.ts`.

## Gate Commands

### P0 Gate

Command:

```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p0.py -v
```

Result:

```text
collected 5 items
app\tests\test_gate_p0.py ..... [100%]
5 passed, 2 warnings in 1.01s
```

### Backend

Command:

```powershell
cd apps/api
.venv\Scripts\python -m pytest
```

Result:

```text
183 passed, 11 skipped, 2 warnings in 2.50s
```

Command:

```powershell
cd apps/api
.venv\Scripts\ruff format --check .
```

Result:

```text
166 files already formatted
```

Command:

```powershell
cd apps/api
.venv\Scripts\ruff check .
```

Result:

```text
All checks passed!
```

### Frontend

Commands:

```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
```

Results:

```text
vue-tsc: exit 0
eslint: exit 0
vitest: 5 passed files, 12 passed tests
build: vite built successfully
warning: ChartPanel chunk is larger than 500 kB after minification
```

## Manual Validation

### SQLite Restart Survival

Environment:

```text
APP_ENV=test
FF_V2_UI=true
FF_V2_CHAT_API=true
FF_V2_TABLE_FACTS=true
FF_V2_OBSERVABILITY=true
PERSISTENCE_BACKEND=sqlite
DATABASE_URL=sqlite:///tmp/p0_validation/p0_manual.db
```

HTTP record:

```text
curl -s -X POST /api/admin/kb -H X-API-Key -d '{kb_id:p0manual,name:P0 Manual}'
201 {"kb_id":"p0manual","name":"P0 Manual","file_count":0}

curl -s -X POST /api/knowledge-bases/p0manual/documents -F file=@p0_manual.txt
200 {"status":"ready", ...}

curl -s -X POST /api/chat -d {"message":"碳纤维拉伸强度是多少？","session_id":"manual","kb_id":"p0manual","stream":false}
200 answer contains "碳纤维拉伸强度 3500MPa"; citations length = 1

# after process restart
curl -s -X POST /api/chat -d {"message":"碳纤维拉伸强度是多少？","session_id":"manual-restart","kb_id":"p0manual","stream":false}
200 answer contains "碳纤维拉伸强度 3500MPa"; citations length = 1
```

Logs and temporary DB:

```text
tmp/p0_validation
```

### Console Overview + Dialogue Stream

Environment:

```text
VITE_AI_CONSOLE_MOCK=false equivalent backend mode
APP_ENV=test
FF_V2_UI=true
FF_V2_CHAT_API=true
FF_V2_TABLE_FACTS=true
FF_V2_OBSERVABILITY=true
PERSISTENCE_BACKEND=sqlite
```

HTTP record:

```text
GET /api/admin/overview 200
metricIds: ["requests", "success", "p95", "badcase", "denied"]
trend: 7

POST /api/chat stream 200
dialogueStreamEvents: ["start", "context", "route", "retrieval", "answer_delta", "citations", "done"]
```

Logs:

```text
tmp/p0_console_dialogue_validation
```

## Notes / Gaps

- Browser UI was not opened in this run; validation used the real backend HTTP paths plus frontend type/lint/test/build gates.
- Local manual validation clears embedding and LLM env values and uses `APP_ENV=test` to avoid external network/model calls. The production/dev `.env` was not modified.
- Remaining skipped backend tests are for later phases P1+ and pre-existing out-of-scope gates.
