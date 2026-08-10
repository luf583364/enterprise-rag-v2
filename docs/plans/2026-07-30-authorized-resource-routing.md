# Authorized Resource Routing Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace mandatory per-request knowledge-base selection with a governed Execution-layer plan that selects a bounded subset from the request's already-authorized resources.

**Architecture:** Query Routing and the control plane remain authoritative for semantics and authorization. A pure Execution-domain selector consumes safe routing signals, `ResourceDescriptor` values, and an `AuthorizedScopeGrant` reference, then emits an immutable `ResourceSelectionPlan` that can only narrow the grant. Runtime wiring stays behind a new default-off feature flag. Per the owner's 2026-07-30 decision, the local environment enters Primary directly instead of running Shadow; flag-off remains the rollback path.

**Implementation status (2026-07-30):** Tasks 1–8 are implemented on the main
worktree. Task 9 uses direct-Primary verification and rollback gates rather than
Shadow comparison. A future one-round Evidence delta expansion remains out of
scope; current multi-resource Evidence merge is bounded, deduplicated and
lineage preserving.

**Tech Stack:** Python 3.11, Pydantic v2, FastAPI application services, pytest, Vue 3, TypeScript, Vitest.

---

### Task 1: Freeze the resource-selection contracts

**Files:**
- Create: `docs/api/resource_selection_plan_v1.md`
- Create: `apps/api/app/domain/agent_run/resource_selection.py`
- Test: `apps/api/app/tests/test_authorized_resource_selector_v1.py`

**Steps:**
1. Write contract tests for immutable DTOs, sorted unique scope fields and unknown-field rejection.
2. Run `pytest app/tests/test_authorized_resource_selector_v1.py -q` from `apps/api` and confirm the tests fail because the contract is absent.
3. Implement `ResourceDescriptor`, `ResourceSelectionCandidate`, `ResourceSelectionPlan` and safe error codes.
4. Run the focused test and confirm it passes.

### Task 2: Implement the deterministic bounded selector

**Files:**
- Modify: `apps/api/app/domain/agent_run/resource_selection.py`
- Test: `apps/api/app/tests/test_authorized_resource_selector_v1.py`

**Steps:**
1. Add failing tests proving unauthorized descriptors are rejected before selection.
2. Add failing tests for explicit hard scope, stable scoring, Top M and zero-signal bounded fan-out.
3. Implement the minimal pure selector without model, database or retrieval dependencies.
4. Verify deterministic plan hashes and identical outputs for reordered input.
5. Run the focused pytest module.

### Task 3: Build request-scoped descriptors from the authorized catalog

**Files:**
- Create: `apps/api/app/application/authorized_resource_catalog.py`
- Modify: `apps/api/app/domain/knowledge_base/registry.py`
- Test: `apps/api/app/tests/test_authorized_resource_catalog.py`

**Steps:**
1. Add failing tests that only ScopeGrant KB IDs can enter the descriptor snapshot.
2. Add safe optional descriptor metadata to the logical KB registry without storing document content or credentials.
3. Implement the catalog adapter as an Execution dependency.
4. Test empty, stale, deleted and partially authorized catalogs.

### Task 4: Add a real default-off rollout boundary

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Test: `apps/api/app/tests/test_authorized_resource_routing_config.py`

**Steps:**
1. Add tests for default-off, local-on intent and synchronized mirrors.
2. Add `FF_V2_AUTHORIZED_RESOURCE_ROUTING=false` to typed/default/example configuration.
3. Set the owner's local `.env` value only when Shadow wiring is ready.
4. Confirm that changing YAML alone cannot enable runtime behavior.

### Task 5: Wire Primary selection at the Execution boundary

**Files:**
- Modify: `apps/api/app/application/container.py`
- Create: `apps/api/app/application/authorized_resource_routing_service.py`
- Modify: the existing RoutePlan-to-Execution application seam selected during implementation audit
- Test: `apps/api/app/tests/test_authorized_resource_routing_service.py`

**Steps:**
1. Add failing tests that disabled mode preserves the current Legacy execution intent byte-for-byte.
2. Add failing tests that enabled Primary consumes the same frozen ScopeGrant before retrieval.
3. Persist or trace only safe plan projections and hashes.
4. Verify timeout, empty catalog, invalid grant and rollback behavior.

### Task 6: Execute selected resources without duplicating the orchestration chain

**Files:**
- Modify: `apps/api/app/domain/agent_run/execution_plan.py`
- Modify: `apps/api/app/application/execution_control_context.py`
- Modify: `apps/api/app/application/agent_tools.py`
- Modify: `apps/api/app/application/plan_executor.py`
- Test: `apps/api/app/tests/test_multi_kb_execution_scope_v1.py`

**Steps:**
1. Add tests that each knowledge-search node is narrowed to one selected KB.
2. Add tests that all nodes remain subsets of the same ScopeGrant and explicit hard scope.
3. Fan out through the existing scheduler, not a second orchestration loop.
4. Preserve one `ToolResultEnvelope` per invocation and existing provenance.
5. Test partial failures, cancellation, budget exhaustion and stable ordering.

### Task 7: Merge results through Evidence and allow one bounded expansion

**Files:**
- Modify only the approved Evidence sufficiency and delta-replan seams identified during implementation
- Test: `apps/api/app/tests/test_resource_selection_delta_replan_v1.py`

**Steps:**
1. Add tests that Evidence merges and deduplicates multi-KB results without losing KB/index lineage.
2. Add tests that sufficient Evidence stops expansion.
3. Add tests that insufficient Evidence may select from the remaining authorized hard-scope candidates once.
4. Reject a second expansion or any ScopeGrant broadening.

### Task 8: Replace mandatory UI selection with Auto plus advanced hard scope

**Files:**
- Modify: `apps/web/src/views/DialogueView.vue`
- Modify: the existing typed chat request client and tests discovered during implementation
- Test: focused Vitest modules for dialogue resource scope

**Steps:**
1. Add failing tests for default Auto mode.
2. Remove the current “first KB” implicit default from the request builder.
3. Add an advanced “限定资源范围” multi-select.
4. Show selected/searched/hit resources from governed response metadata.
5. Verify no full-page refresh and no client-side authorization inference.

### Task 9: Validate Primary, rollout and rollback

**Files:**
- Update: `docs/architecture/system_operating_guide.md`
- Create: rollout review under `docs/migration/`
- Test: affected backend, frontend and evaluation suites

**Steps:**
1. Exercise Auto, Scoped and All-authorized requests against the local Primary path.
2. Gate on authorization leakage = 0 and hard-scope broadening = 0.
3. Measure top-1/top-3 selection recall, no-evidence rate, p95 latency and fan-out.
4. Run focused pytest, focused Vitest and affected evaluation regression.
5. Owner gate is recorded as approved for the local Primary environment; production cutover still requires the normal human regression gate.
