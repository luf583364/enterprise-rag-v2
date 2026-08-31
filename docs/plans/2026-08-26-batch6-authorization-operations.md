# Batch 6 Authorization Operations Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Provide read-only, administrator-only Effective Access Explain, Access Review, and Cutover Readiness views without changing authorization truth, real authorization data, or runtime mode.

**Architecture:** The new application services orchestrate existing Capability, membership, V1/V2 comparator, and availability services into versioned DTOs. A batch persistence snapshot supplies review facts without per-user database queries. The Vue console consumes only the new admin APIs and performs no authorization calculation.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy/SQLite, Vue 3, TypeScript, Vitest, pytest.

---

### Task 1: Freeze contracts and authorization guard

**Files:** Create `apps/api/app/domain/authorization/effective_access_explain.py`, `apps/api/app/schemas/effective_access_explain.py`, `docs/api/effective_access_explain_v1.md`; modify `apps/api/app/api/resource_authorization.py` and `apps/api/app/main.py`; test `apps/api/app/tests/test_effective_access_explain_api.py`.

1. Write API tests proving only `authorization.grant.read` can call a resource-specific Explain endpoint.
2. Define DTOs for account, functional capability, memberships, V1/V2, availability, reason codes, sources, and readiness. Limit input to `KNOWLEDGE_BASE` / `QUERY`.
3. Add the read-only admin endpoint; do not add a new capability, migration, or write route.
4. Verify API tests and existing resource-authorization API tests.

### Task 2: Implement Explain by composition

**Files:** Create `apps/api/app/application/effective_access_explain_service.py`; modify container wiring; test `test_effective_access_explain_service.py`.

1. Write fixtures covering functional deny, V1 Organization legacy-only, V2 Department/Direct Grant allow, disabled/expired membership, unavailable KB, and runtime mode selection.
2. Compose `EffectiveCapabilityService`, `DepartmentMembershipService`, `ResourceAuthorizationService.compare_for_user`, and existing availability facts; never re-implement role, membership, or grant predicates.
3. Project Organization differences to explain-only `LEGACY_ORGANIZATION_GRANT`, `ORGANIZATION_POLICY_UNRESOLVED`, and `REQUIRES_BUSINESS_DECISION` without changing the comparator.
4. Verify all modes are isolated and Explain never returns an executable ScopeGrant.

### Task 3: Implement batch read-only Access Review and readiness

**Files:** Create `apps/api/app/application/access_review_service.py`, `apps/api/app/application/authorization_cutover_readiness_service.py`, domain/schema DTOs and tests; extend only existing persistence stores with batch fact readers.

1. Write failing review tests for deterministic de-duplication/order and the mandated findings.
2. Add batch reads for users, roles, memberships, departments, grants, and KB availability; avoid per-user store queries.
3. Build review findings from formal facts and existing comparator output; keep archived historical relations informational when inactive.
4. Aggregate runtime mode, review blockers, comparator counts, and authorization revision into `NOT_READY` / `READY` without changing the mode.
5. Add filtered `GET /api/admin/authorization/reviews` and readiness endpoint guarded by `authorization.grant.read`.

### Task 4: Build the read-only operations UI

**Files:** Create `apps/web/src/modules/console/pages/AuthorizationOperationsPage.vue`, API/types/tests; modify console route/navigation files and tests.

1. Add API-client contract tests.
2. Add a guarded `/admin/authorization-operations` route.
3. Render Explain form/results, Review counters/filter/detail table, and server-provided readiness state. No write, switch, or browser-side decision computation.
4. Add responsive/accessibility states and run Vitest, type-check, build, lint.

### Task 5: Validate and document

**Files:** Update architecture/operating-guide docs and create runbook; tests across Explain, Review, readiness, resource auth, runtime mode, availability, API, and frontend.

1. Run targeted tests, then full backend and frontend gates.
2. Re-run the real database read-only review and four-user Explain safety summary.
3. Record current `shadow`, `ORGANIZATION: UNRESOLVED`, and `NOT_READY_FOR_ENFORCE` without a data mutation or commit.
