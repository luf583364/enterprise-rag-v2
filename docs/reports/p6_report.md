# P6 Report — reproducibility spine

Date: 2026-07-03

Implemented directly by Claude (user: "可以进行p6" → reconciliation pass → user
ratified the updated scope → "yes"). Scope basis:
`docs/decisions/platform_vision_p6plus.md` §7 (the 2026-07-03 reconciliation
update), which superseded the doc's original §3 P6 row after verifying it was
written before P0–P4 shipped.

## What the reconciliation changed (summary; full detail in the plan doc §7)

- **"Finish P5 first" was moot for this keystone**: the coupling the sequencing
  law protected against (`app/infrastructure/v1_config.py` reading V1 config at
  runtime) had **zero call sites** — dead code, deleted this phase. V2's config
  was already self-contained.
- **P6's keystone was half-built by P3-3**: the release snapshot already
  existed; the real gaps were four manifest fields and — the actual point —
  **nothing on the live request path ever referenced a release**.
- **Index-versioned collections deferred to P8** where the doc itself slots
  them: the per-KB collection routing they'd version doesn't exist yet
  (everything shares one `kb_default` collection; `KnowledgeBase
  .collection_name` is declared but never consumed by ingestion/retrieval).

## Completed

1. **Manifest extension** (`scripts/release/snapshot.py`):
   - `git_commit` (`git rev-parse HEAD`, `""` when not a repo),
   - `prompt_version` (new `Settings.prompt_version`, default `"unversioned"` —
     an honest config-driven label; a real prompt-versioning system is out of
     scope until one exists),
   - `model {llm, embedding, reranker}` — the *configured* stack, not probed:
     GLM model name only when an API key is set (else `"none"`), embedding from
     zhipu/local settings, reranker honestly `"none"` (NoopReranker is the only
     one wired),
   - `index_fingerprint` → `index_map {kb_id: hash}` — still a placeholder
     proxy (hash over kb/collection/count), shaped so P8 can drop real index
     versions in without another format change.
2. **Shared hash formula** (`application/release_service.py
   .compute_manifest_hash`): one function, imported by both the writer (script)
   and the verifier (API) — the P3 version had the formula duplicated in both
   places, which would have drifted the first time one side changed. The hash
   now covers all four new fields (gate test proves tampering `git_commit`
   invalidates the manifest). `active`/`notes` stay outside the hash by design
   (the script flips other manifests' `active` after write; notes are freeform).
   No old-format manifests existed anywhere (checked repo + no `data/releases`
   dir), so the formula change needed no back-compat shim.
3. **`current_release_id()`** + **Container pin**: the Container resolves the
   active, hash-verified release once at startup (`container.release_id`).
   A running process pins the release that was active when it started — new
   snapshot ⇒ restart to adopt. That's the immutable-release semantic ("each
   request pins a release_id"), not a caching shortcut; documented in the
   accessor's docstring.
4. **Stamping**: `QueryLogRecord` and `AuditRecord` gain `release_id: str |
   None` (additive; `schema_version` stays 1 for optional-field additions —
   same convention as every P1/P2 field addition). Threaded
   `release_id=container.release_id` through `run_chat_stream`/`run_chat`
   (same additive-kwarg precedent as P0-2's `generator`), stamped in
   `DbService._record_audit` (one point covers all four audit construction
   sites), and in `api/admin.py`'s vector-clear audit. Mirrored in
   `apps/web/src/types/observability.ts` as `release_id?: string | null`
   (optional: mocks and pre-P6 records don't carry it).
5. **Deleted `app/infrastructure/v1_config.py`** — zero call sites (grep over
   the whole app; not even a test imported it). `config_autofill.py` stays: it
   is a migration helper with its own test, and its docstring already
   disclaims runtime use.

## Contract Mirror Changes

- `QueryLogRecord` + `AuditRecord`: new optional `release_id` (backend model +
  TS mirror + this report; SSE event contract untouched — the field rides on
  observability records, never on wire events).
- Release manifest format: 4 new fields + `index_fingerprint`→`index_map`
  reshape + new hash formula. `ReleaseInfo` (the list-endpoint summary DTO)
  deliberately unchanged — the manifest file carries the detail; the list stays
  a summary, so no frontend change was needed.
- `Settings`: new `prompt_version` (env: `PROMPT_VERSION`).
- `DbService.__init__`: new optional `release_id` kwarg (additive).
- `chat_service.run_chat_stream`/`run_chat`: new optional `release_id` kwarg
  (additive).

## Gate Commands

```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p6.py -v
```
```text
collected 5 items — 5 passed
(manifest fields + tamper-invalidation; chat stamp; db-audit stamp;
 no-release→None degradation; Container pins active release at init)
```

```powershell
.venv\Scripts\python -m pytest        # full suite
```
```text
exit 0, 0 failed (199 passed, 2 skipped — the 2 are pre-existing
out-of-scope gates)
```

```powershell
.venv\Scripts\ruff format --check .   # 172 files already formatted
.venv\Scripts\ruff check .            # All checks passed!
```

Frontend: `vue-tsc` exit 0, `eslint` exit 0, `vitest` 12 passed,
`npm run build` succeeded (ChartPanel >500kB warning pre-existing).

## Manual Validation

Real uvicorn process, isolated port 5599, scratch `RELEASE_MANIFEST_DIR` +
`OBSERVABILITY_LOG_DIR` + sqlite file. The full lifecycle, in order:

**1. No release exists yet → records degrade to `null`, nothing breaks:**
```json
POST /api/chat {"message":"你好，测试一下",...} → 200
GET /api/observability/queries →
[{"request_id":"befd669e-...", "route":"chat", "release_id":null, ...}]
```

**2. Snapshot taken (real git commit = the P4 merge HEAD at time of run):**
```json
{
  "release_id": "rel-20260703-054943",
  "config_hash": "sha256:48114131...",
  "catalog_hash": "sha256:032d7f2f...",
  "index_map": {},
  "git_commit": "93b6c8c6a3f65894272f88d8841dd67cb851a488",
  "prompt_version": "unversioned",
  "model": {"llm": "glm-4-flash", "embedding": "embedding-3", "reranker": "none"},
  "active": true,
  "manifest_hash": "sha256:cd97c4a5..."
}
```

**3. Process killed + restarted (same dirs) → every new record stamped:**
```json
GET /api/observability/queries (after two more chats) →
[..., {"request_id":"494caa74-...", "route":"chat",
       "release_id":"rel-20260703-054943"},
      {"request_id":"a800b789-...", "route":"db",
       "release_id":"rel-20260703-054943"}]

GET /api/observability/audit →
[{"request_id":"a800b789-...", "db_slot":"sales_db",
  "query_id":"sales_order_detail",
  "release_id":"rel-20260703-054943", ...}]
```
The db-routed request `a800b789` carries the **same release_id in its query
log AND its audit record** — the cross-record join (request_id + release_id)
that "reproducibility spine" actually means. The pre-restart record keeps
`release_id: null`, correctly recording that it ran before any release existed.

**4. `GET /api/admin/releases`** lists the new-format manifest, hash-verified.

## Notes / Gaps

- `index_map` is a placeholder proxy until P8 builds real per-KB index
  versioning (which itself needs the never-wired per-KB collection routing
  fixed first — see plan doc §7c).
- `prompt_version` is a manual label, not a computed hash of actual prompt
  text. When prompts get extracted into versioned artifacts (no current plan),
  compute it instead.
- A long-running process does not notice a newer snapshot until restart — by
  design (immutable-release semantics). The P10 state machine is where
  explicit release switching/approval lives if it's ever needed.
- Next natural phases per the (now-reconciled) plan: P7 (Trace outbox +
  Evidence store + Core/Restricted split) or P8 (KB/index versioning).
