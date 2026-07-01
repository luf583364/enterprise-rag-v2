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
| **Observability** | ObservabilityConsole + Overview/Metric/Distribution/Donut/RequestTable/Flywheel/BadCaseWorkbench | `/observability` | **API key** |
| **数据中台 / Control console** | (V1 has none — new) the platform-vision top layer (统一控制台/数据中台) | `/console` | **API key** |

**数据中台 (control console) — reserve the nav slot now, fill in P6+.** The target
architecture's top layer manages the control-plane objects from
[platform_vision_p6plus.md](platform_vision_p6plus.md): Pipeline **Releases**
(list/diff/activate/rollback), **Experiments** + **Datasets**, **Query Catalog** +
**Policy** + **DataSource** registry, and the KB/Index version tree. Most of these
back-ends land in P6–P10, so the console ships as a **shell + section stubs now**
(each section = "P6+ TODO" placeholder wired to a typed api client), so the IA and
left-rail don't need re-architecting later. Knowledge + Observability are the two
sections that already have real backends (P4); the rest are stubs until their phase.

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

**Observability (`views/ObservabilityView.vue` — all new):** `OverviewPanel.vue`
(metric cards), `RouteDistribution.vue` (donut), `RequestLogTable.vue` (query
log), `AuditTable.vue`, `BadCaseWorkbench.vue` (promote gated by isolation).
Wire to `/api/observability/*` (P4-A) + future P6+ trace/evidence.

**数据中台 / Control console (`views/ConsoleView.vue` — new shell, stubs):** a
left section-nav + `<RouterView>` for `/console/*`: `ReleasesPanel.vue`
(list/diff/activate/rollback), `ExperimentsPanel.vue`, `DatasetsPanel.vue`,
`QueryCatalogPanel.vue`, `PolicyPanel.vue`, `DataSourcePanel.vue`, `IndexTreePanel.vue`.
Only KB + Observability have real backends today; each other panel is a typed
"P6+ TODO" stub reading a `stores/console.ts` client — so the console's IA is
final and P6–P10 just fills panels, no re-layout.

## 4. Design system

Adopt V1's tokens as `src/styles/tokens.css` (`:root`): brand `#1f4a85`
(hover `#163a6b`, soft `#eaf0fa`), bg `#f5f7fa`, surface `#fff`, border
`#e2e6ed`, text `#182135`/`#5a667a`/`#8794a8`; success/warning/danger; spacing
`--sp-*`, radius `--r-*`, `--sidebar-w:232px`. Icons: a single set (Tabler or
lucide) — pick one, typed. Enterprise, restrained, light; dark mode optional later.

## 5. Codex task list (build after P5, inside this plan)

1. `styles/tokens.css` + `AppShell.vue` + vue-router 3 routes + `stores/auth.ts`.
2. `stores/sessions.ts` + `SessionRail.vue` (session CRUD + history isolation guard).
3. Chat: evolve ChatView into ChatThread + adapt bubbles; `CitationBadges`/
   `EvidenceDrawer` from one `CitationItem[]`; `ChatInput` (KB picker + upload).
4. Knowledge: `KnowledgeView` + upload panel + file table/detail drawer + create
   dialog on `/api/admin/*`.
5. Observability: the console (overview/donut/log tables/bad-case workbench) on
   `/api/observability/*`.
6. 数据中台/Console: `ConsoleView` shell + nested `/console/*` section-nav +
   typed "P6+ TODO" panel stubs (Releases/Experiments/Datasets/Catalog/Policy/
   DataSource/IndexTree) + `stores/console.ts`. Ship the shell now; panels fill in P6–P10.
7. Keep the 7 vitest unit tests green; add component tests for new stores; Playwright
   E2E lands with the P5 CI (`ci-web`/`ci-e2e`).
8. **Use the UI-design skill** (visualize/show_widget or your equivalent) to design
   each area before implementing — produce a mockup for Knowledge, Observability,
   and the 数据中台 console (Chat is already designed in this session), matching the
   V1 enterprise-blue tokens; get owner sign-off on layout, then build.

**Hard constraints:** never modify V1 (`E:\VsCodeWorkStation\ai-chat-vue`); TS
strict, no `any`; single `CitationItem[]` end-to-end (#9); no silent SSE/DTO
change — update the five iron-law-#10 files together; `eslint` + `vue-tsc` clean.
Owner business truth stays owner's (which nav areas a role sees, if roles land).
