# Formal RBAC Batch 2 Implementation Plan

> **Execution note:** implement only Batch 2, preserve all existing dirty work, and do not commit.

**Goal:** Replace the Batch 1 single-role compatibility mapping with persisted roles, explicit role-capability bindings, multi-role assignments, an independent authorization revision, and a minimal operational control plane without changing resource authorization semantics.

**Architecture:** Capability definitions remain a code-only catalog. SQL persists `Role`, `RoleCapability`, `UserRoleAssignment`, and a singleton authorization revision. A single `RoleManagementService` owns every role/assignment mutation; a persistence store supplies transaction-scoped reads and writes. Effective capabilities are the registered-capability union across valid assignments for an ACTIVE user and ACTIVE roles. Account lifecycle methods reuse the same transaction-scoped authorization helpers so last-platform-manager protection, mutation, revision increment, and audit are atomic.

**Technology:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, SQLite `BEGIN IMMEDIATE`, Vue 3, TypeScript, Pinia, Vitest.

## Frozen decisions

- The current catalog contains 35 registered keys. The work-order count of 32 is stale; code remains authoritative.
- Built-in keys remain exactly `admin`, `analyst`, and `viewer`.
- Built-in capability sets are immutable, explicit Batch 1 snapshots. `admin` is no longer computed as “all current catalog keys”.
- Built-in capabilities are read-only in Batch 2. Custom role capabilities are editable.
- Role key is immutable after creation. Role deletion is not implemented; disabling is the safe lifecycle.
- Role creation, name edits, and description edits do not increment authorization revision. Capability changes, role status changes, assignments, assignment validity changes, and user lifecycle changes do.
- `users.role` is a compatibility projection only. Projection priority is `admin`, then `analyst`, then `viewer`; custom roles never overwrite it.
- The legacy user-edit `role` field means “replace the user’s built-in assignment with this built-in role while preserving all custom assignments”. It is deprecated for new frontend writes.
- Role/Catalog administration and previews require existing `system.platform.manage`. Assignment/revoke requires existing `identity.role.assign`. No duplicate capability keys are introduced.
- Formal RBAC is a mandatory authorization control-plane truth, not a feature-flagged optional capability. No feature flag may bypass it.
- Role controls only functional capability. Grant, ScopeGrant, owner/shared, KB/source/entity/row/field authorization are unchanged.

## Task 1: Freeze explicit built-in capability snapshots

**Files:**
- Modify: `apps/api/app/domain/authorization/capabilities.py`
- Test: `apps/api/tests/unit/test_capability_catalog.py`

1. Replace the dynamic admin-to-entire-catalog expression with an explicit immutable key snapshot.
2. Keep analyst/viewer semantics byte-for-byte equivalent to Batch 1.
3. Add a test-only catalog key and prove it is not granted to admin unless explicitly bound.

## Task 2: Add the linear RBAC migration and ORM rows

**Files:**
- Create: `apps/api/alembic/versions/20260825_0031_formal_rbac_v1.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Test: `apps/api/tests/integration/test_formal_rbac_migration.py`

1. Reconfirm one Alembic head at `20260825_0030` immediately before creation.
2. Preflight all legacy `users.role` values before SQLite DDL; unknown/blank/non-normalized roles abort fail-closed.
3. Create `roles`, `role_capabilities`, `user_role_assignments`, and singleton `authorization_state`.
4. Seed deterministic built-in roles and explicit capability bindings; backfill every user assignment, including disabled/archived users.
5. Use restrictive user/role FKs and a unique `(user_id, role_id)` assignment constraint; do not cascade user assignments.
6. Downgrade only when every user can be losslessly represented by exactly one matching built-in assignment; otherwise abort.
7. Cover upgrade, downgrade, re-upgrade, unknown role failure without partial schema, seeds, constraints, and schema parity.

## Task 3: Implement domain contracts and the RBAC persistence store

**Files:**
- Create: `apps/api/app/domain/authorization/roles.py`
- Create: `apps/api/app/infrastructure/persistence/role_store.py`
- Modify: `apps/api/app/infrastructure/persistence/identity_store.py`
- Test: `apps/api/tests/unit/test_role_store.py`

1. Define role/assignment/effective-role/preview contracts and stable conflict codes.
2. Resolve effective roles and capability union using user status, role status, validity bounds, and registered catalog membership.
3. Add transaction-scoped helpers for active platform-manager calculation, compatibility projection, revision increment, and audit.
4. Rewire identity lifecycle and purge protection to final `system.platform.manage`, not `users.role`.
5. Add `HAS_ROLE_ASSIGNMENTS` purge blocking.

## Task 4: Implement the single role-management application service

**Files:**
- Create: `apps/api/app/application/role_management_service.py`
- Modify: `apps/api/app/application/identity_service.py`
- Test: `apps/api/tests/unit/test_role_management_service.py`

1. Implement role list/detail/create/update/activate/deactivate.
2. Implement custom capability replacement with catalog validation and optimistic `expected_version`.
3. Implement assign/revoke/update validity and legacy built-in replacement.
4. Implement read-only impact previews for capability replacement, role deactivation, and assignment revoke.
5. Recheck last-platform-manager protection during apply under a serialized transaction.
6. Ensure mutation + audit + revision increment commit or roll back together.
7. Make user creation establish its built-in assignment atomically.

## Task 5: Switch effective authorization and Access Context

**Files:**
- Modify: `apps/api/app/application/effective_capability_service.py`
- Modify: `apps/api/app/api/auth.py`
- Modify: `apps/api/app/schemas/identity.py`
- Modify: `apps/api/app/api/identity.py`
- Test: `apps/api/tests/unit/test_effective_capability_service.py`
- Test: `apps/api/tests/integration/test_identity_api.py`

1. Resolve real users from formal assignments and the independent singleton revision.
2. Resolve the legacy deployment API key from the explicit persisted `admin` bindings.
3. Keep one request-scoped authorization-context read.
4. Return role objects `{key,name,type}` and capability union in Access Context.
5. Add formal roles to user-directory output and calculate lifecycle availability from effective platform-manager state.
6. Keep the old single role field only as a documented compatibility projection.

## Task 6: Add guarded Role and Catalog APIs

**Files:**
- Create: `apps/api/app/schemas/authorization.py`
- Create: `apps/api/app/api/roles.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/tests/integration/test_role_management_api.py`

1. Add list/detail/create/update/status/capability/member endpoints.
2. Add assignment/revoke/effective-user-role endpoints.
3. Add catalog read and change-preview endpoints.
4. Use `system.platform.manage` for role/catalog management and preview; use `identity.role.assign` for user assignment writes.
5. Return stable 404/409/403 contracts, including `ROLE_VERSION_CONFLICT` and `LAST_PLATFORM_MANAGER`.

## Task 7: Add the minimal operational frontend

**Files:**
- Create/modify within `apps/web/src/modules/console/` for role API/types/page/tests
- Modify: `apps/web/src/modules/console/pages/UserManagementPage.vue`
- Modify: `apps/web/src/types/identity.ts`
- Modify: `apps/web/src/stores/auth.ts`
- Modify only the existing route/navigation registries needed for one role-management entry

1. Add role list/detail, built-in/custom badges, catalog-grouped capabilities, custom role editing, status actions, members, assignments, and preview.
2. Render multiple roles on people rows and migrate role edits to assignment endpoints.
3. Disable built-in capability edits and unknown capability submission.
4. Gate the navigation entry and controls by capability keys, never role names.
5. Refresh Access Context after assignment/revoke so UI capabilities update immediately.

## Task 8: Documentation and verification

**Files:**
- Modify: `docs/architecture/authorization_model_v1.md`
- Modify: `docs/api/authorization_api_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/architecture/rbac_role_model_v1.md`

1. Mark CURRENT/COMPATIBILITY/PLANNED truth and explicitly preserve the resource boundary.
2. Run focused backend migration/domain/service/API/concurrency tests.
3. Run focused frontend tests and typecheck/build.
4. Run full backend pytest, full frontend Vitest, and affected evaluation suites.
5. Report pre-existing or parallel failures separately with evidence; do not fix unrelated work.
6. Stop after the Batch 2 A–M report. Do not commit and do not start Batch 3.
