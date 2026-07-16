# Account Password Authentication and User Management Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace browser API-key login with database-backed username/password sessions and add administrator user CRUD without binding the implementation to SQLite.

**Architecture:** SQLAlchemy rows and an identity repository persist users and hashed server sessions. A service owns password verification, lockout, session revocation and last-admin invariants. FastAPI sets an HttpOnly cookie; Vue restores the current user through `/api/auth/me` and exposes a real `/admin/users` page.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, stdlib scrypt, Vue 3, Pinia, TypeScript, Vitest.

---

### Task 1: Password and identity domain primitives

**Files:**
- Create: `apps/api/app/domain/identity/passwords.py`
- Create: `apps/api/app/domain/identity/models.py`
- Test: `apps/api/app/tests/test_identity_passwords.py`

1. Write failing tests for scrypt round-trip, wrong password, malformed hash and password policy.
2. Run `apps/api/.venv/Scripts/python.exe -m pytest app/tests/test_identity_passwords.py` from `apps/api`; expect failure.
3. Implement versioned scrypt hashes with constant-time comparison and Pydantic-safe identity models.
4. Run the focused test; expect pass.

### Task 2: Portable ORM tables, repository and migration

**Files:**
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Create: `apps/api/app/infrastructure/persistence/identity_store.py`
- Create: `apps/api/alembic/versions/20260715_0007_user_identity.py`
- Test: `apps/api/app/tests/test_identity_store.py`

1. Write repository tests using a temporary SQLite database.
2. Add `UserRow` and `AuthSessionRow` using portable SQLAlchemy types and named indexes.
3. Implement parameterized ORM CRUD, token-hash lookup, revocation and active-admin count.
4. Add an Alembic revision based on `20260715_0006`.
5. Run focused repository and migration tests.

### Task 3: Identity service and API

**Files:**
- Create: `apps/api/app/application/identity_service.py`
- Create: `apps/api/app/schemas/identity.py`
- Create: `apps/api/app/api/identity.py`
- Modify: `apps/api/app/api/auth.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/app/tests/test_identity_api.py`
- Modify tests: `apps/api/app/tests/test_auth.py`

1. Write failing tests for login/me/logout, bad credentials, lockout, admin CRUD, reset password, revoked sessions and last-admin protection.
2. Implement service invariants and generic credential errors.
3. Add `/api/auth/login|me|logout|change-password` and `/api/admin/users` routes.
4. Set/delete HttpOnly cookies with configurable TTL/Secure attributes.
5. Make role resolution session-first while retaining API-key compatibility.
6. Run focused API tests and existing auth tests.

### Task 4: One-time administrator bootstrap

**Files:**
- Create: `apps/api/scripts/bootstrap_admin.py`
- Test: cover bootstrap behavior in `apps/api/app/tests/test_identity_service.py`

1. Test that bootstrap creates an admin only through an explicit password and rejects duplicate usernames.
2. Implement an interactive `getpass` script; do not accept or print a default password.
3. Verify against a temporary SQLite URL.

### Task 5: Frontend auth store and login

**Files:**
- Create: `apps/web/src/api/identity.ts`
- Create: `apps/web/src/types/identity.ts`
- Modify: `apps/web/src/stores/auth.ts`
- Modify: `apps/web/src/views/LoginView.vue`
- Modify: `apps/web/src/router/index.ts`
- Modify: `apps/web/src/components/AppShell.vue`
- Test: `apps/web/src/stores/auth.test.ts`
- Test: `apps/web/src/views/LoginView.test.ts`

1. Write failing tests for real credential submission, error/loading states, session restore and logout.
2. Implement cookie-session API calls with `credentials: include`.
3. Keep temporary compatibility getters for old API-key call sites, but never persist an API key in the browser.
4. Make router guards await session restoration and enforce admin route metadata.
5. Run the focused Vitest files and TypeScript check.

### Task 6: Personnel management UI

**Files:**
- Modify: `apps/web/src/modules/console/nav.ts`
- Modify: `apps/web/src/modules/console/routes.ts`
- Modify: `apps/web/src/modules/console/layout/ConsoleLayout.vue`
- Create: `apps/web/src/modules/console/pages/UserManagementPage.vue`
- Create: `apps/web/src/modules/console/pages/UserManagementPage.test.ts`

1. Write tests for loading, search, create, edit, reset-password, deactivate and forbidden state.
2. Implement a real page using existing console tokens/components and restrained editorial styling.
3. Remove the API-key unlock form from the console; render only for authenticated administrators.
4. Verify keyboard labels, status announcements, confirmation and responsive behavior.

### Task 7: Regression and security gate

1. Run focused backend identity/auth tests.
2. Run `apps/api/.venv/Scripts/python.exe -m pytest` from `apps/api`.
3. Run Ruff format/check for changed backend files, then repository checks.
4. Run `npx vue-tsc --noEmit`, `npx eslint . --ext .ts,.vue`, `npx vitest run`, and `npm run build` from `apps/web`.
5. Run `git diff --check`.
6. Verify no password hash/token appears in API JSON or logs and document any unrelated pre-existing gate failures.

No git staging or commit is part of this execution because the existing worktree contains unrelated owner changes.
