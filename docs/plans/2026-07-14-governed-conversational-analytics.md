# Governed Conversational Analytics Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Turn the current Business Workspace validation prototype into a governed conversational analytics capability: users can ask for an approved metric over a year, quarter, month, custom period, comparison, trend, or ranking; the application deterministically calculates the answer, selects a compact visual presentation, exposes query-scoped details, and exports an immutable final report.

**Architecture:** Keep the existing FastAPI + Pydantic + governed query builder + Vue stack. Add a stricter semantic planner and a deterministic presentation layer on top of the existing `AnalyticsQueryPlan` / `StructuredAnalysisResult` contract. A report snapshot remains the sole export input. Do not embed or replace the application with WrenAI, Cube, Vanna, Lightdash, or Evidence.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite validation snapshots, SQLAlchemy/Alembic where persistence is needed, Vue 3, TypeScript, Pinia, ECharts, Vitest, pytest.

---

## 1. Why this plan exists

The current implementation already has valuable foundations:

- a canonical sales model, metric and dimension registries, role filtering, and a P9-governed SQL validator;
- Decimal-only calculations and a structured analytics result;
- a local `LF_CESHI` validation snapshot that is built read-only from the test sources;
- a result card that can render existing KPI cards, charts, tables, and report export entry points.

It is nevertheless a validation prototype, not yet a reliable conversational BI product. For example, a request such as “2020 年每月销售情况” can fall through to general chat, and a question containing two explicit years can be represented as a single total instead of a comparison. The UI consequently has to infer too much from generic `charts` and `tables` fields.

The target is deliberately bounded: **free expression over approved concepts**, rather than arbitrary SQL over arbitrary columns. This is how the product can be flexible without becoming an unsafe, untestable NL2SQL system.

## 2. External references and the parts to adopt

| Reference | Useful pattern to adopt | Explicitly not adopting |
| --- | --- | --- |
| [WrenAI](https://github.com/Canner/WrenAI) | Versionable semantic model, retrieval of approved business context, plan validation before execution, structured errors | Its runtime, deployment topology, and direct data-source integration |
| [Cube](https://github.com/cube-js/cube) | Define metrics, dimensions, joins, and access policy once as the semantic contract | A second semantic-layer service or API gateway |
| [Vanna](https://github.com/vanna-ai/vanna) | Visible “understand → calculate → visualize” experience and auditable query artifacts | LLM-generated executable SQL; the repository is archived and is reference-only |
| [Lightdash](https://github.com/lightdash/lightdash) | Drill-down from aggregates to query-scoped rows, reusable chart vocabulary, saved reports | Its dbt dependency and dashboard product model |
| [Evidence](https://github.com/evidence-dev/evidence) | Reports as deterministic data plus Markdown/HTML presentation | Its separate report application and static-site workflow |

The design principle is therefore: **our semantic registries are the Cube/Wren-style contract; our governed query builder is the only executor; our result card is the Lightdash-style exploration surface; our immutable report snapshot is the Evidence-style final artifact.**

## 3. Product contract and non-goals

### 3.1 Supported question shape

Each accepted request must resolve to the following closed vocabulary:

```text
time range + approved metric(s) + approved dimension(s) + operation + optional filter/sort
```

Examples that must work once the corresponding registry entries are `ready`:

| Question | Deterministic plan |
| --- | --- |
| `2020 年销售额、订单数和平均订单金额` | 2020 annual total, three metrics |
| `2020 年第三季度销售额` | 2020-07-01 to 2020-09-30 total |
| `2020 年每月销售额趋势` | 2020 monthly trend, sales amount |
| `对比 2019 和 2020 年销售额及订单数` | Two explicit annual periods and comparison KPI/table/chart |
| `2020 年 Top 10 客户销售额` | Annual customer ranking, sales amount, top 10 |
| `2020 年各月订单数` | Monthly trend, order count |

### 3.2 Deliberately unsupported requests

- No user-provided SQL, `SELECT *`, raw schema exploration, or general NL2SQL.
- No causal conclusion, forecasting, root-cause assertion, or recommendation without an explicitly approved model and evidence source.
- No production Oracle/MySQL read path by default. The local `LF_CESHI` snapshot remains a labelled validation source until the owner approves a separate production-binding gate.
- No “all database records” display. Details mean all **authorized rows within the resolved analysis scope**, subject to pagination and export limits.
- No data transformation or re-query when exporting a report snapshot.

### 3.3 Owner decisions required before production enablement

These are not implementation guesses:

1. Confirm the business definition of a completed order (the current snapshot notes `ORDERSTATE=5` as provisional).
2. Approve every production metric and dimension definition, especially product and region mappings.
3. Approve the set of raw detail fields and role-based masking rules.
4. Approve source freshness/SLA and the refresh ownership for a real source binding.
5. Approve the production access, audit, and release gate.

## 4. Target flow and contracts

```mermaid
flowchart LR
  Q[User question] --> N[Normalizer and intent parser]
  N --> P[AnalyticsQueryPlan]
  P --> V[Registry, role, time and SQL validation]
  V -->|accepted| E[Governed query executor]
  V -->|unsupported or ambiguous| C[Clarify with supported examples]
  E --> S[Decimal statistics]
  S --> R[StructuredAnalysisResult]
  R --> X[Deterministic PresentationSpec]
  X --> U[Vue KPI + chart + conclusion + details]
  R --> RS[Immutable report snapshot]
  RS --> EX[CSV / XLSX / HTML / Markdown export]
```

### 4.1 Add a presentation contract, not a second rendering engine

Extend `StructuredAnalysisResult` with an optional, backward-compatible `presentation` object and mirror it in `packages/shared-types/src/analytics.ts`. It is built by Python rules, never by an LLM.

```text
PresentationSpec
  title: string
  summary: string
  primary_chart: line | bar | comparison_bar | pie | none
  detail_mode: none | aggregate_table | pageable_rows
  primary_table_index: integer | null
  comparison_labels: { current, previous } | null
  display_order: [kpis, chart, summary, table, details]
```

`ChartPayload` continues to carry data; `PresentationSpec` only tells the frontend how to present it. Charts are selected by analysis type, not by a model improvising a visual layout.

### 4.2 Stable visual vocabulary

Use only these templates in the first release:

| Result shape | Layout |
| --- | --- |
| Single-period total | 1–3 KPIs, one compact aggregate table, one short description |
| Period comparison | current/previous KPI deltas, two-period comparison bar chart, compact comparison table |
| Monthly/quarterly trend | 1–3 KPIs, line chart, period table |
| Top N ranking | KPI, horizontal bar chart, ranked table |
| Distribution/share | KPI, pie/donut only for ≤ 8 categories; otherwise bar chart, table |
| Detail query | scope summary, pageable table; no decorative chart by default |

The card must remain simpler than the visual mockups: one main chart, one concise evidence-based description, and a collapsed/explicit details action. Do not render several charts merely because data happens to be available.

### 4.3 Truthful request-state feedback

The analytics endpoint is currently one-shot JSON, so it must not pretend that the browser has a server-side streaming trace. The frontend may show local phases — `识别问题` → `校验口径` → `计算结果` → `渲染完成` — and show actual API timing/plan ID after completion. A later streaming design may reuse only existing SSE contracts; it must not silently change `events.py` or create ungoverned event types.

## 5. Delivery sequence

Each item is a separate, reviewable patch. Do not combine all phases into one large change. No `git add`, commit, or production database access is part of this plan.

### Phase A — Freeze the semantic acceptance corpus

#### Task A1: Add executable question examples before parser changes

**Files:**

- Create `apps/api/app/tests/fixtures/analytics_question_cases.json`
- Modify `apps/api/app/tests/test_analytics_planner.py`
- Modify `apps/api/app/tests/test_analytics_golden.py`
- Modify `docs/decisions/` only if an owner-approved semantic decision is made

**Steps:**

1. Add a table-driven corpus for totals, month/quarter/year ranges, explicit two-period comparisons, trends, rankings, no-data results, unsupported dimension requests, and causal questions.
2. For every accepted case, record the expected plan fields and Decimal string facts calculated directly against `apps/api/data/lf_ceshi_analytics.db`; do not hand-estimate values.
3. Include natural variants such as `2020年各月销售情况`, `2020年逐月销售额`, and `2020年每月订单数` so a single keyword match cannot masquerade as coverage.
4. Assert unsupported terms produce a clarification decision with a supported-concept list, never general-chat fabrication.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py app/tests/test_analytics_golden.py -q
```

### Phase B — Make time and comparison intent explicit

#### Task B1: Expand the pure time parser

**Files:**

- Modify `apps/api/app/domain/analytics/time_model.py`
- Modify `apps/api/app/domain/analytics/planner.py`
- Modify `apps/api/app/tests/test_analytics_planner.py`

**Steps:**

1. Add pure parse functions for `YYYY年`, `YYYY年Q1/第一季度`, `YYYY年M月`, `YYYY年上半年/下半年`, explicit date intervals, and explicit two-period requests.
2. Preserve Asia/Shanghai boundaries, leap-year month ends, and Monday-start weeks.
3. Represent two named periods explicitly in `AnalyticsQueryPlan` rather than overloading `yoy`/`mom`; preserve old `comparison` behavior for existing callers.
4. Reject incomplete forms such as `第三季度销售额` when no reference year is safe; return a structured clarification payload.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py -q
```

#### Task B2: Make operation recognition deterministic and explainable

**Files:**

- Modify `apps/api/app/domain/analytics/planner.py`
- Modify `apps/api/app/domain/analytics/metric_registry.py`
- Modify `apps/api/app/domain/analytics/dimension_registry.py`
- Modify `apps/api/app/tests/test_analytics_planner.py`

**Steps:**

1. Centralize aliases for metrics, dimensions, time-grain words, ranking, comparison, and detail requests; do not add another collection of disconnected `if` predicates.
2. Distinguish `总览`, `趋势`, `对比`, `排名`, `占比`, and `明细` in the planner reason and plan type.
3. Keep `ready` versus `pending_owner_confirmation` enforcement in the existing registries and prove it for both rule and LLM-fallback plans.
4. Return a clear `clarify` decision when a desired dimension is not ready in the active source profile.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py -q
```

### Phase C — Complete governed calculations without widening SQL

#### Task C1: Support period grouping and named-period comparison in the existing query/statistics path

**Files:**

- Modify `apps/api/app/domain/analytics/query_builder.py`
- Modify `apps/api/app/domain/analytics/statistical.py`
- Modify `apps/api/app/domain/analytics/narrative.py`
- Modify `apps/api/app/tests/test_analytics_query_builder.py`
- Create or modify `apps/api/app/tests/test_analytics_statistics.py`

**Steps:**

1. Reuse `validate_governed_template()` and the P9 catalog validator for every new query template; do not introduce raw `execute_sql` or interpolate values.
2. Calculate monthly and quarterly groupings using canonical `sale_date`; calculate named-period comparison values from deterministic record scopes.
3. Keep every amount, count, ratio, delta, and share in `Decimal`; API JSON remains a string representation.
4. Keep `avg_order_value` derived from `sum / count_distinct`; reject cross-unit quantity aggregation where no conversion table exists.
5. Add data-driven tests against the LF_CESHI snapshot fixture and unit tests for unknown buckets, zero baseline, no data, and mixed quantity units.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_query_builder.py app/tests/test_analytics_statistics.py app/tests/test_analytics_golden.py -q
```

#### Task C2: Add a first-class query-scoped detail result

**Files:**

- Modify `apps/api/app/domain/analytics/statistical.py`
- Modify `apps/api/app/application/business_service.py`
- Modify `apps/api/app/api/chat.py`
- Create `apps/api/app/schemas/business_analytics.py` if the existing request/response schema needs a dedicated module
- Create `apps/api/app/tests/test_business_analytics_details.py`

**Steps:**

1. Define a role-filtered detail projection with an approved column allow-list; it must not expose every raw source column by default.
2. Return `detail_summary` (authorized row count, display columns, page size, source scope) with the analysis response; only return the first page in the response.
3. Add an explicit, authenticated REST detail-page endpoint with a stable cursor or offset plus a server-side maximum page size. Add a schema and route tests.
4. Bind a detail page to the resolved plan/result scope and data-as-of token; it must not re-interpret arbitrary client-provided filters.
5. Audit denied field/page requests through the existing audit/outbox mechanism.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_business_analytics_service.py app/tests/test_business_analytics_details.py -q
```

### Phase D — Publish a deterministic result-to-presentation contract

#### Task D1: Generate `PresentationSpec` on the backend

**Files:**

- Create `apps/api/app/domain/analytics/presentation.py`
- Modify `apps/api/app/domain/analytics/statistical.py`
- Modify `apps/api/app/tests/test_analytics_presentation.py`
- Modify `apps/api/app/tests/test_business_analytics_service.py`

**Steps:**

1. Implement a pure `build_presentation(plan, result)` function using the six templates in §4.2.
2. Set a maximum of one primary chart and one primary aggregate table per card.
3. Use a bar chart rather than pie for more than eight categories; choose `none` for detail-only/no-data results.
4. Derive a short result summary only from `narrative_facts`; verify that every number in the summary appears in the structured result.
5. Add test snapshots of the presentation contract for total, trend, comparison, ranking, distribution, detail, and empty result.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_presentation.py app/tests/test_business_analytics_service.py -q
```

#### Task D2: Mirror the contract and simplify the result card

**Files:**

- Modify `packages/shared-types/src/analytics.ts`
- Modify `apps/web/src/api/business.ts`
- Modify `apps/web/src/components/business/AnalysisMessageCard.vue`
- Modify `apps/web/src/components/business/AnalysisMessageCard.test.ts`
- Modify `apps/web/src/stores/dialogue.ts`
- Modify `apps/web/src/stores/dialogue.business.test.ts`

**Steps:**

1. Mirror all new backend fields exactly; Decimal values remain `string` types and must never be reparsed for arithmetic in Vue.
2. Make `AnalysisMessageCard` compose existing `MetricCard`, `ChartPanel`, and `DynamicResultTable`; do not rewrite them or change their required props.
3. Render title/source/time → KPIs → one chart → short description → explicit “查看明细” → export. The narrative evidence panel becomes secondary rather than the visual focus.
4. Display a source badge that distinguishes `validation_snapshot` from an approved production binding; never label a snapshot as real-time Oracle data.
5. Replace generic loading copy with local truthful phases, and test error, empty, and narrow-screen states.

**Verification:**

```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint src/api/business.ts src/components/business/AnalysisMessageCard.vue src/stores/dialogue.ts --ext .ts,.vue
npx vitest run src/api/business.test.ts src/components/business/AnalysisMessageCard.test.ts src/stores/dialogue.business.test.ts
```

### Phase E — Detail drill-down and report export close the loop

#### Task E1: Persist an analysis snapshot suitable for drill-down and export

**Files:**

- Create an Alembic revision under `apps/api/alembic/versions/`
- Modify `apps/api/app/domain/reporting/snapshot.py`
- Modify `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- Modify `apps/api/app/application/report_service.py`
- Modify `apps/api/app/tests/test_report_service.py`
- Modify `apps/api/app/tests/test_reports_api.py`

**Steps:**

1. Add immutable, hashed analysis/detail snapshot storage; a snapshot stores the resolved plan, structured aggregate result, approved detail projection, data-as-of, source metadata, and row count.
2. Re-generation creates a new version. Existing snapshot content and hash never change after a later source refresh.
3. Store enough exact detail content (or an immutable, hashed detail artifact) that export never reruns the analytics plan against live data.
4. Apply hard row/file limits; if a scope exceeds the export policy, explicitly reject or require the user to reduce the scope. Never silently truncate.
5. Run the migration against an empty temporary application database in tests; do not touch `data/app.db` manually.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_report_service.py app/tests/test_reports_api.py -q
```

#### Task E2: Make the existing export service consume the new snapshot only

**Files:**

- Modify `apps/api/app/domain/reporting/export_renderer.py`
- Modify `apps/api/app/api/reports.py`
- Modify `apps/api/app/tests/test_export_consistency.py`
- Modify `apps/api/app/tests/test_export_limits.py`
- Modify `apps/api/app/tests/test_export_permissions.py`
- Modify `apps/web/src/components/business/AnalysisMessageCard.vue`
- Create or modify `apps/web/src/api/reports.ts`
- Create or modify `apps/web/src/components/business/AnalysisExportMenu.vue`

**Steps:**

1. Wire the card’s export action to create/select the immutable analysis report snapshot, then poll the existing report job endpoint if generation is asynchronous.
2. Export only approved formats: HTML/Markdown report, CSV detail, XLSX with `摘要`, `图表数据`, and `查询明细` sheets when those sections exist. Keep PDF unsupported with a clear message and audit record.
3. Preserve Chinese filename/content encoding and `Content-Disposition` behavior.
4. Ensure every export request, permission denial, hash mismatch, and size limit is audited through the existing outbox path.
5. Test that a stored report and every exported format have matching aggregate values and that export does not call the SQL executor.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_export_renderer.py app/tests/test_export_consistency.py app/tests/test_export_limits.py app/tests/test_export_permissions.py -q
cd ../../apps/web
npx vitest run src/components/business/AnalysisMessageCard.test.ts
```

### Phase F — Evaluation, rollout, and owner gate

#### Task F1: Build an auditable release evaluation

**Files:**

- Modify `apps/api/app/tests/test_analytics_golden.py`
- Create `apps/api/scripts/business_analytics_acceptance.py`
- Create `docs/reports/business-workspace/conversational_analytics_acceptance.md`

**Steps:**

1. Run every frozen question case against the selected snapshot and compare plan fields, Decimal-string facts, table ordering, chart type, source label, and detail row count.
2. Add phrase-variation cases to prove that reasonable synonyms map to the same approved plan rather than silently falling back to general chat.
3. Record unsupported/ambiguous question behavior, role-denial behavior, no-data behavior, export hash behavior, and source freshness label.
4. Report failures by category; do not weaken assertions or relabel a failure as an LLM limitation.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe apps/scripts/business_analytics_acceptance.py
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_golden.py app/tests/test_analytics_planner.py app/tests/test_business_analytics_service.py -q
```

#### Task F2: Final regression and handoff

**Files:**

- Update `docs/reports/business-workspace/conversational_analytics_acceptance.md`
- Update an ADR under `docs/decisions/` only for decisions that have been owner-approved

**Steps:**

1. Confirm no SSE event/DTO contract changed accidentally; if one did, update all five frozen-contract consumers in the same patch and add regression coverage.
2. Confirm the validation snapshot badge and production-binding gate wording are visible in the web UI.
3. Manually test the six result templates, no-data and error states, narrow viewport, details pagination, and every export format.
4. Ask the owner to approve the semantic definitions and production-binding checklist before enabling any production source. Do not enable it as part of this plan.

**Verification:**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m ruff check .
cd ../web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
cd ../..
git diff --check
```

## 6. Release criteria

The owner can consider the capability ready for an approved data source only when all of the following are true:

1. The acceptance corpus passes for all supported time grains, comparisons, metrics, dimensions, no-data, and denial cases.
2. Every returned numeric fact is a Decimal string verified against deterministic SQL/Python truth.
3. Every visual template is selected deterministically and has a tested empty/error/responsive state.
4. Detail pages and exports are constrained to the authorized resolved scope, and the export renderer reads immutable snapshot content only.
5. Source metadata and freshness are truthful; production binding is still disabled until the five owner decisions in §3.3 are complete.
6. Backend, frontend, regression, lint, build, and `git diff --check` gates are green.

## 7. First implementation slice to approve

Start with **Phase A + Phase B + Task C1 only**. That slice fixes the product’s most visible trust gap: reasonable annual/monthly/quarterly/comparison questions resolve to a correctly governed plan and correct numeric answer. It adds no production database path, no new report storage, and no visual redesign beyond the existing card.

After the owner confirms the semantic corpus and the result shape, proceed to the presentation/detail/export slices. This keeps business meaning reviewable before UI and persistence work are built on top of it.
