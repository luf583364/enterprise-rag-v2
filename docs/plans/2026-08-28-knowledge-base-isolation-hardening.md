# Knowledge Base Isolation Hardening Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make every knowledge base an independently versioned logical warehouse and remove the audited cross-KB and lifecycle-state ambiguity.

**Architecture:** Keep shared infrastructure, but make `kb_id` a first-class physical identity and bind every publish to the exact reviewed candidate version. Preserve immutable Release activation and add defense-in-depth rather than introducing a second orchestration chain.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy/Alembic, SQLite, Vue 3, TypeScript, Vitest, Pytest.

---

### Task 1: Candidate-bound publish contract

**Files:**
- Modify: `apps/api/app/application/knowledge_base_operations_service.py`
- Modify: `apps/api/app/schemas/knowledge_base_releases.py`
- Modify: `apps/api/app/api/knowledge_base_releases.py`
- Modify: `apps/web/src/types/knowledgeBasePublishing.ts`
- Modify: `apps/web/src/views/KnowledgeView.vue`
- Test: `apps/api/app/tests/test_knowledge_base_publish_workflow.py`
- Test: `apps/api/app/tests/test_knowledge_base_release_api.py`
- Test: `apps/web/src/views/KnowledgeView.test.ts`

Steps: add candidate ID/hash to readiness and publish requests; write failing stale-candidate tests; compare before creating profile/index/release artifacts; send the bound values from the UI; rerun focused tests.

### Task 2: Lifecycle-separated management UI

**Files:**
- Modify: `apps/web/src/views/KnowledgeView.vue`
- Modify: `apps/web/src/stores/admin.ts`
- Test: `apps/web/src/views/KnowledgeView.test.ts`
- Test: `apps/web/src/utils/knowledgeViewState.test.ts`

Steps: keep the task center limited to real ingestion jobs; keep candidate/active documents in the file table; pass selected `kb_id` to all file-detail reads; verify switching KBs cannot retain stale rows or suggestions.

### Task 3: Fail-closed profile evidence

**Files:**
- Modify: `apps/api/app/application/knowledge_base_profile_suggester.py`
- Test: `apps/api/app/tests/test_knowledge_base_profile_suggester.py`

Steps: add tests for missing and cross-KB metadata; reject both instead of substituting the requested KB; verify deterministic fallback still works with valid evidence.

### Task 4: Physical vector ownership

**Files:**
- Create: `apps/api/alembic/versions/20260828_0034_vector_kb_isolation.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Modify: `apps/api/app/infrastructure/vector/sqlite_store.py`
- Test: `apps/api/app/tests/test_persistence_sqlite.py`
- Test: `apps/api/app/tests/test_retrieval_infra.py`

Steps: write migration and collision tests; rebuild the vector PK as `(collection, kb_id, record_id)`; backfill from metadata; apply SQL-level KB predicates before scoring; reject row/metadata disagreement; verify two KBs may use the same record ID without overwrite.

### Task 5: Reference-aware derived-data governance

**Files:**
- Create: `scripts/maintenance/audit_knowledge_base_isolation.py`
- Create: `apps/api/app/tests/test_knowledge_base_isolation_audit.py`
- Modify: `docs/architecture/system_operating_guide.md`

Steps: implement read-only invariant reporting and explicit per-KB cleanup planning; keep apply mode bounded to unreferenced derived rows; add tests proving active/candidate/release rows are protected; document runbook and rollback.

### Task 6: Verification

Run focused backend and frontend suites, Alembic empty/upgrade tests, database invariant audit in read-only mode, TypeScript build, and affected regression tests. Do not commit automatically because the shared worktree contains extensive owner changes; present the exact patch and results for owner review.
