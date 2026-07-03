# P8 Report - KB / index versioning

Date: 2026-07-03

Implemented by Codex from `docs/decisions/p7_p11_execution_plan.md` P8 only,
after the user explicitly said to continue P8. Stopped after P8 as requested.

## Completed

1. **Per-KB collection routing (P8-0)**
   - `RetrievalPlanner` accepts an optional `collection_resolver` and resolves
     the collection from `kb_id` at query time.
   - `IngestionService` accepts an optional `collection_resolver` and an
     optional per-call `collection` override for rebuild jobs.
   - `Container.collection_for_kb()` centralizes the fallback rule: KBs without
     an active index version still use `kb_default`.
   - Admin vector count/delete/reprocess/chunk-list paths now use the same
     KB-aware collection resolver.

2. **IndexVersion registry (P8-1)**
   - `IndexVersionRegistry` now implements create/mark_ready/activate/list and
     active lookup.
   - Collection names are `kb_{kb_id}_v{n}`.
   - Rebuilds create monotonically increasing versions and never overwrite old
     collections.
   - `activate()` retires previous active versions for the same KB before
     marking the selected version active.

3. **Index rebuild job (P8-2)**
   - Added `IndexRebuildService.rebuild(kb_id)`.
   - Rebuild re-ingests every enabled raw file for the KB into a new collection
     using the existing `IngestionService` stage/progress/log path.
   - The new version is marked `ready`, not auto-activated.
   - `validation_json` records per-file chunk counts and sample old/new
     collection hit counts.

4. **Release manifest index map (P8-3)**
   - `scripts/release/snapshot.py` now writes
     `{kb_id: active_index_version_id}`.
   - KBs without an active index version are recorded as `"legacy"`.
   - Manifest hash formula is unchanged; new index_map values naturally change
     the manifest hash.

## Contract Changes

- No SSE contract changes; `apps/api/app/schemas/events.py` was not touched.
- No existing `apps/web` files were edited for P8.
- `RetrievalPlanner.__init__`: optional `collection_resolver=None`.
- `IngestionService.__init__`: optional `collection_resolver=None`.
- `IngestionService.ingest`: optional keyword-only `collection=None`.
- `Container`: new `index_registry` attribute for SQLite mode and
  `collection_for_kb(kb_id)`.
- New application service: `app/application/index_rebuild_service.py`.
- Release manifest `index_map` values are active index version ids or
  `"legacy"`.

## Gate Commands

```powershell
cd apps/api
.venv\Scripts\python -m pytest app\tests\test_gate_p8.py -v
```
```text
collected 5 items
app\tests\test_gate_p8.py .....                                        [100%]
5 passed, 1 warning in 2.06s
```

```powershell
.venv\Scripts\python -m pytest
```
```text
217 passed, 12 skipped, 2 warnings in 6.60s
```

```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
191 files already formatted
All checks passed!
```

Frontend gates (no frontend files were edited by this P8 work):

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

Scratch command:
```powershell
cd apps/api
.venv\Scripts\python E:\TraeWorkStation\enterprise-rag-v2\.tmp\p8_manual_script.py
```

Transcript:
```json
{
  "scratch": "E:\\TraeWorkStation\\enterprise-rag-v2\\.tmp\\p8_manual_a0b75460",
  "v1": {
    "index_id": "kb-p8-v1",
    "kb_id": "kb-p8",
    "version": 1,
    "collection": "kb_kb-p8_v1",
    "status": "building",
    "embedding_fingerprint": "",
    "chunk_count": 0,
    "validation_json": null,
    "created_at": "2026-07-03T11:25:46.536467+00:00",
    "activated_at": null
  },
  "first_ingest_chunk_count": 1,
  "first_query_vector_hits": 1,
  "old_collection_count_before": 1,
  "rebuilt": {
    "index_id": "kb-p8-v2",
    "kb_id": "kb-p8",
    "version": 2,
    "collection": "kb_kb-p8_v2",
    "status": "ready",
    "embedding_fingerprint": "",
    "chunk_count": 1,
    "validation_json": {
      "per_file_chunk_counts": {
        "file-1": 1
      },
      "sample_query_hits": [
        {
          "query": "P8 manual validation document: T700 carbon fiber tensile",
          "old_hits": 1,
          "new_hits": 1
        }
      ]
    },
    "created_at": "2026-07-03T11:25:46.569560+00:00",
    "activated_at": null
  },
  "old_collection_count_after_rebuild": 1,
  "v2_hits_before_activate": 1,
  "active_after_activate": "kb_kb-p8_v2",
  "second_query_vector_hits": 1,
  "collections": {
    "kb_kb-p8_v1": 1,
    "kb_kb-p8_v2": 1
  }
}
```

The manual flow covered the P8 gate sequence: create KB, save a raw file,
ingest/query with citation-capable retrieval, rebuild into v2, activate v2,
query the same content again through the resolver, and confirm v1 still exists
with its original vector count.

## Notes / Gaps

- Rebuild and activation are application-level mechanics. No HTTP write route
  was added in P8.
- Activation remains explicit; rebuild leaves the new version in `ready`.
- Old collections are retained as rollback assets.
- Existing unrelated worktree changes were present under `apps/web`,
  screenshots, and other files; they were not modified for this P8 task.
