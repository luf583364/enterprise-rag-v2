# Retire shadow and evaluation capabilities Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Remove owner-retired model/retrieval evaluation, comparison/shadow review, RoutePlan shadow, and context-budget shadow/canary capabilities while preserving the enabled Document RAG Primary and five-layer contracts.

**Architecture:** First sever feature-flag wiring, API/UI access, persistence, and tests for retired observation capabilities. Retain the pure Execution/Evidence, Analysis, and Delivery transformations currently required by Document RAG Primary, but rename or extract them behind neutral primary ports before deleting any observer-specific behavior. Preserve the QueryEnvelope → RoutePlan main path, scope controls, and Document RAG Primary.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, Vue 3, TypeScript, Pinia, pytest, Vitest.

---

### Task 1: Establish retirement contract tests

**Files:**
- Modify: `apps/api/app/tests/test_*config*.py`
- Modify: `apps/web/src/modules/console/routes.test.ts` or nearest route tests

1. Write tests that assert retired flags, endpoints, and UI tabs no longer exist.
2. Run the focused tests and confirm they fail against the current implementation.
3. Remove the retired declarations and UI/API registrations.
4. Run focused tests and confirm the primary route and remaining console pages still pass.

### Task 2: Remove model and retrieval evaluation capability

**Files:**
- Delete the model experiment and retrieval analysis console APIs, services, schemas/types, pages, mock fixtures, tests, and dedicated documents.
- Modify: `apps/api/app/api/console.py`, `apps/web/src/modules/console/pages/EvaluationCenterPage.vue`, related console API/type exports, navigation/docs.

1. Prove no remaining mounted page consumes the retiree APIs.
2. Delete the dedicated family and its contract tests.
3. Preserve Bad Case management and frozen evaluation data if they remain part of the operating flywheel.

### Task 3: Remove comparison/shadow observation and review capability

**Files:**
- Delete the comparison and review APIs, stores, observer UI, DTOs, tests, and dedicated documents.
- Modify: `apps/api/app/main.py`, `apps/api/app/application/container.py`, `apps/api/app/application/chat_service.py`, `apps/web/src/modules/console/pages/TracesPage.vue`.

1. Replace any Primary-required shadow-named transformation with a neutral primary adapter first.
2. Verify the Document RAG Primary does not invoke comparison persistence, review APIs, or observer emission.
3. Delete only code with no Primary/control-plane consumer.

### Task 4: Remove RoutePlan Shadow and Context Budget shadow/canary capabilities

**Files:**
- Delete shadow comparators, context-budget compiler/cutover code, flags, tests, docs, and trace projections.
- Modify: routing/container/chat wiring and flag-mirror configuration.

1. Preserve RoutePlan v1, PendingRouteState, QueryEnvelope, ScopeGrant, and authorized resource routing.
2. Preserve the active standard context path while removing only budget shadow/canary selection and telemetry.

### Task 5: Configuration, documentation, and regression gates

**Files:**
- Modify: `apps/api/app/core/config.py`, `.env`, `.env.example`, `apps/api/config/application.local.yaml`, `apps/api/config/application.example.yaml`, `docs/architecture/system_operating_guide.md`.
- Delete retired ADRs/plans/handoffs that describe only retired capabilities; update all cross-references.

1. Ensure the FeatureFlags class and all configuration mirrors have the same surviving field set.
2. Run backend tests, frontend tests, affected evaluation tests, and `git diff --check`.
3. Do not stage unrelated existing worktree changes.
