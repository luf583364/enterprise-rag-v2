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

**Acceptance:** OBS01–03 cases; live SSE timing/contract unchanged (regression
green); no PII/paths in logs; sink off by default; DB audit emitted for every
governed query attempt (ok/denied/error); promote blocked on isolation overlap.

## P4-B contracts (next increment — outline)

API-key auth dependency (`app/api/auth.py`): `require_api_key` FastAPI dep reading
`X-API-Key` vs `API_KEY` env; applied to all `/api/admin/*` + observability
mutations. Sensitive boundary: reuse the citation whitelist; assert no absolute
paths/kb_id/row_id ever leave the API. Thread the authenticated principal's
`role` into `chat_service` → `db_service.query(role=…)` so the Access Policy seam
becomes load-bearing (owner supplies the role→catalog/field matrix). Unacceptable:
any admin route without auth, any absolute-path leak.

## P4-C contracts (next increment — outline)

Backend admin routes (`/api/admin/files/*`, `/api/admin/vector/*`, gated +
authed): KB CRUD, file enable/disable/delete/preview/download, collection
stats/clear (vs V1 `admin_routes.py`). Frontend three-column KB-management UI
(`FF_V2_UI`): KB list / file list+lifecycle / trace+log inspector. Single
`CitationItem` end-to-end (iron law #9). SSE/DTO changes update all five iron-law
#10 files.

> Owner business truth still pending: role→query/field matrix (P4-B), bad-case
> labels (human-approved only), status-enum labels already partly supplied.
