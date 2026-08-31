# Sales Monthly V1 Completion Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use the repository Code workflow to implement this plan task-by-task.

**Goal:** Deliver the fixed June 2025 sales monthly report through ordinary Chat, immutable ReportSnapshotV3 persistence, and existing HTML/PDF/XLSX/CSV downloads without introducing a new runtime or contract version.

**Architecture:** Reuse the current RoutePlan, composite ExecutionPlan, PlanExecutor V2 scheduler, five-layer runtime, and ReportSnapshotV3 renderer. The request compiles three existing single-metric ExecutionInputV2 artifacts for the same sales closure; application coordinators verify their exact common provenance and freeze one approved sales report. Existing report persistence becomes schema-dispatched through two additive nullable columns.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy/Alembic, SQLite report store, Oracle read-only analytics, Vue 3/TypeScript, pytest, Vitest.

---

### Task 1: Freeze the exact sales report graph in tests

**Files:**
- Modify: `apps/api/app/tests/test_goal_routing_service.py`
- Modify: `apps/api/app/tests/test_governed_analytics_execution_v2.py`
- Modify: `apps/api/app/tests/test_plan_executor_v2.py`

1. Add a failing routing test for three descriptive goals and one dependent `delivery.report_request` goal.
2. Add a failing compiler test proving three nodes use three distinct existing ExecutionInputV2 values.
3. Assert one request, one grant, one runtime lineage, one sales source, one period, and no plan-external node.
4. Run the focused tests and confirm they fail for the intended missing behavior.

### Task 2: Implement the fixed three-node execution composition

**Files:**
- Modify: `apps/api/app/application/lf_analytics_request.py`
- Modify: `apps/api/app/application/analysis_directive_service.py`
- Modify: `apps/api/app/application/governed_analytics_execution_v2.py`
- Modify: `apps/api/app/application/governed_analytics_chat_primary.py`
- Modify: `apps/api/app/application/governed_analytics_five_layer_nodes_v4.py`

1. Recognize only the fixed `sales_monthly_v1` request shape.
2. Build three existing single-metric directives and inputs without changing their schemas.
3. Bind their immutable refs into one composite plan and pass the exact node input map to PlanExecutor.
4. Fail closed on missing, duplicate, reordered, unplanned, or non-sales inputs.
5. Run focused execution and state tests.

### Task 3: Generalize the application Evidence/Analysis path only for the exact sales profile

**Files:**
- Modify: `apps/api/app/application/governed_sales_evidence_pipeline.py`
- Modify: `apps/api/app/application/governed_sales_analysis.py`
- Modify: `apps/api/app/application/governed_analytics_five_layer_nodes_v4.py`
- Test: `apps/api/app/tests/test_governed_sales_evidence_pipeline.py`
- Test: `apps/api/app/tests/test_governed_sales_analysis.py`

1. Add failing tests for exactly three successful planned sales envelopes.
2. Reject different request, grant, runtime, source, period, QuerySpec lineage, extra node, or missing metric.
3. Normalize existing observations without Oracle re-query or raw-data recomputation.
4. Produce one VerifiedAnalysisSnapshotV3 containing the three approved metrics, trend, existing comparison, and currency limitation.
5. Run focused Evidence/Analysis/Delivery tests.

### Task 4: Add minimal ReportSnapshotV3 persistence

**Files:**
- Create: `apps/api/alembic/versions/<next_revision>_report_snapshot_v3_payload.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Modify: `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- Modify: `apps/api/app/application/report_service.py`
- Test: `apps/api/app/tests/test_persistence_sqlite.py`
- Test: `apps/api/app/tests/test_report_snapshot_contract_v3.py`

1. Add a migration test for the two nullable columns and backward compatibility.
2. Add schema-dispatched save/get behavior.
3. Store the complete canonical V3 payload and revalidate its content hash on every read.
4. Keep legacy rows unchanged and readable.
5. Run migration and store tests.

### Task 5: Reuse report access and download APIs for V3

**Files:**
- Modify: `apps/api/app/application/report_access_policy.py`
- Modify: `apps/api/app/application/report_render_service.py`
- Modify: `apps/api/app/api/reports.py`
- Test: `apps/api/app/tests/test_reports_api.py`
- Test: `apps/api/app/tests/test_report_access_and_preview.py`
- Test: `apps/api/app/tests/test_report_snapshot_contract_v3.py`

1. Dispatch access metadata and rendering by snapshot schema.
2. Reuse existing export artifact persistence and download audit.
3. Ensure HTML/PDF/XLSX/CSV consume one V3 projection and preserve snapshot/render hashes.
4. Verify ordinary responses omit technical lineage and unapproved currency labels.
5. Run focused API/export tests.

### Task 6: Connect the ordinary-user page and verify the real flow

**Files:**
- Modify only existing web files if the current report actions cannot consume the reused API.
- Test existing dialogue/report page suites.

1. Trigger `生成2025年6月销售月报` through ordinary Chat.
2. Verify snapshot creation, preview, and four download actions.
3. Verify 2107, 1133068677.50, 1133068677.50, May-to-June comparison, trend, period, data_as_of, and limitations.
4. Confirm user-visible output contains no technical identifiers or currency assertion.

### Task 7: Full quality gates and handoff

**Files:**
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/analytics/sales_logistics_da_execution_status.md`

1. Run backend full pytest.
2. Run frontend full tests, production build, and ESLint.
3. Run Ruff check, Ruff format check, frontend formatting check, and `git diff --check`.
4. Mark `Sales & Logistics Analytics V1 = COMPLETED` only after real acceptance is green.
5. Record deferred/disabled statuses exactly as approved and stop.

