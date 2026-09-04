# Governed Effect Foundation P4-A Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add the inert P4-A1 governed Effect contracts and deterministic admission validator without enabling any write path.

**Architecture:** Compose existing immutable request, plan, ScopeGrant and runtime-lineage refs into sealed Effect/approval artifacts. Add one pure validator that returns stable decisions; do not register it with PlanExecutor, routes, Tool adapters, stores or feature flags in this batch.

**Tech Stack:** Python 3.11+, Pydantic v2, pytest, existing canonical SHA-256 and versioned-ref contracts.

---

### Task 1: Freeze the P4-A1 decision and API contract

**Files:**
- Create: `docs/decisions/2026-09-03-governed-effect-foundation-p4-a-v1.md`
- Create: `docs/api/governed_effect_foundation_v1.md`

**Step 1:** Document P4-A1/P4-A2/P4-A3 sub-gates and the accepted P4-A1-only scope.

**Step 2:** Document exact contracts, stable reason codes, security boundaries, deferred work and rollback.

**Step 3:** Verify the docs do not claim runtime availability.

### Task 2: Write failing governed Effect contract tests

**Files:**
- Create: `apps/api/app/tests/test_governed_effect_foundation_v1.py`

**Step 1:** Test strict, frozen, hash-sealed and exact-version behavior.

**Step 2:** Test E1 actor ownership and E2 target classification.

**Step 3:** Test exact approval binding, expiry and one-shot replay denial.

**Step 4:** Test current request/plan/ScopeGrant/runtime mismatch, missing budget and idempotency conflict reason codes.

**Step 5:** Test source boundaries and confirm existing Skill manifests still reject E1/E2.

**Step 6:** Run `pytest -q app/tests/test_governed_effect_foundation_v1.py` from `apps/api`; expect collection/import failure before implementation.

### Task 3: Implement the minimum P4-A1 domain module

**Files:**
- Create: `apps/api/app/domain/agent_run/governed_effect.py`

**Step 1:** Implement exact version constants, enums/literals and immutable sealed artifacts.

**Step 2:** Implement build/create helpers and cross-contract validators.

**Step 3:** Implement a pure `validate_governed_effect_admission` function that returns one stable decision and has no side effects.

**Step 4:** Run the focused contract tests; expect PASS.

### Task 4: Verify architecture boundaries and regression safety

**Files:**
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/plans/2026-09-01-enterprise-skill-runtime-post-v0.1-upgrade-roadmap.md`
- Modify: `.planning/2026-09-02-p4-entry-and-first-effect/*`

**Step 1:** Record P4-A1 as contract-only and P4-A2/P4-A3/P4-B as not implemented.

**Step 2:** Run focused tests for governed Effect, Skill Runtime contracts, ExecutionPlan validator and PlanExecutor.

**Step 3:** Run Ruff on new Python files.

**Step 4:** Run the affected backend regression set and report exact results. Do not claim P4 completion or enter P3.5.
