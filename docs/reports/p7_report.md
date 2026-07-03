# P7 Report - reliable Trace / Evidence / Audit

Date: 2026-07-03

Implemented by Codex from `docs/decisions/p7_p11_execution_plan.md` P7 only.
Stopped after P7 as requested; P8 is not started.

## Completed

1. **Outbox + worker (P7-1)**
   - `SqliteOutboxStore` now implements enqueue/pending/mark_delivered/mark_failed.
   - `application.outbox_worker.drain()` dispatches `audit` / `release_op` to
     `AuditRecord` sink writes and records failed attempts without losing rows.
   - `DbService` accepts optional `outbox`; when present, audit is enqueued
     before return and then best-effort drained. Without outbox, direct sink
     write behavior is unchanged.
   - Admin vector-clear audit uses the same optional outbox path.

2. **Evidence store (P7-2)**
   - `SqliteEvidenceStore.save/get` persists one CitationItem-shaped pack per
     request, with `content_hash` over ordered preview text and `result_hash`
     over final answer text.
   - `chat_service.run_chat_stream/run_chat` accept optional `evidence_store`
     and save doc/hybrid citation packs fire-and-forget after completion.
   - `GET /api/observability/evidence/{request_id}` now returns 200/404.

3. **Core/restricted split + retention (P7-3)**
   - `/queries`, `/queries/{request_id}`, and `/evidence/{request_id}` redact
     restricted free text without a valid API key.
   - `scripts/maintenance/prune_observability.py` prunes old JSONL lines,
     delivered outbox rows, and evidence rows; pending outbox rows are never
     deleted.
   - Added `Settings.observability_retention_days` default `30`.

4. **Execution-time spans (P7-4)**
   - `JsonlSink` supports `record_span/read_spans` in `spans.jsonl`; `NullSink`
     no-ops.
   - `chat_service` records real `chat.context`, `chat.route`, and
     `chat.answer` spans with sanitized aggregate attributes.
   - `GET /api/observability/spans/{request_id}` returns start-ordered spans or
     `[]` for unknown/pre-P7 requests.

## Contract Changes

- No SSE contract changes; `apps/api/app/schemas/events.py` was not touched.
- `DbService.__init__`: optional `outbox=None`.
- `chat_service.run_chat_stream/run_chat`: optional `evidence_store=None`.
- Observability read APIs now have restricted/core behavior unless the existing
  API key resolves the admin role.
- `Settings`: new optional retention field `observability_retention_days`.

## Gate Commands

```powershell
cd apps/api
.venv\Scripts\python -m pytest app\tests\test_gate_p7.py -v
```
```text
collected 7 items
app\tests\test_gate_p7.py .......                                        [100%]
7 passed, 2 warnings in 1.85s
```

```powershell
.venv\Scripts\python -m pytest
```
```text
213 passed, 16 skipped, 2 warnings in 5.24s
```

```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
190 files already formatted
All checks passed!
```

Frontend gates (no frontend files were edited by this P7 work):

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
npm run build: succeeded
```

Build warning observed and unchanged in nature:
```text
(!) Some chunks are larger than 500 kB after minification.
dist/assets/ChartPanel-DU8Wo5pf.js 581.39 kB
```

## Manual Validation

Scratch environment:
```powershell
$env:APP_ENV='test'
$env:FF_V2_CHAT_API='true'
$env:FF_V2_DB='true'
$env:FF_V2_OBSERVABILITY='true'
$env:PERSISTENCE_BACKEND='sqlite'
$env:DATABASE_URL='sqlite:///E:/TraeWorkStation/enterprise-rag-v2/.tmp/p7_manual/app.db'
$env:OBSERVABILITY_LOG_DIR='E:/TraeWorkStation/enterprise-rag-v2/.tmp/p7_manual/logs'
$env:API_KEY='p7-manual-key'
$env:V2_CONFIG_FILE='E:/TraeWorkStation/enterprise-rag-v2/.tmp/p7_manual/application.p7.yaml'
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 5597
```

Server output:
```text
INFO:     Started server process [54148]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:5597 (Press CTRL+C to quit)
```

Force JSONL audit write failure and send DB-routed request:
```powershell
icacls E:\TraeWorkStation\enterprise-rag-v2\.tmp\p7_manual\logs /deny "<current-user>:(W)"
POST /api/chat {"message":"订单 RD0792504250068 详情","stream":false}
```
```json
{
  "answer": "未查到匹配记录。",
  "table": null,
  "route": "db",
  "citations": [],
  "request_id": "20a4fcbc-19bd-4b32-97f8-25f7b3588d5d"
}
```

Outbox after failed delivery:
```json
[
  {
    "id": 1,
    "kind": "audit",
    "attempts": 1,
    "delivered_at": null,
    "last_error": "[Errno 13] Permission denied: 'E:\\\\TraeWorkStation\\\\enterprise-rag-v2\\\\.tmp\\\\p7_manual\\\\logs\\\\audit.jsonl'",
    "request_id": "20a4fcbc-19bd-4b32-97f8-25f7b3588d5d"
  }
]
```

Restore write permission and send another DB request to trigger drain:
```powershell
icacls E:\TraeWorkStation\enterprise-rag-v2\.tmp\p7_manual\logs /remove:d "<current-user>"
POST /api/chat {"message":"订单 RD0792504250069 详情","stream":false}
```
```json
{
  "answer": "未查到匹配记录。",
  "table": null,
  "route": "db",
  "citations": [],
  "request_id": "632ec09d-2936-4baf-a8c5-227d25b43a8f"
}
```

Outbox after drain:
```json
[
  {
    "id": 1,
    "kind": "audit",
    "attempts": 1,
    "delivered_at": "2026-07-03T11:00:38.753875+00:00",
    "last_error": "[Errno 13] Permission denied: 'E:\\\\TraeWorkStation\\\\enterprise-rag-v2\\\\.tmp\\\\p7_manual\\\\logs\\\\audit.jsonl'",
    "request_id": "20a4fcbc-19bd-4b32-97f8-25f7b3588d5d"
  },
  {
    "id": 2,
    "kind": "audit",
    "attempts": 0,
    "delivered_at": "2026-07-03T11:00:38.764446+00:00",
    "last_error": null,
    "request_id": "632ec09d-2936-4baf-a8c5-227d25b43a8f"
  }
]
```

`audit.jsonl`:
```json
{"request_id":"20a4fcbc-19bd-4b32-97f8-25f7b3588d5d","ts":"2026-07-03T11:00:19.687949+00:00","db_slot":"sales_db","query_id":"sales_order_detail","release_id":null,"query_type":"sales_order","slot_keys":["order_no"],"row_count":0,"outcome":"ok","reason":"ok","latency_ms":0,"schema_version":1}
{"request_id":"632ec09d-2936-4baf-a8c5-227d25b43a8f","ts":"2026-07-03T11:00:38.744330+00:00","db_slot":"sales_db","query_id":"sales_order_detail","release_id":null,"query_type":"sales_order","slot_keys":["order_no"],"row_count":0,"outcome":"ok","reason":"ok","latency_ms":0,"schema_version":1}
```

Spans API:
```powershell
GET /api/observability/spans/632ec09d-2936-4baf-a8c5-227d25b43a8f
```
```text
returned 4 spans: chat.context, chat.route, db.query, chat.answer
trace_id == 632ec09d-2936-4baf-a8c5-227d25b43a8f on every span
attributes contain only counts/booleans/route codes
```

After adding the final `db.query` stage wrapper, the same DB-route check was
rerun on a fresh uvicorn process on port 5598:
```json
{
  "span_names": ["chat.context", "chat.route", "db.query", "chat.answer"],
  "span_count": 4,
  "response": {
    "route": "db",
    "request_id": "f95e5f7e-8ffd-49ea-b0c0-79fe985b18cf"
  }
}
```

Evidence restricted/full view:
```powershell
POST /api/knowledge-bases {"kb_id":"kb-p7","name":"P7 KB"}
POST /api/knowledge-bases/kb-p7/documents file=p7-doc.txt
POST /api/chat {"message":"carbon fiber grade T700 tensile strength","kb_id":"kb-p7","stream":false}
```
```json
{
  "route": "hybrid",
  "citations": [
    {
      "citation_id": "c1",
      "source_type": "chunk",
      "file_name": "p7-doc.txt",
      "preview_text": "P7 evidence validation document: carbon fiber grade T700 has tensile strength notes."
    }
  ],
  "request_id": "4f5e697c-f08b-484f-bb89-0c3097d8d415"
}
```

No API key:
```json
{
  "request_id": "4f5e697c-f08b-484f-bb89-0c3097d8d415",
  "kb_id": "kb-p7",
  "standalone_query": "[restricted]",
  "items": [
    {
      "preview_text": "[restricted]",
      "source_type": "chunk",
      "citation_id": "c1"
    }
  ]
}
```

With `X-API-Key: p7-manual-key`:
```json
{
  "request_id": "4f5e697c-f08b-484f-bb89-0c3097d8d415",
  "kb_id": "kb-p7",
  "standalone_query": "carbon fiber grade T700 tensile strength",
  "items": [
    {
      "preview_text": "P7 evidence validation document: carbon fiber grade T700 has tensile strength notes.",
      "source_type": "chunk",
      "citation_id": "c1"
    }
  ]
}
```

`GET /api/observability/queries/4f5e697c-f08b-484f-bb89-0c3097d8d415` without a
key returned `"answer_preview": "[restricted]"`.

## Notes / Gaps

- Span coverage records the P7-required real stage boundaries present in
  `chat_service`: context, route, retrieval for doc/hybrid, db.query for
  db/hybrid, and answer. It does not fabricate sub-spans from aggregate latency
  splits.
- P11 `trace_export` dispatch remains intentionally unwired; `outbox_worker`
  marks it failed with a loud `KeyError` until P11 adds the adapter.
- Existing unrelated worktree changes were present under `apps/web`,
  screenshots, and some admin files; they were not modified for this P7 task.
