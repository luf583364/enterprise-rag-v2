# Batch 4 Resource Authorization V2 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a Resource Authorization V2 candidate calculator and operations surface without changing V1 normal-query authorization.

**Architecture:** Extend the existing `knowledge_base_access_grants` truth with the minimum V2 metadata and expose a typed resolver that joins authoritative user, effective membership, department, and grant records. Keep the V1 reader and ScopeGrant production consumers untouched; expose V2 only through controlled management diagnostics, preview and comparison APIs.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy/Alembic, SQLite test persistence, Vue 3, TypeScript, Vitest, pytest.

---

### Task 1: Freeze actual V1 behavior

**Files:**
- Modify: V1 authorization tests and architecture/API documentation identified by the audit
- Test: V1 reader compatibility and owner/shared distinction tests

1. Read the V1 reader, grant persistence and current tests; record exact predicates.
2. Add a failing Golden test for PRIMARY Department-to-KB QUERY authorization.
3. Confirm its pre-change V1 result and preserve it through Batch 4.

### Task 2: Evolve the current grant authority

**Files:**
- Create: one Alembic revision after `20260826_0032`
- Modify: existing grant ORM/domain/store/admin services and purge blocker locations
- Test: migration upgrade, fail-closed downgrade, re-upgrade, V1-compatible backfill

1. Add failing tests for USER grants, grant state/windows, history preservation, uniqueness, revision and audit atomicity.
2. Extend `knowledge_base_access_grants`; do not add a second grant table.
3. Backfill Department QUERY grants without changing their V1 effect.
4. Reject downgrade when V2-only data cannot be represented safely.

### Task 3: Implement shadow V2 calculation and comparison

**Files:**
- Create/modify: identity authorization domain/application ports and persistence readers in the established package layout
- Test: resolver, source aggregation, functional-capability composition, preview, comparator and anti-forgery tests

1. Write failing resolver tests for effective PRIMARY/SECONDARY membership, disabled/future/expired inputs, and USER exceptions.
2. Implement one batched resolver returning resource actions, all sources, evaluated time and authorization revision.
3. Implement V1/V2 comparison as a management/diagnostic operation only.
4. Ensure no V2 component is imported by V1 chat/ScopeGrant runtime paths.

### Task 4: Upgrade existing admin controls and frontend

**Files:**
- Modify: existing knowledge-base grant API/service/schema/tests and identity management UI/types/API/tests

1. Keep Department grant API compatibility; add guarded User grant, preview and comparator routes in the existing API style.
2. Add frontend controls with explicit “shadow / pre-cutover” labels and no write entry without grant-manage capability.
3. Require expiry for User exceptions and describe `access_enabled` accurately.

### Task 5: Document and verify

**Files:**
- Modify: `docs/architecture/authorization_model_v1.md`, `docs/architecture/system_operating_guide.md`, `docs/api/authorization_api_v1.md`
- Create: Resource Authorization V2 architecture/API documentation
- Test: backend/full frontend/type/build/lint/migration/integrity checks

1. Document CURRENT V1, SHADOW V2 and PLANNED Batch 5 boundaries and the V1 truth table.
2. Run targeted and full verification, including V1 chat compatibility and live database integrity.
3. Update the plan/progress records and stop without a commit.

