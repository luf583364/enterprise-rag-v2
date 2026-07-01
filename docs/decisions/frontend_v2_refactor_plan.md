# V2 frontend — refactor plan (reference V1, rebuild in TS; framework + Codex handoff)

> A **real rebuild**, not a copy. Reference: V1 frontend at
> `E:\VsCodeWorkStation\ai-chat-vue` (JS, Pinia, uiStore view-switching) —
> **read-only, never modified** (clean version isolation). V2 is Vue 3 +
> **TypeScript + vue-router**, wired to V2's **frozen SSE contract**. Where V1 and
> V2 conflict, V2 gets a new design (below). Claude owns this plan + the design +
> the skeleton; **Codex builds it after finishing P5**. Design system = V1's
> enterprise-blue tokens, carried into V2.

## 1. Information architecture (3 areas + auth model)

V1 switches views via `uiStore.currentView`. **V2 uses vue-router** (already the
convention): `/` chat · `/knowledge` · `/observability`. Shared app shell: left
rail (brand + nav + session history + user/key) + main pane.

| Area | V1 reference | V2 route | Auth |
|---|---|---|---|
| **Chat** | App.vue + ChatContainer/MessageList/MessageBubble/CitationBadges/EvidenceDrawer/ThinkingTrace/InputWrapper/Sidebar | `/` | **open** (chat is public) |
| **Knowledge** | KnowledgeCenter + KB sidebar/upload/file-table/detail-dialog/log/create | `/knowledge` | **API key** (admin) |
| **数据中台 (data platform / console)** | **ObservabilityConsole** (its own left rail) — Overview + flywheel entry cards, **BadCaseWorkbench** (per-target attribution taxonomy + dataset split + sample_weight + transfer-to-flywheel + promote), RequestLogTable, Router/Retrieval eval + FlywheelTabs, trace/result/delete modals | `/console` | **API key** |

**数据中台 = V1's ObservabilityConsole (it already exists and is rich — corrected).**
Not a thin new page: V1 ships a mature observability + flywheel + bad-case
console. V2's `/console` **faithfully references it**, wired to the V2 backend that
exists (P4-A query log / audit / bad-case + the flywheel export/promote scripts).
The per-target attribution taxonomy (retrieval: `missing_docs`/`low_rank`/
`chunk_issue`/`table_parse_issue`/`wrong_collection`…; db: `wrong_sql_type`/
`missing_slot`/`wrong_result_scope`/`db_no_rows`…) + dataset `split` + `sample_weight`
are **owner business truth carried from V1** — reuse them.
**P6+ extends the same console** with added sections (Pipeline **Releases**
list/diff/activate/rollback, **Experiments**/**Datasets**, **Query Catalog**/
**Policy**/**DataSource** registry, KB/Index version tree). Those panels land in
P6–P10 as typed "TODO" stubs so the console IA is final now — no re-layout later.

**Auth conflict → new V2 design.** V1 has a full username/password `LoginView`
gating everything. V2's backend (P4-B) is **API-key + open chat**: keep chat
open; the `X-API-Key` (sessionStorage, `stores/auth.ts`) gates Knowledge +
Observability mutations. No login wall. A real user-login is a P6+/platform item.

## 2. SSE-contract wiring (the load-bearing difference)

V1's chat renders a loose `trace[] + delta + citations + table + done{reply}`.
**V2's contract is frozen** (iron law #10): `start → context → route → (retrieval
| table)? → answer_delta* → citations → done` (+ `warning`/`error`). Reuse V1's
*UX* (trace panel, citation badges, evidence drawer, DB table bubble) but bind to
V2 events — most of this already exists in `stores/chat.ts` + `utils/sseParser.ts`:

| V1 concept | V2 event → render |
|---|---|
| trace stages | `route`(route + **reason_codes**) + `retrieval`(table_fact/vector/rerank hits) → TracePanel |
| `delta` | **`answer_delta`** (not `delta`) → streamed bubble |
| citations | `citations` (whitelisted `CitationItem[]`, **single source**, iron law #9) → CitationBadges + EvidenceDrawer |
| table | `table` (DB result: columns/rows/table_name) → table bubble |
| done{reply} | `done`(request_id, latency) → finalize; no second answer field |

## 3. Component tree (reuse-concept / adapt / new)

**Shell:** `AppShell.vue` (left rail + `<RouterView>`), `SessionRail.vue`
(sessions + nav; **new — V2 has no session mgmt yet**), `stores/auth.ts` (API key).

**Chat (`views/ChatView.vue` — evolve the existing one):** `ChatThread.vue`
(adapt MessageList), `MessageBubble.vue` (have; add table + error/retry),
`CitationBadges.vue` + `EvidenceDrawer.vue` (new, from one `CitationItem[]`),
`TracePanel.vue` (have; already shows reason_codes), `ChatInput.vue` (adapt
InputWrapper: KB picker + upload + send; drop V1's model/chat-mode toggles unless
the backend exposes them), welcome empty-state (adapt).
**Sessions:** `stores/sessions.ts` (new — per-session isolation matters for
context/history discipline; mirror V1's `collectChatHistory` guard: never leak
another session's messages mid-flight).

**Knowledge (`views/KnowledgeView.vue`):** fold the existing 3-column AdminView
into a richer layout referencing V1 — `KbSidebar.vue`, `UploadPanel.vue` (new —
V2 has no upload UI yet), `FileTable.vue` (adapt FileColumn), `FileDetailDrawer.vue`
(adapt DetailColumn: chunks/quality + status badge + process log), `KbCreateDialog.vue`.
Wire to `/api/admin/*` (P4-C) + `/api/knowledge-bases`.

**数据中台 (`views/ConsoleView.vue` — its own left rail, references V1's
ObservabilityConsole):** section-nav + `<RouterView>` for `/console/*`. Keep V1's
layout; rebuild in TS on V2 contracts. **Owner decision 2026-07-01: Track A now +
V1-rich features as backend-gated stubs (no fake UI).**

**Track A — build faithfully now (V2 backend exists, P4-A):**
- `RequestLogTable.vue` + `AuditTable.vue` → `/api/observability/{queries,audit}`
  (QueryLogRecord / AuditRecord).
- `BadCasePanel.vue` — list + **promote gated by the isolation门** →
  `/api/observability/badcases` + the flywheel scripts. (The *basic* workbench only.)
- `RouteDistribution.vue` (donut) + `OverviewPanel.vue` (metric cards) — aggregate
  client-side from the query/audit logs (no summary endpoint yet).

**Track B — V1-rich, V2 backend can't support yet → typed "TODO" stub, gated on
backend:** BadCaseWorkbench's **per-target attribution taxonomy** (retrieval:
missing_docs/low_rank/chunk_issue/table_parse_issue/wrong_collection…; db:
wrong_sql_type/missing_slot/wrong_result_scope/db_no_rows…), **dataset `split` +
`sample_weight`**, **multi-flywheel** transfer (Router/Retrieval/DB/Rerank),
**KPI summary** (success/citation-coverage/policy-deny rates), Router/Retrieval
**eval reports**, span-level **trace detail**. These need backend extensions —
extend `BadCaseRecord` (target/attribution/split/weight), add a summary/metrics
endpoint, add the span model — folded into a **P4 observability
extension / P6–P7 (Span, observability maturity) / P10 (experiments)**. Reuse V1's
taxonomy + split/weight semantics verbatim (owner business truth) when the backend lands.

**Reserved P6–P10 panels (typed stubs, `stores/console.ts`):** `ReleasesPanel`
(list/diff/activate/rollback), `ExperimentsPanel`, `DatasetsPanel`,
`QueryCatalogPanel`, `PolicyPanel`, `DataSourcePanel`, `IndexTreePanel`. Ship the
shell + Track A now; the IA is final so later phases just fill panels, no re-layout.

## 4. Design system

Adopt V1's tokens as `src/styles/tokens.css` (`:root`): brand `#1f4a85`
(hover `#163a6b`, soft `#eaf0fa`), bg `#f5f7fa`, surface `#fff`, border
`#e2e6ed`, text `#182135`/`#5a667a`/`#8794a8`; success/warning/danger; spacing
`--sp-*`, radius `--r-*`, `--sidebar-w:232px`. Icons: a single set (Tabler or
lucide) — pick one, typed. Enterprise, restrained, light; dark mode optional later.

## 5. Codex task list (build after P5, inside this plan)

1. `styles/tokens.css` + `AppShell.vue` + vue-router 4 routes (`/` `/knowledge`
   `/console`) + `stores/auth.ts`.
2. `stores/sessions.ts` + `SessionRail.vue` (session CRUD + history isolation guard).
3. Chat: evolve ChatView into ChatThread + adapt bubbles; `CitationBadges`/
   `EvidenceDrawer` from one `CitationItem[]`; `ChatInput` (KB picker + upload).
4. Knowledge: `KnowledgeView` + upload panel + file table/detail drawer + create
   dialog on `/api/admin/*`.
5. 数据中台 (`/console`): `ConsoleView` (own left rail) faithfully rebuilding V1's
   ObservabilityConsole — Overview + flywheel entries, BadCaseWorkbench (attribution
   taxonomy + split/sample_weight + promote-isolation), RequestLog/Audit tables,
   route donut, trace/result/delete modals — on `/api/observability/*` + flywheel
   scripts. Reserve the P6–P10 panels (Releases/Experiments/Datasets/Catalog/Policy/
   DataSource/IndexTree) as typed "TODO" stubs (`stores/console.ts`) — shell now,
   panels later.
6. Keep the 7 vitest unit tests green; add component tests for new stores; Playwright
   E2E lands with the P5 CI (`ci-web`/`ci-e2e`).
7. **Use the UI-design skill** (visualize/show_widget or your equivalent) to design
   each area before implementing — produce a mockup for Knowledge and the 数据中台
   console (Chat is already designed in this session), matching the
   V1 enterprise-blue tokens; get owner sign-off on layout, then build.

**Hard constraints:** never modify V1 (`E:\VsCodeWorkStation\ai-chat-vue`); TS
strict, no `any`; single `CitationItem[]` end-to-end (#9); no silent SSE/DTO
change — update the five iron-law-#10 files together; `eslint` + `vue-tsc` clean.
Owner business truth stays owner's (which nav areas a role sees, if roles land).
