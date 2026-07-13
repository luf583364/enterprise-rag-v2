# P4 — observability flywheel + auth + KB management UI (plan + Codex handoff)

> Source of scope: [execution_plan.md](../migration/execution_plan.md) P4 row
> (`OBS01–03`, `UI01–03`, flags `FF_V2_OBSERVABILITY`/`FF_V2_UI`) + the P4 orphan
> capabilities. Contracts here are Claude's; Codex implements within them.
> Inherits iron laws #3 (frozen eval immutable, train/eval isolated), #4 (offline
> flywheel never touches the live path), #9 (single CitationItem), #10 (no silent
> contract change).

## Three pillars & sequencing (hard dependencies)

```
P4-A Observability + DB Audit (backend)   ← foundation; continues DB Audit Stage 3
        ↓ (logs/trace APIs exist)
P4-B Auth + Access-Policy role threading  ← admin routes must not ship unauthed
        ↓ (auth + admin API surface exist)
P4-C KB management three-column UI + file lifecycle
```

Do them in order. A is greenfield-safe; C's admin routes depend on B's auth.

## P4-A contracts (this increment)

**Records (`app/domain/observability/models.py`):**
- `QueryLogRecord`: `request_id`, `ts` (UTC iso), `route`, `query_type`,
  `kb_id|None`, `db_query_id|None`, `latency_ms`, `table_fact_hits`,
  `vector_hits`, `rerank_hits`, `refused: bool`, `reason_codes: list[str]`,
  `standalone_query: str` (sanitized; legacy rows may be empty),
  `answer_preview: str` (≤ configurable chars, **no raw evidence dump**),
  `schema_version: int`.
- `AuditRecord` (DB governance Stage 3): `request_id`, `ts`, `db_slot`,
  `query_id`, `query_type`, `slot_keys: list[str]` (**names only — never raw PII
  values**; hash or omit), `row_count`, `outcome: "ok|denied|error"`,
  `reason: str`, `latency_ms`. Emitted by `db_service` after each attempt.

**Sink (`app/domain/observability/sink.py` + infra):**
- `ObservabilitySink` protocol: `record_query(QueryLogRecord)`,
  `record_audit(AuditRecord)`. Default `NullSink` (off). `FF_V2_OBSERVABILITY` on
  → `JsonlSink` (append-only `logs/query_log/*.jsonl`, one record/line) or sqlite.
- **Off the hot path**: emitted *after* `DoneEvent` (or in a fire-and-forget
  hook), must never block/slow the SSE stream or change event timing/contract.
- No secrets, no absolute local paths, no raw PII in any record.

**Flywheel (offline only — iron law #4):**
- `app/domain/observability/badcase.py`: capture a query as a **pending** bad-case
  (manual flag or rule), stored in a `pending` queue. Promotion to train/golden
  is **human-approved only**; on promote, run the isolation check (exact/
  normalized overlap + literal Jaccard ≥ 0.8 ⇒ BLOCK, iron law #3) against the
  **frozen eval** before it may enter `train`. The live path never reads these.
- Offline eval harness reuses the existing frozen `tests/evaluation/` set; A/B
  runs the *same* frozen eval. No new eval data on the live path.

**API (`app/api/observability.py`, gated `FF_V2_OBSERVABILITY`, read-only):**
- `GET /api/observability/queries?limit&since` → recent QueryLogRecords (sanitized).
- `GET /api/observability/audit?limit` → recent AuditRecords.
- `GET /api/observability/badcases?status=pending|promoted`.
- `POST /api/observability/badcases/{id}/promote` (human action; runs isolation
  check; **this one needs auth — depends on P4-B**, leave behind the flag + a TODO).
- `POST /api/observability/bad-candidates/{request_id}/capture` (API-key
  protected): human captures an auto-screened candidate into the pending
  bad-case queue with `label`, `target_module`, optional `expected_answer`, and
  optional `note`; duplicate captures are idempotent by `source_request_id`.
- `PATCH /api/observability/badcases/{id}/review` (API-key protected): human
  saves pending-case review metadata before promote/reject; terminal cases are
  immutable.

**Acceptance:** OBS01–03 cases; live SSE timing/contract unchanged (regression
green); no PII/paths in logs; sink off by default; DB audit emitted for every
governed query attempt (ok/denied/error); promote blocked on isolation overlap.

## P4-B contracts (auth + Access-Policy role threading)

**Auth dependency (`app/api/auth.py`):** `require_api_key(x_api_key: Header, settings)`
— constant-time compare (`secrets.compare_digest`) of `X-API-Key` vs
`Settings.api_key`; **reject empty or the `change_me` placeholder** (an unset key
never grants access) → 401. Applied to **all `/api/admin/*`** (P4-C routes) and
the observability **`promote`** mutation (replace its P4-B TODO). `/api/chat`
stays open (public).

**Principal/role resolution (single seam — `app/api/auth.py::resolve_role`):**
`resolve_role(x_api_key, settings) -> str`: a valid key → `settings.admin_role`
(new setting, default `"admin"`); otherwise → `governed_query.default_role`
(`"system"`). One function so real user-auth can replace it later without
touching chat/db code.

**Role threading (make the Access Policy seam load-bearing):** thread
`role: str | None` through `run_chat_stream(role=…)` → `_run_db_answer(role=…)`
→ `db_service.query(role=role)`. The chat route resolves it via `resolve_role`
from the optional `X-API-Key`. `enforce_query_policy` already checks
`catalog_item.roles`; once a real role flows, an entry whose `roles` excludes the
caller returns `access_denied`. **Owner business truth:** the role→catalog-entry
(and later role→field) matrix — owner fills each catalog `roles` list (currently
all-open).

**Sensitive boundary:** reuse the citation whitelist (`api/citations.py`); add a
regression test asserting no absolute path / `kb_id` / `row_id` / raw DB column
beyond `result_fields` ever leaves via citations or DB results.

**Tests:** 401 on missing/bad/placeholder key + 200 on valid key (protected
route); `promote` requires a key; role threading (a role not in a catalog
entry's `roles` → `access_denied`); sensitive-boundary leak test.

**Unacceptable:** any admin route without auth; any absolute-path / internal-id leak.

## P4-C contracts — KB management (skeleton landed; Codex implements bodies)

Claude shipped the **skeleton** (route + DTO + auth surface final, UI three-column
shell wired, gates green); **Codex fills the 501 bodies + rich UI**. Modeled on V1
`admin/knowledge_controller.py` + `admin_static/kb_admin.html`, rebuilt typed.

**Backend (`app/api/admin.py`, gated `FF_V2_UI` + `require_api_key`):**
- Wired (real): `GET /api/admin/kb` (list + per-kb file counts), `POST /api/admin/kb`,
  `GET /api/admin/kb/{kb}/files`, `GET /api/admin/files/{id}`, `GET /api/admin/summary`.
- **501 TODO(codex)** (signature + DTO final): `DELETE /kb/{kb}` (cascade),
  `POST /files/{id}/enable`, `DELETE /files/{id}` (FileStore + vector delete_by_file),
  `GET /files/{id}/download` (stream bytes, **no abs path in response**),
  `POST /files/{id}/reprocess` (IngestionService re-run), `GET /vector/collections`
  + `POST /vector/clear` (VectorStore stats/clear, audit the clear).
- DTOs: `app/schemas/admin.py` (`AdminKb`/`AdminFile`/`AdminSummary`/`ActionResult`).
  `AdminFile.enabled` is a TODO seam (no real enable-state tracked yet).

**Frontend (Vue 3, `FF_V2_UI`):** `views/AdminView.vue` (three columns: KB ·
files · detail) + `components/admin/{KbColumn,FileColumn,DetailColumn}.vue` +
`api/admin.ts` (typed, sends `X-API-Key`) + `stores/admin.ts` (Pinia; key in
sessionStorage, never the repo) + `/admin` route + nav. `types/admin.ts` mirrors
the backend DTO (iron law #10 — keep in sync).

**Codex tasks:** (1) implement the 501 bodies above against FileStore /
IngestionService / VectorStore; (2) `DetailColumn` chunks/quality + query-log &
audit trace inspector (read `/api/observability`); (3) wire `AdminFile.enabled` to
a real per-file flag that excludes disabled files from retrieval; (4) tests for
each new body. **Unacceptable:** any admin route without auth; absolute-path /
internal-id leak; `CitationItem` field loss (iron law #9); silent SSE/DTO change
without updating all five iron-law #10 files.

> Owner business truth still pending: role→query/field matrix (P4-B), bad-case
> labels (human-approved only), status-enum labels already partly supplied.
