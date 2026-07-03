# P4 Report

Date: 2026-07-03

Implemented directly by Claude (user instruction: "继续p4", same direct-implementation
mode as P1-P3). This closes out the full P0-P4 alignment plan.

## Completed

- P4-1 query-catalog / datasources (`application/governance_service.py`):
  - `query_catalog_entries()` is a pure projection of `container.query_catalog`
    (the same `QueryCatalog` object the live DB-routing path already uses) — no
    new state, no mutation route. Catalog changes stay config-reviewed (iron law
    #3 territory), matching the route's existing docstring.
  - `datasource_infos()` projects `AppConfig.databases`. Deliberately does **not**
    attempt a live connection to decide status — "unreachable" here means
    "enabled but missing required connection fields" (`DatabaseSlotConfig
    .is_complete`), not a network probe. A governance read view shouldn't touch a
    real database just to render a status pill. Host is masked (`_mask()`: first
    2 + last 2 characters, `*` in between); password never leaves `AppConfig`.
  - `GET /query-catalog` and `GET /datasources` wired for real.
- P4-2 exports (same file):
  - `build_export()` bundles `badcases`/`queries`/`audit` to JSONL or CSV.
    Sanitization is inherited for free, not reimplemented: the export sources are
    already-sanitized domain records (`BadCaseRecord` has no raw slot values;
    `QueryLogRecord.answer_preview` is sanitized by a field_validator;
    `AuditRecord` carries `slot_keys` — key *names*, never the slot values) — so
    exporting them verbatim already satisfies "same rules as the JSONL sink,"
    because it's the same already-sanitized data, not new logic that could drift
    from it.
  - `POST /exports` now returns a real `Response` with `Content-Disposition:
    attachment` instead of a JSON body (its previous skeleton signature `-> dict`
    was fixed to `-> Response`, matching what it now actually returns).
- Test coverage: replaced the loose `test_p4_endpoints_locked` (`{200, 501}`
  pin) with `test_p4_1_query_catalog_and_datasources` (real content assertions,
  including "no `password` substring anywhere in the response") and added
  `test_p4_2_exports_are_downloadable_and_sanitized` (both formats, real
  Content-Disposition, real content). 9/9 tests in `test_gate_p3.py` pass, zero
  skips.
- Frontend: built the two pages the plan doc named as placeholders needing a
  real swap — `QueryCatalogPage.vue` and `DatasourcesPage.vue`, both genuinely
  new (they didn't exist before; the nav previously fell through to the generic
  `PlaceholderPage.vue`). Simple read-only tables, no editing, matching "简单列表
  即可，不做编辑." Wired into `routes.ts`'s `REAL_PAGES` map and `nav.ts`'s
  `ready` flags. New `console/api/mock/governance.ts` for `VITE_AI_CONSOLE_MOCK
  =true` demo mode, `getQueryCatalog()`/`getDatasources()` added to
  `console/api/index.ts` following the exact same real/mock branch pattern as
  every other console API function.

## Contract Mirror Changes

- `GET .../query-catalog`, `GET .../datasources`, `POST .../exports` — changed
  from unconditional 501 to real responses. The P0-era contract-pin coverage for
  the first two was upgraded (not just kept passing) to real content assertions,
  per the plan doc's explicit P4 Gate instruction.
- No `schemas/console.py` DTO shape changed — `QueryCatalogEntry`/`DatasourceInfo`/
  `ExportRequest` were already fully specified during the framework phase.
- New frontend-only types (`QueryCatalogEntry`, `DatasourceInfo`,
  `DatasourceStatus`) added to `console/api/types.ts`, mirroring the backend
  schema exactly (camelCase, since `schemas/console.py` uses `CamelModel`).
- `nav.ts`: `ready: true` added to the 数据源 / Query Catalog items (the field
  isn't consumed anywhere yet — grepped `ConsoleSidebar.vue`, no reference — but
  keeping it accurate matches the file's own comment: "Keep in sync with
  routes.ts").

## Gate Commands

### P3/P4 Gate (P4 lives in test_gate_p3.py per its own module docstring)
```powershell
cd apps/api
.venv\Scripts\python -m pytest app/tests/test_gate_p3.py -v
```
```text
collected 9 items
app\tests\test_gate_p3.py .........                                      [100%]
9 passed, 1 warning in 1.05s
```

### Backend
```powershell
.venv\Scripts\python -m pytest
```
```text
exit 0, 0 failed
```
```powershell
.venv\Scripts\ruff format --check .
.venv\Scripts\ruff check .
```
```text
172 files already formatted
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
build: vite built successfully — DatasourcesPage/QueryCatalogPage each built as
  their own lazy-loaded chunk (2.0kB / 2.2kB gzipped), confirming routes.ts's
  dynamic import wiring is correct
```

## Manual Validation

Real running uvicorn process, isolated scratch port 5499 (5100 held by a process
this session didn't start; 5173 — the frontend dev port — was also occupied,
almost certainly by the same concurrent session's own `npm run dev`, so in-browser
click-through wasn't attempted this phase either; both new pages went through the
full vue-tsc/eslint/vitest/build gate and reuse the exact same
ConsolePageHeader/StatusBadge/state-panel/table structure already visually
verified in TracesPage/BadCasesPage). Real process kill + restart against the
same SQLite file + JSONL log dir.

**The three exports, each pulling a real non-empty file** (P4 Gate's explicit
requirement):

```text
POST /api/admin/exports {"kind":"badcases","fmt":"jsonl","limit":100}
→ 268 bytes, Content-Disposition: attachment; filename="badcases.jsonl"
{"case_id":"757f3567-...","status":"pending","query":"P4 手工验证 bad case",
 "label":"p4_manual","metadata":{"source":"manual_validation"},...}

POST /api/admin/exports {"kind":"queries","fmt":"jsonl","limit":100}
→ 536 bytes, Content-Disposition: attachment; filename="queries.jsonl"
{"request_id":"5ef28467-...","route":"chat","answer_preview":"当前普通智能对话模型
 未配置，已收到你的问题：帮我查一下碳纤维参数。...",...}

POST /api/admin/exports {"kind":"audit","fmt":"jsonl","limit":100}
→ 296 bytes, Content-Disposition: attachment; filename="audit.jsonl"
{"request_id":"90474209-...","db_slot":"sales_db","query_id":"sales_order_detail",
 "slot_keys":["order_no"],"row_count":0,"outcome":"ok",...}
```

The audit export needed a real DB-routed chat call to populate (a plain chat
message never touches `db_service`, so audit stayed empty until one came
through) — sent `"订单 RD0792504250068 详情"`, got `route=db`, and the resulting
`AuditRecord` shows `slot_keys:["order_no"]` (the **key name**) with no trace of
the actual order number `RD0792504250068` anywhere in the export — confirms the
"no raw slot values" sanitization claim directly, not just by code inspection.

**CSV format**, same badcases data:
```csv
case_id,status,query,label,metadata,created_at,promoted_at,schema_version
757f3567-...,pending,P4 手工验证 bad case,p4_manual,"{""source"": ""manual_validation""}",...
```

**Query catalog and datasources, live**:
```json
GET /api/admin/query-catalog →
[{"queryId":"sales_order_detail","queryType":"sales_order",
  "description":"Query sales order details by RD order number.",
  "requiredSlots":["order_no"],"datasource":"sales_db"}, ...3 entries]

GET /api/admin/datasources →
[{"name":"express_db","dialect":"oracle","hostMasked":"17********05","status":"configured"},
 {"name":"sales_db","dialect":"oracle","hostMasked":"17********07","status":"configured"}]
```
Both are real entries from `apps/api/config/application.example.yaml` — not
fabricated fixture data.

**Restart survival**: killed the process, restarted against the same DB/log
dirs, no reseeding: re-exporting `badcases` produced a **byte-for-byte
identical** file (diffed, zero output).

## Notes / Gaps

- This closes the full P0-P4 plan (`docs/decisions/p0_p4_alignment_plan.md`).
  Every phase's Gate is green; every phase has a report with a real, live-
  verified transcript (`docs/reports/p0_report.md` through this one).
- `datasources()`'s "unreachable" status is config-completeness, not live
  connectivity — flagged in the code comment so nobody mistakes a green
  "configured" badge for "we just pinged it and it's up."
- The P6-P11 platform-vision plan, explicitly deprioritized behind P0-P4 at the
  start of this work, is the natural next thing to pick up if there's more to do
  — nothing in this phase touched it.
