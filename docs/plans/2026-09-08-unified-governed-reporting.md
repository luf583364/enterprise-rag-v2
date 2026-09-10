# Unified Governed Reporting Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Deliver one governed reporting capability that accepts explicit or clarified natural-language requests, generates immutable sales daily/weekly/monthly reports through the existing five-layer runtime, exposes report history and exports in the report center, and later adds authorized recurring generation, in-app delivery, and logistics reports.

**Architecture:** Keep `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` as the only runtime chain. Query Routing resolves a typed report request; Execution compiles registered analytics capabilities into the existing plan executor; Evidence and Analysis verify every material number and claim; Delivery freezes a versioned report snapshot and renders HTML/PDF/XLSX/CSV. A durable scheduling control-plane worker may submit an already approved, pre-resolved request into this same chain, but may not create a second analytics/report orchestration path. Legacy reports and ReportSnapshotV3 remain readable and provide rollback compatibility while new writes use ReportSnapshotV4.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy/Alembic, SQLite control-plane persistence, read-only Oracle analytics, Vue 3, TypeScript, Pinia, Vite, pytest, Vitest, Playwright.

---

## Confirmed product decisions

This plan records the owner's confirmed answers from the report-generation review. Changing any item below requires updating the governing ADR before implementation continues.

- The target product supports on-demand chat generation, recurring generation, and authorized delivery. Rollout is phased.
- Sales ships first. Logistics follows through the same contracts and extension points.
- New report generation uses the current five-layer runtime. The old `/api/reports/generate` path becomes compatibility-only and is removed only after cutover approval.
- Standard reports and ad hoc reports are both supported. Only published standard templates can be scheduled.
- An ad hoc report freezes the exact current or explicitly selected historical deliverable Analysis closure, anchored by its `AnalysisOutputEnvelope` and `VerifiedAnalysisSnapshot`; it never re-queries data. Promotion to a schedulable standard template requires approval.
- Sales V1 uses the existing approved definitions for sales order count, sales amount total, and actual payable.
- The first supported periods are day, week, and month. Quarter, half-year, and year stay on the compatibility path until a later plan.
- Daily profile: three KPIs, prior-day comparison, trailing seven-day trend, and limitations.
- Weekly profile: three KPIs, prior-week comparison, daily trend, and limitations.
- Monthly profile: three KPIs, prior-month comparison, trailing twelve-month trend, optional year-over-year comparison, and limitations.
- An explicit, complete report command runs immediately. An ambiguous request asks only for unresolved blocking slots.
- A missing date means the previous completed period. “本日/本周/本月” means a current-to-date progress report compared with the same elapsed part of the prior period. An explicit date selects that exact period.
- Generation freezes the snapshot and HTML first. PDF/XLSX/CSV are produced on demand. Markdown is outside V1.
- A standard report requires all three core KPIs. Missing core evidence, authorization failure, citation failure, or unresolved conflict fails closed.
- Missing optional sections may create a limited report only when core evidence, permissions, and citations are valid. The limitation is prominent and may be delivered automatically.
- Suggestions and inferences are allowed when labeled. Causal claims require an approved method and supporting evidence.
- Exact repeated inputs reuse the same snapshot. A data refresh creates a new version only when metrics, conclusions, limitations, or the content hash change.
- A corrected version supersedes the old version, preserves immutable history, and notifies the original recipients who are still authorized.
- The report center groups by report definition and period, shows the latest version first, preserves version history, supports archive, and keeps legacy snapshots read-only.
- Recurring definitions are organization-owned and have an accountable owner. Each run re-resolves the owner's permissions and scope and suspends when the owner loses access.
- V1 schedule scope is limited to authorized data source, organization, and department. Customer, product, and region scopes are deferred.
- Organization settings define locale, timezone, currency, and run time. Defaults are `zh-CN`, `Asia/Shanghai`, and RMB; the effective settings are frozen in each snapshot.
- A scheduled run waits for governed data readiness until its configured deadline with bounded retry. It then records delayed or failed state and sends a separate run-status notification to the owner or authorized schedule managers; without a generated report it creates no `ReportDelivery`.
- First activation requires preview confirmation. Missed schedules automatically backfill only the latest missing period; older periods require manual action.
- Schedule edits create immutable revisions. Each revision pins an exact published template version; upgrades are explicit.
- In-app notification is the first delivery channel and contains name, period, `data_as_of`, status, material limitations, and a secure link. It never contains the full sensitive report.
- Generated, delivered, and opened are separate states. Read acknowledgement is not required.
- Recipient changes create immutable delivery revisions. Opening a report always re-authorizes the current actor.
- `report.template.manage` is restricted to administrators or explicitly authorized business owners. Published template versions are immutable.
- Organization retention is configurable. Archive and purge are audited.
- Rollout is default-off, starts with targeted users, and falls back to current V3/legacy compatibility behavior.
- Cutover requires contracts, five-layer end-to-end flow, real-data reconciliation, authorization and isolation, failures and rollback, and visual/export consistency to be green. Only the owner can approve the phase gate.
- Intermediate phases run only affected contract, module, evaluation, reconciliation, and visual checks. Run the full backend/frontend/build/lint suite once, after all approved implementation phases in this plan are complete and before final merge/cutover.
- Logistics initially ships as an independent daily/weekly/monthly family using approved delivery quantity and shipment count. Combined sales/logistics reports follow later.

## Existing work to preserve and reuse

- `docs/plans/2026-08-25-sales-monthly-v1-completion.md` documents the current fixed monthly path and V3 persistence.
- `docs/plans/2026-09-08-enterprise-report-cover-runtime.md` and `docs/decisions/2026-09-08-report-analysis-first-layout.md` govern the current visual template. This plan consumes their renderer output; it does not create a second template engine.
- `docs/plans/2026-09-08-governed-report-skill-demo.md` is a local demonstration recipe. Do not register it as a production runtime capability without a separate approved contract.
- `docs/decisions/2026-08-21-da7b-governed-logistics-five-layer-extension-proposed-v1.md` is input to Phase 3 and must be reconciled with the contracts created here before logistics is enabled.
- `ReportSnapshot`, `ReportSnapshotV2`, and `ReportSnapshotV3` remain readable. Existing export artifacts remain immutable.
- Reuse the existing `PlanExecutor`, governed sales tools, `CitationItem[]`, `VerifiedAnalysisSnapshot`, report access policy, renderer, and export artifact persistence. Do not add another query engine, citation mapper, memory store, or report-specific SQL path.

## Delivery sequence and branch strategy

Implement this as the short-lived branch `batch/governed-reporting-v1`. Keep each commit reviewable and normally within one module or contract boundary. Rebase on `main` if the branch lives longer than a few days. Do not advance a phase until its gate is green and the owner approves it.

---

## Phase 0 — Architecture and contract freeze

### Task 1: Write and approve the cross-layer reporting ADR

**Files:**
- Create: `docs/decisions/2026-09-08-unified-governed-reporting-v1.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/migration/v1_v2_capability_ledger.md`

**Steps:**

1. Document the confirmed decisions above and declare the extension point owned by each layer.
2. Draw the on-demand flow as `QueryEnvelope -> RoutePlan + bound ReportRequestPlanV1 sidecar + verified ScopeGrant -> ExecutionPlanV2 -> ToolResultEnvelope -> EvidenceBundle -> AnalysisOutputEnvelope with VerifiedAnalysisSnapshot/Citation closure -> DeliveryPlan/AnswerView -> ReportSnapshotV4 -> DeliveryView`.
3. Draw the scheduled flow as `ReportScheduleRevision -> deterministic scheduled invocation -> Query Routing validation -> same five-layer flow`.
4. State that the schedule worker owns timing, leases, data-readiness polling, and submission only. It may not execute SQL, analytics, Evidence, Analysis, rendering, or delivery composition.
5. Define fail-closed conditions, limited-report conditions, idempotency keys, version supersession, audit events, rollback boundaries, and legacy compatibility.
6. Record that ReportSnapshotV4 is additive because V3 fixes `period_type` to `month`; never loosen V3 validation in place.
7. Present the ADR for owner review. This is the mandatory cross-layer contract gate from `AGENTS.md`; implementation after Task 1 waits for approval.

**Validation:**

```powershell
rg -n "Query Routing|Execution|Evidence|Analysis|Delivery|回滚|幂等|ReportSnapshotV4" docs/decisions/2026-09-08-unified-governed-reporting-v1.md
git diff --check
```

Expected: all five layer assignments, failure semantics, rollback, and V4 rationale are explicit; no tool or provider is owned by Query Routing, Evidence, Analysis, or Delivery.

**Suggested commit:** `docs: define unified governed reporting architecture`

### Task 2: Define the typed request, authorized artifact, period, and snapshot contracts

**Files:**
- Create: `docs/api/report_request_plan_v1.md`
- Create: `docs/api/report_snapshot_v4.md`
- Create: `docs/api/query_envelope_v2.md`
- Create: `docs/api/route_plan_v2.md`
- Create: `docs/api/authorized_scope_grant_v2.md`
- Create: `apps/api/app/domain/reporting/request_plan_v1.py`
- Create: `apps/api/app/domain/reporting/snapshot_v4.py`
- Modify: `apps/api/app/domain/query_routing/query_envelope.py`
- Modify: `apps/api/app/domain/query_routing/route_plan.py`
- Modify: `apps/api/app/domain/query_routing/scope_grant.py`
- Modify: `apps/api/app/domain/reporting/__init__.py`
- Modify: `packages/shared-types/src/reporting.ts`
- Modify: `packages/shared-types/src/index.ts`
- Create: `apps/api/app/tests/test_report_request_plan_v1.py`
- Create: `apps/api/app/tests/test_report_snapshot_contract_v4.py`
- Modify: `apps/api/app/tests/test_query_envelope_contract.py`
- Create: `apps/api/app/tests/test_route_plan_v2.py`
- Create: `apps/api/app/tests/test_authorized_scope_grant_v2.py`

**Contract shape:**

```python
class ReportRequestPlanV1(ContractModel):
    schema_version: Literal["report-request-plan.v1"]
    request_id: str
    trace_id: str
    query_envelope_ref: ArtifactRef
    route_plan_ref: ArtifactRef
    report_goal_id: str
    request: StandardReportRequestV1 | AdHocReportRequestV1

class StandardReportRequestV1(ContractModel):
    kind: Literal["standard"]
    report_family_id: Literal["sales_standard_v1", "logistics_standard_v1"]
    main_period: ReportingPeriodRequestV1
    period_mode: Literal["completed", "current_to_date", "exact"]
    timezone: str
    locale: str
    report_profile_ref: ArtifactRef

class AdHocReportRequestV1(ContractModel):
    kind: Literal["ad_hoc"]
    authorized_analysis_output_ref: ArtifactRef
```

`ReportSnapshotV4` must preserve V3 provenance and add typed report family, definition revision, period granularity/mode, exact primary and comparison windows, effective locale/timezone/currency, quality status, supersession/version fields, source analysis refs, and a canonical content hash. Its public DTO must contain allowlisted presentation metadata only.

**Steps:**

1. Write failing tests for the sidecar's exact QueryEnvelope/RoutePlan/Goal binding and discriminated standard/ad-hoc union.
2. Prohibit disposition, Goal DAG, ScopeGrant copy, capability/tool, metrics, SQL, template, comparison DAG, and execution nodes in the sidecar.
3. Add the minimal additive QueryEnvelope/RoutePlan/ScopeGrant v2 path that authorizes an exact historical AnalysisOutput artifact ID/schema/hash. Keep V1 compatibility for ordinary text requests.
4. Reject an ad hoc request without exactly one ScopeGrant-authorized AnalysisOutput ref and its transitive Analysis/Citation/Directive/Request closure.
5. Reject a standard request without a non-null, hashed code-authoritative report profile ref.
6. Reject overlapping or unequal current-to-date windows and add client-safe V4 projection tests.
7. Implement matching TypeScript interfaces and keep all V1/V2/V3 report schemas unchanged.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_request_plan_v1.py apps/api/app/tests/test_report_snapshot_contract_v4.py apps/api/app/tests/test_query_envelope_contract.py apps/api/app/tests/test_route_plan_v2.py apps/api/app/tests/test_authorized_scope_grant_v2.py -q
npm --prefix apps/web test -- src/api/reportExport.test.ts
```

Expected: contract tests pass and legacy/V3 payloads still validate through their existing readers.

**Suggested commit:** `feat(reporting): add governed report v1 contracts`

### Task 3: Add report slots without broadening the query trust boundary

**Files:**
- Modify: `apps/api/app/domain/agent_run/understanding.py`
- Modify: `apps/api/app/domain/context/rewriter.py`
- Modify: `apps/api/app/schemas/chat.py`
- Modify: `apps/api/app/schemas/chat_ingress.py`
- Modify: `apps/api/app/application/legacy_chat_ingress_adapter.py`
- Modify: `apps/api/app/application/query_envelope_service.py`
- Modify: `apps/api/app/application/goal_routing_service.py`
- Modify: `apps/api/app/application/route_plan_service.py`
- Modify: `packages/shared-types/src/chat.ts`
- Modify: `apps/api/config/goal_registry.example.yaml`
- Create: `apps/api/app/tests/test_chat_report_ingress_contract.py`
- Modify: `apps/api/app/tests/test_legacy_chat_ingress_adapter.py`
- Modify: `apps/api/app/tests/test_query_envelope_service.py`
- Modify: `apps/api/app/tests/test_understanding_candidate_v1.py`
- Modify: `apps/api/app/tests/test_query_understanding_prompt_v1.py`
- Modify: `apps/api/app/tests/test_query_envelope_contract.py`
- Modify: `apps/api/app/tests/test_goal_routing_service.py`
- Modify: `apps/api/app/tests/test_route_clarification_resume.py`
- Modify: `tests/evaluation/query_understanding_cases_v1.jsonl`
- Modify: `tests/evaluation/test_query_understanding_v1.py`

**Steps:**

1. Add untrusted candidates for report kind, family, main period/mode, and analysis reference. Do not expose `report_template` to the model.
2. Make `report_scope` the only static blocker for `delivery.report_request`. A deterministic resolver emits one opaque structural slot after either the complete standard union or an existing resolved ad-hoc artifact ref is valid; authorization then places the exact artifact in ScopeGrant v2, and only then may the sidecar call it authorized. Authorization failure is reject, not clarification.
3. Deterministically reconcile client preference and verified report Goal so `delivery.report_request <=> delivery_intent.mode=report`; model output cannot switch it alone.
4. Add the minimal client field for selecting a server-listed historical AnalysisOutput artifact. PDF/XLSX/CSV/HTML remain post-snapshot report-center actions, not chat ingress formats.
5. Add frozen evaluation cases for explicit completed periods, current-to-date periods, exact dates, ambiguous “出个报告”, ad hoc “把当前分析做成报告”, and attempts to broaden scope through conversation text.
6. Update route and resume serialization together. Do not create a report-only conversation memory store.

**Validation:**

```powershell
pytest apps/api/app/tests/test_chat_report_ingress_contract.py apps/api/app/tests/test_legacy_chat_ingress_adapter.py apps/api/app/tests/test_query_envelope_service.py apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_query_envelope_contract.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_clarification_resume.py tests/evaluation/test_query_understanding_v1.py -q
```

Expected: complete requests route, ambiguous requests clarify without tool access, ad hoc requests bind one exact snapshot, and scope-escalation cases fail closed.

**Suggested commit:** `feat(query-routing): add governed report request slots`

### Task 4: Add synchronized feature flags and rollback boundaries

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Create: `apps/api/app/tests/test_governed_reporting_config.py`

**Flags:**

- `FF_V2_GOVERNED_STANDARD_REPORTS_V1`: Phase 1 daily/weekly/monthly and ad hoc V4 writes.

Add later phase flags only in the task that wires their real runtime boundary. Do not add dormant schedule, logistics, or external-delivery flags in Phase 1.

**Steps:**

1. Add typed default-`False` fields and dependency validation.
2. Put a Chinese purpose/dependency/data-boundary/rollback comment directly above each switch.
3. Set the Phase 1 switch to `true` in root `.env` only when local implementation verification begins. Keep every new switch `false` in `.env.example`; mirror local intent and safe defaults in both YAML files.
4. Wire the Phase 1 flag at the chat application boundary: off uses the current fixed monthly/V3 and legacy read path; on enables only eligible V4 requests.
5. Add synchronization, default-off, local-on, enabled, and disabled-rollback tests.

**Validation:**

```powershell
pytest apps/api/app/tests/test_governed_reporting_config.py apps/api/app/tests/test_query_envelope_config.py -q
```

Expected: all configuration surfaces contain the same flag set; invalid dependency combinations fail at startup; flag-off retains current behavior.

**Suggested commit:** `feat(config): gate governed reporting rollout`

---

## Phase 1 — On-demand sales daily, weekly, and monthly reports

### Task 5: Implement deterministic period semantics

**Files:**
- Create: `apps/api/app/domain/reporting/report_period_policy.py`
- Modify: `apps/api/app/domain/reporting/period_resolver.py`
- Create: `apps/api/app/tests/test_report_period_policy.py`
- Modify: `apps/api/app/tests/test_period_resolver.py`

**Steps:**

1. Write table-driven tests for previous completed day/week/month in `Asia/Shanghai`.
2. Define week boundaries explicitly and keep all stored instants timezone-aware.
3. Resolve current-to-date windows and equal-elapsed prior comparison windows without querying data.
4. Resolve explicit dates to exact day/week/month windows.
5. Preserve the six-period legacy resolver unchanged for compatibility callers; route new requests through the new policy object.
6. Cover month-end, year-end, leap day, daylight-saving zones, and an organization timezone different from the server timezone.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_period_policy.py apps/api/app/tests/test_period_resolver.py -q
```

Expected: deterministic inclusive/exclusive windows and equal elapsed comparisons for every supported period.

**Suggested commit:** `feat(reporting): define standard report period policy`

### Task 6: Resolve standard and ad hoc report requests in Query Routing

**Files:**
- Modify: `apps/api/app/domain/query_routing/lf_metric_intent.py`
- Modify: `apps/api/app/application/goal_routing_service.py`
- Modify: `apps/api/app/application/route_clarification_service.py`
- Create: `apps/api/app/application/report_request_resolver.py`
- Modify: `apps/api/app/tests/test_goal_routing_service.py`
- Modify: `apps/api/app/tests/test_minimal_clarification_v1.py`
- Modify: `apps/api/app/tests/test_route_clarification_resume.py`
- Modify: `apps/api/app/tests/test_governed_sales_primary_chat_gate.py`

**Steps:**

1. Replace the fixed “销售月报” selector branch with one deterministic report-request resolver under the Phase 1 flag.
2. Resolve the report family, main period granularity/mode/timezone, code-authoritative profile ref, and standard/ad hoc request kind. Do not compile comparison or trend windows in Query Routing.
3. Default omitted dates to the previous completed period.
4. Bind ad hoc requests to the authoritative current or explicitly selected historical `AnalysisOutputEnvelope` only after the versioned ScopeGrant authorizes its exact ID/schema/hash and transitive closure.
5. Clarify only truly unresolved slots. A clarification reply resumes the same request, trace, actor, and authorized scope.
6. Ensure logistics, cost, customer, product, region, quarter, half-year, and annual requests cannot silently enter the sales V1 compiler.

**Validation:**

```powershell
pytest apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_minimal_clarification_v1.py apps/api/app/tests/test_route_clarification_resume.py apps/api/app/tests/test_governed_sales_primary_chat_gate.py -q
```

Expected: explicit sales day/week/month requests proceed, ambiguous requests clarify, ad hoc conversions bind exact analysis, and unsupported families return typed unavailable/deferred outcomes.

**Suggested commit:** `feat(query-routing): resolve sales report requests`

### Task 7: Compile sales report profiles into the existing execution engine

**Files:**
- Create: `apps/api/app/application/standard_sales_report_plan_compiler.py`
- Modify: `apps/api/app/application/governed_analytics_execution_v2.py`
- Modify: `apps/api/app/application/governed_analytics_execution_input_v2.py`
- Modify: `apps/api/app/application/governed_analytics_tool_v2.py`
- Modify: `apps/api/app/application/governed_sales_execution_plan.py`
- Modify: `apps/api/app/domain/agent_run/governed_analytics_query_spec.py`
- Modify: `apps/api/app/domain/agent_run/governed_parameter_bindings.py`
- Modify: `apps/api/app/domain/agent_run/execution_result_v2.py`
- Modify: `apps/api/app/domain/agent_run/planning.py`
- Modify: `apps/api/app/domain/db/sql_builder.py`
- Modify: `apps/api/app/infrastructure/db/oracle_executor.py`
- Modify: `apps/api/app/tests/test_governed_analytics_execution_v2.py`
- Modify: `apps/api/app/tests/test_governed_analytics_query_spec_v2.py`
- Modify: `apps/api/app/tests/test_governed_parameter_bindings_v1.py`
- Modify: `apps/api/app/tests/test_lf_acceptance_query_catalog.py`
- Modify: `apps/api/app/tests/test_governed_sales_execution_plan.py`
- Modify: `apps/api/app/tests/test_plan_executor_v2.py`

**Steps:**

1. Add failing tests for the daily, weekly, and monthly DAGs using the three existing approved metric capabilities.
2. Add daily-granularity current/comparison/trend window roles as explicit registered data dependencies. Enable monthly year-over-year only when the source can supply a valid comparable window.
   Preserve legacy date bindings while adding exact timezone-aware datetime bindings for `current_to_date`; a connector without precise datetime support returns typed unavailable instead of widening to a calendar day.
3. Carry one request, trace, actor, scope grant, data profile, and release lineage across every node.
4. Do not compile ad hoc requests into an Execution node. After closure and read authorization validation, pass the existing AnalysisOutput directly to Delivery.
5. Reject missing, duplicate, reordered, unplanned, scope-mismatched, or period-mismatched node inputs.
6. Submit only standard-report data nodes to the existing `PlanExecutor`; do not execute the placeholder `report_generate` tool or add a report executor. `report_generation` remains the report-request authorization gate, while snapshot freezing belongs to Delivery.

**Validation:**

```powershell
pytest apps/api/app/tests/test_governed_analytics_execution_v2.py apps/api/app/tests/test_governed_sales_execution_plan.py apps/api/app/tests/test_plan_executor_v2.py -q
```

Expected: all three standard profiles produce bounded data DAGs; ad hoc conversion creates no Execution node; partial failures remain typed.

**Suggested commit:** `feat(execution): compile sales report profiles`

### Task 8: Generalize governed Evidence and Analysis for the three profiles

**Files:**
- Modify: `apps/api/app/application/governed_sales_evidence_pipeline.py`
- Modify: `apps/api/app/application/governed_sales_analysis.py`
- Modify: `apps/api/app/application/governed_sales_five_layer_nodes.py`
- Modify: `apps/api/app/tests/test_governed_sales_evidence_pipeline.py`
- Modify: `apps/api/app/tests/test_governed_sales_analysis.py`
- Modify: `apps/api/app/tests/test_governed_sales_five_layer_nodes.py`

**Steps:**

1. Require sales order count, sales amount total, and actual payable for every standard profile.
2. Normalize explicit current/comparison/trend window roles and day/week/month coverage with one citation identity path.
3. Compute only approved arithmetic from Evidence-owned values. Prevent trend series from entering the current-period sum. Label facts, calculations, inferences, suggestions, and limitations separately.
4. Emit a typed limited result for a missing optional trend or year-over-year section; surface the exact omitted section and reason.
5. Fail closed for missing core KPIs, incompatible source versions, conflicting core facts, authorization failure, missing provenance, or citation mismatch.
6. Verify that the analysis layer cannot query Oracle or instantiate an execution capability.

**Validation:**

```powershell
pytest apps/api/app/tests/test_governed_sales_evidence_pipeline.py apps/api/app/tests/test_governed_sales_analysis.py apps/api/app/tests/test_governed_sales_five_layer_nodes.py -q
```

Expected: complete and limited outcomes are deterministic; every material number/claim maps to evidence IDs; failure cases do not render a report.

**Suggested commit:** `feat(analysis): verify sales report profiles`

### Task 9: Freeze ReportSnapshotV4 and reuse the governed renderer

**Files:**
- Modify: `apps/api/app/domain/reporting/snapshot_v4.py`
- Create: `apps/api/app/application/report_snapshot_v4_projection.py`
- Create: `apps/api/app/application/report_snapshot_v4_export.py`
- Modify: `apps/api/app/application/report_render_model_builder.py`
- Modify: `apps/api/app/application/report_render_service.py`
- Modify: `apps/api/app/domain/reporting/template_registry.py`
- Modify: `apps/api/app/domain/reporting/template_models.py`
- Modify: `apps/api/app/infrastructure/reporting/html_renderer.py`
- Modify: `apps/api/app/infrastructure/reporting/xlsx_renderer.py`
- Modify: `apps/api/app/infrastructure/reporting/business_csv_renderer.py`
- Modify: `apps/api/app/infrastructure/reporting/pdf_renderer.py`
- Modify: `apps/api/app/tests/test_report_render_foundation.py`
- Modify: `apps/api/app/tests/test_report_html_preview.py`
- Modify: `apps/api/app/tests/test_report_pdf_renderer.py`
- Modify: `apps/api/app/tests/test_report_xlsx.py`
- Modify: `apps/api/app/tests/test_report_snapshot_contract_v4.py`
- Create: `apps/api/app/tests/test_report_snapshot_v4_projection.py`
- Modify: `docs/api/report_snapshot_v4.md`
- Modify: `packages/shared-types/src/reporting.ts`

**Steps:**

1. Project verified daily/weekly/monthly analysis into V4 without querying, recomputing business metrics, or remapping citations.
2. Reuse `sales_analysis_v1` and the approved analysis-first layout. Select sections from the profile and available verified blocks instead of fixing a page count.
3. Display all three KPIs in the chat and artifact presentation, plus period, comparison, `data_as_of`, and material limitations.
4. Produce one canonical HTML export artifact immediately after V4 using the same render model as PDF/XLSX/CSV. Preview and HTML download must serve that persisted artifact, not re-render another copy.
5. Reject Markdown at the V4 API boundary and remove it from any new client format selector.
6. Preserve template ID/version and snapshot/render hashes in every artifact.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_render_foundation.py apps/api/app/tests/test_report_html_preview.py apps/api/app/tests/test_report_pdf_renderer.py apps/api/app/tests/test_report_xlsx.py -q
```

Expected: HTML/PDF/XLSX/CSV agree on period, three KPIs, citations, limitations, and hashes; template code creates no new business values.

**Suggested commit:** `feat(delivery): render governed report v4`

### Task 10: Persist V4, idempotency, versions, supersession, and archive

Implementation note (2026-09-08): `alembic heads` returned the single head
`20260908_0037`; the V4 lifecycle migration therefore uses the next linear
revision `20260908_0038` and does not replace the untracked 0036/0037 work.

**Files:**
- Create: `apps/api/alembic/versions/20260908_0038_report_snapshot_v4_lifecycle.py`
- Modify: `apps/api/app/domain/reporting/snapshot_v4.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Modify: `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- Modify: `apps/api/app/application/report_service.py`
- Modify: `apps/api/app/application/report_snapshot_v4_projection.py`
- Create: `apps/api/app/application/report_version_service.py`
- Modify: `apps/api/app/tests/test_persistence_sqlite.py`
- Create: `apps/api/app/tests/test_report_snapshot_v4_migration.py`
- Create: `apps/api/app/tests/test_report_version_service.py`
- Modify: `apps/api/app/tests/test_report_integrity_isolation.py`
- Modify: `docs/api/report_snapshot_v4.md`
- Modify: `packages/shared-types/src/reporting.ts`

**Steps:**

1. Before implementation, run `alembic heads`; if another approved migration has taken `0038`, assign the next linear revision and update this plan in the same commit.
2. Add only the columns/indexes needed for grouping, version, supersession, archive, and idempotency. Store the complete canonical V4 payload and revalidate its hash on every read.
3. Define idempotency from report profile/definition revision or ad hoc AnalysisOutput, effective period, authorization revision/scope, source binding, data profile/release lineage, `data_as_of`, upstream hashes, and template/renderer version.
4. Reuse only an exact provenance match. Any authoritative provenance/as-of change creates an immutable new version even if displayed values match; point it to the predecessor with `supersedes_report_snapshot_id`.
5. Extend the store union, metadata projection, integrity validator, API response union, and render projection for V4 in the same slice.
6. Persist the canonical HTML artifact before marking the report generated. Keep legacy and V3 rows readable and immutable. Archive is reversible metadata outside the immutable payload; purge is deferred until Phase 2.
7. Add migration upgrade/downgrade tests and cross-tenant isolation tests.

**Validation:**

```powershell
pytest apps/api/app/tests/test_persistence_sqlite.py apps/api/app/tests/test_report_snapshot_v4_migration.py apps/api/app/tests/test_report_version_service.py apps/api/app/tests/test_report_integrity_isolation.py -q
```

Expected: exact retries reuse a snapshot, any authoritative provenance/content refresh creates one next version, runtime-only retry metadata does not, and every historical schema remains readable.

**Suggested commit:** `feat(reporting): persist report v4 lifecycle`

### Task 11: Connect the ordinary chat path and execution progress

**Files:**
- Modify: `apps/api/app/application/governed_analytics_chat_primary.py`
- Modify: `apps/api/app/application/container.py`
- Modify only if the existing event contract changes: `apps/api/app/schemas/events.py`
- Modify only if the existing event contract changes: `packages/shared-types/src/events.ts`
- Modify only if the existing event contract changes: `apps/web/src/types/events.ts`
- Modify only if the existing event contract changes: `apps/web/src/utils/sseParser.ts`
- Modify: `apps/web/src/stores/chat.ts`
- Modify: `apps/web/src/components/delivery/AnswerViewRenderer.vue`
- Modify: `apps/api/app/tests/test_governed_sales_primary_chat_gate.py`
- Modify: `apps/api/app/tests/test_chat_delivery_view_sse_v1.py`
- Modify: `apps/web/src/stores/chat.execution-progress.test.ts`
- Modify: `apps/web/src/components/delivery/AnswerViewRenderer.test.ts`

**Steps:**

1. Route eligible on-demand requests into one report-level coordinator under the Phase 1 flag and retire the new path's fixed-monthly manual three-pass coordination.
2. Execute one planned data DAG, then one Evidence/Analysis closure, then Delivery freezing; do not invoke `report_generate` as a tool.
3. Persist both V4 and its canonical HTML artifact before emitting ready state or a secure report link.
4. Reuse the existing `task_progress` event and current store handling if its schema is sufficient. If any field or event changes, update all five files required by iron law #10 in the same commit.
5. Show all three core KPIs and limitations in the inline answer view; do not show only the first metric.
6. Ensure refresh/reconnect can recover the final report link from server state rather than an in-memory event only.
7. Prove flag-off behavior still serves the current V3 monthly path.

**Validation:**

```powershell
pytest apps/api/app/tests/test_governed_sales_primary_chat_gate.py apps/api/app/tests/test_chat_delivery_view_sse_v1.py -q
npm --prefix apps/web test -- src/stores/chat.execution-progress.test.ts src/components/delivery/AnswerViewRenderer.test.ts
```

Expected: chat creates one durable report, progress is monotonic, reconnect recovers completion, all KPIs appear, and rollback is behaviorally compatible.

**Suggested commit:** `feat(chat): generate governed reports on demand`

### Task 12: Turn the exports page into the report center core

**Files:**
- Modify: `apps/api/app/api/reports.py`
- Create: `apps/api/app/schemas/reports.py`
- Modify: `apps/api/app/application/report_access_policy.py`
- Create: `apps/api/app/application/report_artifact_scope_authorizer.py`
- Modify: `apps/web/src/api/reportExport.ts`
- Modify: `apps/web/src/modules/console/pages/ExportsPage.vue`
- Modify: `apps/web/src/components/business/ReportPreviewDrawer.vue`
- Modify: `apps/api/app/tests/test_reports_api.py`
- Modify: `apps/api/app/tests/test_report_access_and_preview.py`
- Modify: `apps/api/app/domain/reporting/snapshot_v4.py`
- Modify: `apps/api/app/application/report_snapshot_v4_projection.py`
- Modify: `apps/api/app/tests/test_report_snapshot_contract_v4.py`
- Modify: `apps/api/app/tests/test_report_snapshot_v4_projection.py`
- Modify: `docs/api/report_snapshot_v4.md`
- Modify: `packages/shared-types/src/reporting.ts`
- Modify: `apps/web/src/api/reportExport.test.ts`
- Modify: `apps/web/src/modules/console/pages/ExportsPage.test.ts`
- Modify: `apps/web/src/components/business/ReportPreviewDrawer.test.ts`

**Steps:**

1. Add a paginated report-list DTO with filters for family, period granularity/mode, period range, status, owner, archive state, and free-text name. Sort newest period/version first.
2. Group latest report plus immutable version history by definition and exact period.
3. Add an authorized export-artifact list/status endpoint for persistent queued/running/ready/failed state so every export job recovers after page refresh or client polling timeout.
4. Add preview, HTML/PDF/XLSX/CSV actions, archive/unarchive, material-limitation badges, `data_as_of`, version history, and legacy-read-only markers. Use family/profile-derived titles instead of fixed monthly copy.
5. Keep on-demand creation in chat for Phase 1; link the report center to a prefilled chat request instead of calling the legacy `/generate` endpoint.
6. Add the V4 real-time actor/organization/source/entity scope revalidation port and apply it to every list, preview, export, download, and archive action. Keep legacy/V3 creator/admin compatibility explicit; never trust a report ID or recipient relation alone.
7. Freeze the verified Delivery presentation in V4 and validate it against the exact upstream closure on first projection. Recovery renders XLSX/CSV from that content-hashed presentation only; canonical HTML remains the durable preview/PDF source.

**Validation:**

```powershell
pytest apps/api/app/tests/test_reports_api.py apps/api/app/tests/test_report_access_and_preview.py -q
npm --prefix apps/web test -- src/api/reportExport.test.ts src/modules/console/pages/ExportsPage.test.ts src/components/business/ReportPreviewDrawer.test.ts
```

Expected: filters and groups are server-authoritative, export jobs survive refresh, unauthorized reports are absent, and legacy rows are read-only.

**Suggested commit:** `feat(report-center): add governed history and recovery`

### Task 13: Add real-data reconciliation and the Phase 1 focused gate

**Files:**
- Create: `scripts/reporting/verify_standard_sales_reports.py`
- Create: `tests/evaluation/standard_sales_report_cases_v1.jsonl`
- Create: `tests/evaluation/test_standard_sales_report_gate.py`
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/migration/v1_v2_capability_ledger.md`

**Steps:**

1. Add frozen synthetic cases for daily, weekly, monthly, current-to-date, ad hoc, limited, conflict, authorization failure, retry, and rollback.
2. Add a read-only reconciliation script that compares each core metric and comparison window against the approved source query output and records source/data-profile/release IDs. It must not write labels or production data.
3. Run visual checks on representative HTML and PDF output and verify XLSX/CSV values match the same V4 snapshot.
4. Run data isolation cases for organization, department, actor, source profile, report read, preview, export, and archive.
5. Run only the affected report/query-routing evaluation, real-data reconciliation, isolation, and representative visual/export checks. Do not run the repository-wide backend or frontend suites in this phase.
6. Update operating documentation with flags, prerequisites, restart, rollback, known limitations, and legacy compatibility.
7. Stop for owner approval. Do not enable targeted rollout until every focused gate is green.

**Validation:**

```powershell
pytest tests/evaluation/test_standard_sales_report_gate.py tests/evaluation/test_query_understanding_v1.py -q
git diff --check
```

With the approved local Oracle profile configured:

```powershell
python scripts/reporting/verify_standard_sales_reports.py --period day --period week --period month
```

Expected: contract, five-layer, reconciliation, isolation, failure/rollback, and presentation/export gates are green. The owner records the targeted-user cutover decision.

**Suggested commit:** `test(reporting): gate on-demand sales reports`

---

## Phase 2 — Recurring schedules and in-app delivery

### Task 14: Define scheduling, readiness, run, and delivery contracts

**Files:**
- Create: `docs/api/standard_report_definition_v1.md`
- Create: `docs/api/report_schedule_v1.md`
- Create: `docs/api/report_delivery_record_v1.md`
- Create: `apps/api/app/domain/reporting/definition_v1.py`
- Create: `apps/api/app/domain/reporting/schedule_v1.py`
- Create: `apps/api/app/domain/reporting/delivery_record_v1.py`
- Modify: `packages/shared-types/src/reporting.ts`
- Create: `apps/api/app/tests/test_report_definition_v1.py`
- Create: `apps/api/app/tests/test_report_schedule_contract_v1.py`
- Create: `apps/api/app/tests/test_report_delivery_record_v1.py`

**Steps:**

1. Model immutable draft/published/retired standard definitions with exact profile and template versions; only published definitions are schedulable.
2. Model an organization-owned schedule with accountable owner, pinned definition revision, timezone/local run time, readiness deadline, bounded retry policy, current immutable revision, status, and latest-only backfill policy.
3. Use schedule states `draft/active/paused/suspended/archived`; use run states `planned/waiting_for_data/running/generated/delayed/failed/cancelled` plus Snapshot quality `complete/limited`.
4. Model one delivery record per recipient/channel/revision with `queued/delivered/failed/skipped` and `opened_at`. Keep generated state on the run, not the delivery; `opened_at` is not a read acknowledgement.
5. Freeze locale/timezone/currency and the effective recipient revision in each run.
6. Require preview confirmation before initial activation and explicit confirmation for template-version upgrades.
7. Store recurrence as a validated domain schedule, not as raw UI cron text.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_definition_v1.py apps/api/app/tests/test_report_schedule_contract_v1.py apps/api/app/tests/test_report_delivery_record_v1.py -q
```

Expected: immutable revisioning, owner binding, readiness deadline, backfill policy, and separate generated/delivered/opened states are enforced by the contracts.

**Suggested commit:** `feat(reporting): add schedule and delivery contracts`

### Task 15: Add schedule/template capabilities and durable persistence

**Files:**
- Modify: `apps/api/app/domain/authorization/capabilities.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Modify: `packages/shared-types/src/authorization.ts`
- Modify: `apps/web/src/types/identity.ts`
- Create: `apps/api/alembic/versions/20260908_0039_report_schedule_control_plane.py`
- Modify: `apps/api/app/infrastructure/persistence/db.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Create: `apps/api/app/infrastructure/persistence/sqlite_report_schedule_store.py`
- Create: `apps/api/app/tests/test_report_schedule_migration.py`
- Create: `apps/api/app/tests/test_report_schedule_store.py`
- Modify: `apps/api/app/tests/test_capability_authorization_v1.py`
- Modify: `apps/api/app/tests/test_api_boundary_authorization_p0.py`

**Steps:**

1. Add and wire default-off `FF_V2_GOVERNED_REPORT_SCHEDULES_V1` at the real coordinator/API boundary, with all four configuration mirrors and dependency on the Phase 1 flag.
2. Add `report.schedule.manage` and `report.template.manage` to all authoritative capability catalogs in one change. Do not add either capability to an existing role implicitly without the owner-approved authorization mapping.
3. Before implementation, resolve the actual next Alembic revision and keep the history linear.
4. Add normalized tables for report definitions/revisions, schedules/revisions, runs, and delivery records. Use unique constraints for schedule revision + nominal period and run + recipient + delivery revision.
5. Encrypt or omit any sensitive channel binding. V1 in-app delivery needs only internal actor IDs.
6. Add compare-and-swap revision writes and worker lease columns to prevent concurrent duplicate runs.
7. Audit create, preview-confirm, activate, pause, edit, template-upgrade, recipient-change, archive, purge, and permission-loss suspension.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_schedule_migration.py apps/api/app/tests/test_report_schedule_store.py apps/api/app/tests/test_capability_authorization_v1.py apps/api/app/tests/test_api_boundary_authorization_p0.py -q
```

Expected: migrations round-trip, concurrent writers cannot overwrite revisions, duplicate nominal runs are impossible, and new capabilities are not accidentally granted.

**Suggested commit:** `feat(reporting): persist recurring report control plane`

### Task 16: Implement the schedule coordinator without a second report runtime

**Files:**
- Create: `apps/api/app/application/report_schedule_coordinator.py`
- Create: `apps/api/app/application/report_data_readiness.py`
- Modify: `apps/api/app/application/container.py`
- Create: `apps/api/app/tests/test_report_schedule_coordinator.py`
- Create: `apps/api/app/tests/test_report_data_readiness.py`

**Steps:**

1. Use an injectable clock and durable lease to claim due schedule revisions.
2. At every run, call the authorization service to re-resolve owner account status, `report.generate`, source grant, organization/department scope, template publication, data profile, and release binding. The coordinator must not construct actor or grant fields itself.
3. Suspend the schedule on lost owner access or invalid governed binding and emit an audited typed outcome.
4. Poll a registered data-readiness port with bounded attempts until the frozen deadline. Never probe raw business tables from the coordinator.
5. Submit one deterministic server-owned invocation through Query Routing structural/scope validation and then the existing five-layer application coordinator. Scheduled runs do not read conversation memory or invoke semantic understanding.
6. On restart, recover due/in-progress runs. Backfill only the latest missed nominal period automatically.
7. Prove cancellation, timeout, duplicate worker, partial failure, restart recovery, and flag-off rollback.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_schedule_coordinator.py apps/api/app/tests/test_report_data_readiness.py -q
```

Expected: one nominal run is generated at most once, permission loss suspends before data access, readiness timeout records delayed/failed state, and all analytics still pass through the existing five layers.

**Suggested commit:** `feat(reporting): coordinate recurring governed runs`

### Task 17: Implement in-app delivery, correction notices, and retention

**Files:**
- Create: `apps/api/app/application/report_in_app_delivery.py`
- Create: `apps/api/app/api/report_notifications.py`
- Create: `apps/api/app/schemas/report_notifications.py`
- Modify: `apps/api/app/application/report_version_service.py`
- Modify: `apps/api/app/infrastructure/persistence/sqlite_report_schedule_store.py`
- Reuse unchanged: `apps/api/app/application/report_access_policy.py`
- Reuse unchanged: `apps/api/app/application/report_artifact_scope_authorizer.py`
- Create: `apps/api/app/tests/test_report_in_app_delivery.py`
- Create: `apps/api/app/tests/test_report_notifications_api.py`
- Create: `apps/api/app/tests/test_report_retention_policy.py`

**Steps:**

1. Create one in-app delivery record for each recipient revision after a generated report and canonical HTML artifact are durable; carry Snapshot quality complete/limited separately.
2. Put only report name, period, `data_as_of`, status, material limitations, and an internal secure link in the notification.
3. Re-authorize recipient and report scope before delivery and again on open. Record `queued/delivered/failed/skipped` and `opened_at` separately; one denied recipient does not fail the Snapshot or other recipients.
4. Build notification text in a Delivery effect projector, not in the scheduler. On a superseding version, notify original recipients who remain authorized; preserve old delivery history and deduplicate by recipient + revision.
5. Implement organization-configurable archive/retention evaluation. Purge only through an audited explicit operation and never remove a rollback script or unrelated artifact.
6. Keep external email/Feishu adapters absent and the external-delivery flag off.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_in_app_delivery.py apps/api/app/tests/test_report_notifications_api.py apps/api/app/tests/test_report_retention_policy.py -q
```

Expected: notification content is minimal, unauthorized recipients receive nothing, open-time authorization is enforced, and version corrections preserve immutable delivery history.

**Suggested commit:** `feat(delivery): add governed in-app report delivery`

### Task 18: Add schedule and notification management to the report center

**Files:**
- Create: `apps/api/app/api/report_schedules.py`
- Create: `apps/api/app/schemas/report_schedules.py`
- Create: `apps/api/app/application/report_schedule_management.py`
- Modify: `apps/api/app/infrastructure/persistence/sqlite_report_schedule_store.py`
- Modify: `apps/api/app/api/report_notifications.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/main.py`
- Create: `apps/web/src/api/reportSchedules.ts`
- Create: `apps/web/src/api/reportNotifications.ts`
- Create: `apps/web/src/modules/console/pages/ReportSchedulesPage.vue`
- Create: `apps/web/src/modules/console/pages/ReportNotificationsPage.vue`
- Modify: `apps/web/src/modules/console/routes.ts`
- Modify: `apps/web/src/navigation/registry.ts`
- Modify: `apps/web/src/modules/console/layout/ConsoleSidebar.vue`
- Modify: `apps/web/src/components/AppShell.vue`
- Create: `apps/api/app/tests/test_report_schedules_api.py`
- Create: `apps/web/src/api/reportSchedules.test.ts`
- Create: `apps/web/src/modules/console/pages/ReportSchedulesPage.test.ts`
- Create: `apps/web/src/modules/console/pages/ReportNotificationsPage.test.ts`

**Steps:**

1. Add APIs for draft, preview, confirm activation, pause, resume, immutable edit, explicit template upgrade, recipient revision, run history, retry/latest-backfill, and archive.
2. Require preview confirmation before first activation and expose the exact pinned template version and authorized scope.
3. Show schedule, run, Snapshot quality, delivery, and export states from their server-owned DTOs with actionable reasons that do not leak policy internals. Do not make Frontend infer cross-object state mappings.
4. Add in-app notification list, unread count, secure open, and opened timestamp. No read acknowledgement workflow.
5. Recover pending export and run state after refresh.
6. Hide schedule controls without `report.schedule.manage`; the server remains authoritative.

**Validation:**

```powershell
pytest apps/api/app/tests/test_report_schedules_api.py apps/api/app/tests/test_report_notifications_api.py -q
npm --prefix apps/web test -- src/api/reportSchedules.test.ts src/modules/console/pages/ReportSchedulesPage.test.ts src/modules/console/pages/ReportNotificationsPage.test.ts src/modules/console/routes.test.ts
```

Expected: preview-confirm is mandatory, schedule edits create revisions, run history recovers after refresh, and UI capability hiding matches server denial.

**Suggested commit:** `feat(report-center): manage schedules and notifications`

### Task 19: Run the recurring-report gate

**Files:**
- Create: `tests/evaluation/test_recurring_report_gate.py`
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/migration/v1_v2_capability_ledger.md`

**Steps:**

1. Test scheduled completed day/week/month runs with an injectable clock.
2. Test data-not-ready then ready, deadline exceeded, process restart, duplicate workers, latest-only backfill, owner deactivation, grant narrowing, recipient removal, template retirement, and flag rollback.
3. Test a limited report auto-delivery and a core-evidence failure with no delivery.
4. Test correction version notifications and open-time authorization.
5. Run the recurring-report focused evaluation and a local long-running smoke cycle. Defer repository-wide suites to the final integration gate.
6. Stop for owner approval before broadening beyond targeted users.

**Validation:**

```powershell
pytest tests/evaluation/test_recurring_report_gate.py -q
git diff --check
```

Expected: scheduling remains a control-plane trigger into the same five-layer runtime; failures are durable and visible; no unauthorized delivery occurs.

#### Task 19 execution record — 2026-09-09

- `scripts/reporting/run_report_schedule_worker_smoke.py` ran the real
  `ReportScheduleWorker.run()` loop for `300.016` seconds against temporary
  SQLite databases migrated to the sole head `20260909_0042`; it did not touch
  `data/app.db`.
- Two worker instances split the run at a stop/restart boundary. The restarted
  coordinator reused the same persisted run ID: one run remained at
  `generated` revision `3`, and the report runtime fixture was invoked once.
- Separate worker-driven cases persisted `cancelled / SMOKE_CANCELLED` and
  `failed / CORE_EVIDENCE_MISSING`; both had zero delivery-port calls and no
  snapshot ref.
- This evidence covers the real worker, coordinator, SQLite store, and
  migration path. Authorization, routing, readiness, report runtime, delivery,
  and status notices are explicit test fixtures, so this is not a production
  end-to-end claim and grants no real account capability. Logistics was not
  enabled.
- Exact command, boundaries, results, and the machine-readable JSON record are
  in `docs/reports/2026-09-09-report-schedule-worker-smoke.md`; JSON SHA-256 is
  `bc91a7b47596729e0e8fbdb5c1a43f220495956d9d78905274702a224cc697a7`.

**Suggested commit:** `test(reporting): gate recurring report delivery`

---

## Phase 3 — Independent logistics daily, weekly, and monthly reports

### Task 20: Publish the logistics report family through the same contracts

**Files:**
- Update after reconciliation: `docs/decisions/2026-08-21-da7b-governed-logistics-five-layer-extension-proposed-v1.md`
- Create: `apps/api/app/application/standard_logistics_report_plan_compiler.py`
- Modify: `apps/api/app/application/oracle_logistics_profile_query.py`
- Create: `apps/api/app/application/governed_logistics_evidence_pipeline.py`
- Create: `apps/api/app/application/governed_logistics_analysis.py`
- Modify: `apps/api/app/domain/reporting/template_registry.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Modify: `apps/api/app/tests/test_governed_reporting_config.py`
- Create: `apps/api/app/tests/test_standard_logistics_report_plan_compiler.py`
- Create: `apps/api/app/tests/test_governed_logistics_evidence_pipeline.py`
- Create: `apps/api/app/tests/test_governed_logistics_analysis.py`
- Modify: `apps/api/app/tests/test_governed_logistics_analytics_catalog_da7a.py`

**Steps:**

1. Reconcile the proposed logistics ADR with `ReportRequestPlanV1`, `StandardReportDefinitionV1`, and ReportSnapshotV4; obtain owner approval for the exact source-field mappings.
2. Register the independent `logistics_standard_v1` family with approved delivery quantity and shipment count. Do not infer sales/logistics joins.
3. Reuse the same day/week/month period policy, schedule coordinator, Evidence sufficiency shape, V4 lifecycle, renderer, exports, and report-center APIs.
4. Add and wire default-off `FF_V2_GOVERNED_LOGISTICS_REPORTS_V1` only with this real logistics boundary and all configuration mirrors. Keep it off until source binding, read-only enforcement, metric reconciliation, and citation correspondence are green.
5. Add isolation, failure, limited-section, schedule, delivery, export, and rollback tests.

**Validation:**

```powershell
pytest apps/api/app/tests/test_standard_logistics_report_plan_compiler.py apps/api/app/tests/test_governed_logistics_evidence_pipeline.py apps/api/app/tests/test_governed_logistics_analysis.py apps/api/app/tests/test_governed_logistics_analytics_catalog_da7a.py apps/api/app/tests/test_oracle_logistics_profile_query.py -q
pytest tests/evaluation/test_recurring_report_gate.py -q
```

Then run the affected logistics suites and an owner-reviewed real-data reconciliation for all three periods. Defer repository-wide suites to the final integration gate.

Expected: logistics is a registered family behind the same extension points, with no duplicate orchestration or sales-specific assumptions leaking into shared contracts.

**Suggested commit:** `feat(reporting): add governed logistics reports`

### Task 21: Run the one final integration and cutover gate

Run this task only after Phases 1-3 and every owner-approved correction are complete. This is the single repository-wide test pass for this plan.

**Files:**
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/migration/v1_v2_capability_ledger.md`

**Steps:**

1. Run the complete backend suite once.
2. Run the complete frontend suite, production build, and lint once.
3. Run all report/query-understanding recurring and logistics evaluation gates together.
4. Run final sales and logistics real-data reconciliation plus representative HTML/PDF/XLSX/CSV visual/content comparison.
5. Record exact commands, counts, failures or skips, feature-flag values, migration head, restart requirement, and rollback method.
6. Stop for the Owner's final merge/cutover decision.

**Validation:**

```powershell
pytest
npm --prefix apps/web test
npm --prefix apps/web run build
npm --prefix apps/web run lint
pytest tests/evaluation/test_standard_sales_report_gate.py tests/evaluation/test_recurring_report_gate.py -q
git diff --check
```

Expected: the full repository, all affected evaluations, real-data reconciliation, and four-format consistency are green in one final evidence package.

#### Task 21 execution record — 2026-09-09

- Current status: `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`. The accepted implementation and all local technical verification are complete. Owner approval actions remain skipped as instructed; rollout/cutover is not implied.
- `GR-20260909-COMPOSITE-DEADLINE`: the shared compiler now composes `min(sum(source-plan budgets), 120_000ms)` with the existing control-plane cap. Each query remains limited to 15 seconds; the budget policy and actual values enter plan identity. Compiler/executor cancellation and compatibility checks passed.
- `GR-20260909-REPORT-PRESENTATION`: standard report prose selects frozen KPI facts, preserves original Narrative/Claim hashes, adds verified date ranges to tables, displays existing limitation messages in Chinese, and paginates all frozen tables. Renderer `report-renderer-2.4.1`, sales template `2.6.1`, logistics template `1.0.1`. Real artifact checks compare complete tables and physical PDF pages against the HTML page plan.
- Earlier backend baseline: `4342 passed / 8 skipped` in `3155.58s`, `apps/api/.pt-f2-0909.xml`. The first post-fix run was stopped at 47% after the final sales visual audit found an untranslated currency limitation. It did not generate JUnit and is not a final gate. Exact history is retained in `docs/reports/2026-09-09-governed-reporting-test-run.md`.
- Final backend rerun: `4369 collected / 4361 passed / 8 skipped / 0 failed/errors / 139 warnings in 1917.89s` (31:57), using `.pf4` and `.pt-f4-0909.xml`. Independent XML and 1104-file source-hash checks passed; the root environment stayed unchanged throughout the run.
- Frontend final full: `108 files / 551 tests passed`; production build passed; lint `0 errors / 9 warnings`. Frontend source was not changed by the later backend/Delivery corrections.
- Final evaluation: `145 passed / 31 skipped / 0 failed/errors in 89.70s`, `.pt-evaluation-final2fix-0909.xml`. Standard sales, recurring, Query Understanding and logistics gates have no deferred reporting cases.
- Real sales/logistics day/week/month read-only reconciliation all matched. Record hashes: sales `d5d2507e9af0c0aa91535d7a502089a3767051dc4e188b6475519f5dae49b0d0`; logistics `8112f6afd4cf2635647fe11c190bba9710ba08531214c28cd4a30c059cb564ea`. Final monthly HTML/PDF/XLSX/CSV, complete table closure, and all-page visual checks passed for both families; evidence is recorded in each family README under `docs/reports/governed-standard-*-real-2025-12-01/`.
- LF source authorization is already approved by `DA-LF-2024-2025-2026-08-24`; the older EP proposal does not block this isolated LF acceptance. Real account grants and production routing are not changed by the acceptance script.
- Default SQLite was backed up, rehearsed, and upgraded `0037 -> 0042`; 58 original tables retained equal counts/content hashes, 9 report tables were added, quick_check and schema guard passed. See `docs/reports/2026-09-09-governed-reporting-local-migration.md`.
- Local flags: standard reports `true`, schedules `true`, logistics `false`; examples default off. API/worker have not been restarted and real permissions have not changed. Standard-off restores V3 compatibility; schedules-off stops new scheduling; logistics-off rejects that family without affecting sales.
- Worker smoke: real worker/coordinator/store/migration ran for 300 seconds with explicit fixture ports for authorization/routing/runtime/delivery, proving lease/restart/cancellation behavior without claiming production end-to-end delivery.
- Remaining Owner gates: real-account role/capability mapping, target-user rollout, schedule broadening, formal logistics enablement, and final merge/cutover. Phase 4 combined reports/external channels remains a separate plan.

**Suggested commit:** `test(reporting): complete final governed reporting gate`

---

## Phase 4 — Combined reports and external channels

Phase 4 is a separate design and implementation plan. Start it only after Phase 3 is accepted. Its ADR must define approved sales/logistics join semantics, as-of alignment, conflict rules, combined evidence coverage, recipient policy, external-channel credential boundaries, delivery receipts, retries, redaction, and channel-specific audit. Do not add `FF_V2_GOVERNED_EXTERNAL_REPORT_DELIVERY_V1` until that plan wires a real runtime boundary; it must then default to `false` until security review is approved.

Do not reuse the in-app notification body as an external attachment, embed full sensitive report content in a message, or let an external transport adapter read analytics data. External adapters may consume only a finalized Delivery-owned artifact and a capability-scoped recipient envelope.

---

## Per-phase completion handoff

Every phase handoff must state:

- the exact feature flag and current root `.env` value;
- prerequisites and required restart;
- enabled behavior and disabled rollback behavior;
- schema and migration versions;
- capability and role/grant changes;
- focused checks run for the current phase, and—only in Task 21—the single full backend/frontend/build/lint result;
- known limitations and compatibility paths;
- evidence for the owner-controlled phase gate.

No phase is complete because code exists. It is complete only when its typed contracts, five-layer behavior, authorization/isolation, failure and rollback paths, persistence recovery, UI/export consistency, documentation, and owner gate are all satisfied.
