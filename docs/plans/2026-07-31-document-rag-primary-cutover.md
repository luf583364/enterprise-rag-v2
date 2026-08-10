# Document RAG Primary Cutover Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make document RAG use the governed five-layer result as the Primary delivery without a second retrieval, while retaining one-switch legacy rollback.

**Architecture:** Reuse the already-authorized single retrieval pass (at most one search per selected knowledge base), seal its results into a multi-node Execution batch, govern them through Evidence, verify them through Analysis, and emit the resulting Answer View through Delivery. A new default-off feature flag controls only document routes; business and hybrid routes remain unchanged.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, Vue 3, TypeScript, Pinia, pytest, Vitest.

---

### Task 1: Add the rollout boundary

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Test: `apps/api/app/tests/test_execution_evidence_config_v1.py`

**Steps:**

1. Add a failing default-off/config-synchronization/dependency test for `FF_V2_DOCUMENT_RAG_PRIMARY_V1`.
2. Run the focused configuration test and confirm it fails.
3. Add the typed flag, Chinese comments, local-on value, safe mirror values, dependency validation, and container boundary.
4. Run the focused configuration test and confirm it passes.

### Task 2: Support governed multi-resource document results

**Files:**
- Modify: `apps/api/app/application/tool_payload_adapters.py`
- Modify: `apps/api/app/application/legacy_capability_projector.py`
- Modify: `apps/api/app/application/execution_evidence_shadow.py`
- Test: `apps/api/app/tests/test_agent_tool_payload_contracts_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_passive_shadow_v1.py`
- Test: `apps/api/app/tests/test_multi_resource_evidence_merge.py`

**Steps:**

1. Add tests proving two authorized knowledge bases with different index versions enter one governed batch without provenance loss.
2. Run the focused tests and confirm the current single-KB adapter rejects the case.
3. Generalize the document payload adapter to an explicit authorized KB set.
4. Build one Execution node/result per KB/index while reusing the already-returned evidence.
5. Run the focused tests and confirm single-KB compatibility plus multi-KB provenance.

### Task 3: Add a strict document Primary coordinator

**Files:**
- Create: `apps/api/app/application/document_rag_primary_runtime.py`
- Modify: `apps/api/app/application/analysis_passive_shadow.py`
- Modify: `apps/api/app/application/delivery_shadow_v1.py`
- Test: `apps/api/app/tests/test_document_rag_primary_runtime.py`

**Steps:**

1. Add tests for successful governed delivery, missing prerequisites, insufficient Evidence, and Delivery failure.
2. Run the tests and confirm the coordinator does not exist.
3. Implement a strict coordinator that reuses the Execution/Evidence and Analysis components but converts best-effort absence into a typed Primary failure.
4. Ensure comparison/trace writes remain non-authoritative.
5. Run the focused tests and confirm success/fail-closed behavior.

### Task 4: Move document chat delivery to Primary

**Files:**
- Modify: `apps/api/app/application/chat_service.py`
- Modify: `apps/api/app/api/chat.py`
- Modify: `apps/api/app/application/delivery_view_stream_v1.py`
- Test: `apps/api/app/tests/test_chat_service.py`
- Test: `apps/api/app/tests/test_chat_delivery_view_sse_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_single_invocation_v1.py`

**Steps:**

1. Add tests that Primary performs one retrieval pass without a second Primary lookup, emits one Answer View, uses same-view compatibility text/citations, and fails before legacy answer generation.
2. Run the tests and confirm current Shadow timing fails the expectations.
3. Invoke Primary after retrieval and before answer generation on document routes only.
4. Skip the post-response Shadow rerun for the same document result.
5. Keep disabled-path behavior byte-compatible.
6. Run the focused chat tests.

### Task 5: Verify frontend authority and persistence

**Files:**
- Modify only if tests expose a gap: `apps/web/src/api/business.ts`
- Modify only if tests expose a gap: `apps/web/src/stores/dialogue.ts`
- Test: `apps/web/src/components/MessageBubble.test.ts`
- Test: `apps/web/src/stores/dialogue.business.test.ts`
- Test: `apps/web/src/utils/sseParser.test.ts`

**Steps:**

1. Verify `answer_view` remains the preferred renderer and is persisted in `message-structured-result.v2`.
2. Add a regression test that a compatibility text payload cannot override an accepted Answer View.
3. Run focused Vitest.

### Task 6: Run gates and update operating documentation

**Files:**
- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/migration/2026-07-31-document-rag-primary-cutover-handoff.md`

**Steps:**

1. Run focused backend tests.
2. Run the complete backend test suite.
3. Run frontend Vitest.
4. Run affected evaluation gates.
5. Record the switch, prerequisites, restart requirement, rollback command, tests, and known limitations.
