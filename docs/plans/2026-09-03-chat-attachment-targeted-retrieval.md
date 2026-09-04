# Chat Attachment Targeted Retrieval Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add precise clause/block retrieval for large temporary chat attachments while preserving the current full-document analysis path and its rollback behavior.

**Architecture:** Query Routing deterministically chooses either the frozen full-text Goal or a new targeted-question Goal. Execution performs actor/session-bound hybrid retrieval over a private, manifest-bound attachment index. Evidence represents retrieval hits as a distinct contract that cannot be mistaken for whole-document coverage. Analysis answers only from admitted hits and Claim verification; Delivery reuses the existing answer/citation surface. One neutral attachment-primary dispatcher selects a contract-specific profile from the already validated Goal; the existing full-text facade remains unchanged, and both profiles use the same five-layer services rather than creating an API/ChatService side path.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, existing embedding provider, filesystem-backed temporary attachment store, pytest; Vue 3/Vitest only for unchanged-contract regression.

---

## Approval scope

This plan is intentionally additive. It does not authorize implementation until the owner approves it.

Owner approval covers these decisions:

1. Add Query Routing Goal `knowledge.attachment_targeted_question`.
2. Add Execution capability `attachment_targeted_retrieval.v1` and tool `attachment_targeted_retrieval`.
3. Add a distinct targeted-retrieval result/Evidence family; do not reuse `AttachmentChunkFactsPayloadV1` as if Top-K were full-document coverage.
4. Add feature flag `FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1`.
5. Preserve this routing precedence:
   - a full-document or composite request uses the current full-text route;
   - an explicit clause/page/table/heading or bounded topic question uses targeted retrieval;
   - an ambiguous request uses the current full-text route.
6. A missing/low-confidence hit produces an insufficient Evidence decision, an Analysis non-deliverable result, and a Delivery-owned refusal view. It does not create a post-Execution RoutePlan clarification and never silently falls back to a guessed answer, knowledge-base search, bounded preview, legacy execution, or full-text execution.
7. Disabling only the new flag restores the current all-chunk full-text route. Disabling the existing full-text flag continues to restore the pre-existing 20,000-character/file and 48,000-character/request compatibility path.

## Hard non-regression boundaries

- Do not rename, weaken, or reinterpret:
  - `knowledge.attachment_full_text_analysis`
  - `attachment_full_text_analysis.v1`
  - `AttachmentFullTextExecutionRequestV1`
  - `AttachmentChunkFactsPayloadV1`
  - `AttachmentChunkSupportContentV1`
  - `AttachmentFullTextVerifiedAnalysisV1`
- Do not add attachment retrieval in `apps/api/app/api/chat.py` or as a `ChatService` helper. `ChatService` may only dispatch an already validated RoutePlan and project the returned Delivery view.
- Do not reuse the knowledge-base vector collection or write temporary attachments into a KB index.
- Do not add a second orchestration chain, second conversation-memory read, hidden scope expansion, or alternate citation mapping.
- Preserve the current `LegacyChatIngressAdapter` compatibility entry used to construct the trusted QueryEnvelope. The forbidden fallbacks are `LegacyExecutionIntentAdapter`, old RAG execution, attachment preview injection, and the current full-text tool after a targeted Goal has already been selected.
- Do not change upload DTOs, QueryEnvelope fields, SSE event vocabulary, or frontend event types. If implementation proves such a change necessary, stop and request a new owner-approved contract plan under iron law 10.
- Do not modify frozen evaluation data. Add a new targeted-retrieval evaluation set.
- V1 and `data/legacy_backup/` remain untouched.

## Intended runtime

```text
Query Routing
  ├─ full/composite/ambiguous ─> existing full-text Goal ─┐
  └─ bounded specific query ───> targeted Goal ──────────┤
                                                         v
                       neutral attachment-primary dispatcher
                         ├─ unchanged full-text profile ─> existing all-chunk tool
                         └─ targeted profile ────────────> hybrid Top-K tool
                                                         │
Execution <── exact authorized attachment scope + manifest/index hashes
  │
Evidence <── distinct targeted-hit Evidence + retrieval limitations
  │
Analysis <── query-specific candidates + ClaimVerifierV2
  │
Delivery <── existing AnswerView/CitationItem surface
```

Targeted retrieval order is deterministic:

1. protect exact locator/heading matches;
2. generate lexical and semantic rankings over only the authorized attachment chunks;
3. fuse rankings with a fixed, versioned policy;
4. add at most one adjacent chunk on each side for context;
5. enforce the context token budget and stable tie-breaking;
6. preserve Evidence-owned citation identity and source locators.

Each derived semantic index is built lazily inside its one owned attachment directory, contains chunk identities/hashes/vectors rather than copied raw text, and is bound to the non-reversible actor/session ownership hash, its single `attachment_ref`, `manifest_hash`, `chunk_manifest_hash`, chunker version, embedding provider/model/version/dimension fingerprint, index schema/version, and creation time. A mismatch rebuilds that attachment index. For a multi-file request, the tool constructs a non-persisted `AttachmentRetrievalUniverseV1` bound to the exact ordered attachment refs and their exact ordered index/manifest hashes; the universe hash closes ranking and output. Deleting an attachment or session removes its index with the existing directory deletion and cannot leave a persisted combination index. Embeddings are protected derived attachment data and follow the same access, retention, audit, and deletion boundary.

## Versioned policy proposed for V1

| Policy item | V1 value |
| --- | --- |
| Lexical/semantic candidate count | 32 per ranking |
| Final evidence chunks | 8 before neighbor expansion |
| Neighbor expansion | previous/next chunk, same attachment only |
| Maximum emitted context | 12,000 estimated tokens |
| Maximum new-index build per request | 512 chunks, bounded batches/calls, one shared deadline; otherwise typed budget refusal |
| Fusion | deterministic reciprocal-rank fusion, fixed `k=60` |
| Exact locator precedence | protected from semantic reranking |
| Tie break | exact-match class, fused score, attachment order, chunk ordinal, chunk ID |
| Empty/low confidence | Evidence insufficient -> Analysis non-deliverable -> Delivery refusal |
| External text boundary | send only the exact ScopeGrant-authorized query/chunks to the configured embedding provider |

Exact locator matching may proceed without an embedding call only when exactly one structural block matches, every chunk belonging to that block is present in the current bound manifest, `source_truncated=false`, no block chunk is unprocessed, and no ordinal/source-span gap exists. This is an explicit documented path with reason code `ATTACHMENT_TARGETED_EXACT_MATCH_SEMANTIC_NOT_REQUIRED`. A missing, corrupt, expired, or stale index is never used. All non-exact semantic-provider failures fail closed.

## Terminology and rollback matrix

- **Current full-text primary:** the existing five-layer all-chunk path enabled by `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`; it does not use the 20K preview.
- **Bounded compatibility path:** the older 20,000-character/file and 48,000-character/request path used only when the existing full-text flag is off.

| Targeted flag | Full-text flag | Required behavior |
| --- | --- | --- |
| `true` | `true` | specific queries use targeted profile; full/composite/ambiguous queries use current full-text primary |
| `false` | `true` | every attachment request uses current full-text primary; no preview |
| `false` | `false` | bounded compatibility path: 20K/file and 48K/request |
| `true` | `false` | startup/configuration refusal because a required dependency is disabled |
| targeted runtime failure | `true` | terminal typed refusal; never switch to full-text or bounded compatibility |
| targeted RoutePlan resumes after flag turns off | any | refuse the stale plan and require a fresh request/reroute; never reinterpret it downstream |

## Execution branch and checkpoints

After approval, create the short-lived branch `batch/attachment-targeted-retrieval` from the then-current `main`. Commit each accepted contract/module slice separately. Stop after every batch gate for owner review; do not merge, enable the root runtime flag, or advance to the next batch while its gate is red. Rebase if the branch outlives the current short implementation window, then delete it promptly after the approved merge.

## Batch 1 — Contracts, flag, and Query Routing strategy

### Task 1.1: Record the owner-approved architecture

**Files:**

- Create: `docs/decisions/2026-09-03-chat-attachment-targeted-retrieval-v1.md`
- Create: `docs/api/attachment_targeted_retrieval_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`

**TDD/document steps:**

1. Write the ADR as `Proposed` until this plan is approved; after approval set it to `Accepted` before code changes.
2. Freeze the Goal, capability, tool, request/result, Evidence, Analysis, flag, timeout/budget, failure, provenance, and rollback names.
3. State that targeted retrieval coverage is not whole-document coverage.
4. Document the only allowed transition back to the existing full-text path: the targeted flag being off before routing. Runtime failure after targeted routing must not switch paths.
5. Add operating-guide diagrams for cold-index and warm-index requests.

### Task 1.2: Add a default-off feature boundary

**Files:**

- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/tests/test_chat_attachments_v1.py`
- Modify: `apps/api/app/tests/test_container_wiring.py`

**Steps:**

1. Add failing tests for typed default `False`, exact environment name, safe example `false`, local mirror `true`, prerequisites, and runtime boundary wiring.
2. Run:

   `pytest -q apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_container_wiring.py`

   Expected: new tests fail because the flag does not exist.
3. Add `chat_attachment_targeted_retrieval_v1: bool = False` mapped by Pydantic to `FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1`.
4. Add immediate Chinese comments to all four configuration surfaces. The comment must disclose that the capability depends on the current full-text chain, Delivery view transport, and embedding provider; accesses only actor/session-owned temporary attachments; may send the exact authorized query/chunks to the configured embedding provider; stores embeddings as protected derived data; and rolls back to current full-text analysis.
5. Enforce prerequisites: chat API, attachments, QueryEnvelope, server memory, authorized scope, Goal Routing, RoutePlan, `delivery_view_sse_v1`, existing full-text analysis, SQLite persistence, the existing dedicated attachment semantic-completion provider, and an embedding provider with a non-empty provider/model/version/dimension fingerprint.
6. Add startup-failure tests for a missing DeliveryView dependency, missing embedding provider/fingerprint, targeted-on/full-text-off, and incomplete semantic-completion configuration. A unique exact match may skip an embedding call at runtime, but it does not waive safe startup configuration.
7. Keep root `.env` false during Batches 1–3. Flip it only after Batch 4 gates pass; the local YAML remains the audit mirror of intended on-state.
8. Re-run the tests; expected: pass.

### Task 1.3: Add a pure, deterministic attachment-query strategy selector

**Files:**

- Create: `apps/api/app/domain/context/attachment_query_strategy.py`
- Create: `apps/api/app/tests/test_attachment_query_strategy.py`

**Steps:**

1. Write failing table tests for:
   - exact article/clause/section/page/table/row locators;
   - named bounded topics such as “违约责任怎么规定”;
   - whole-document summary/review/risk/action requests;
   - mixed requests such as “总结全文并重点看第八条”;
   - ambiguous attachment questions;
   - punctuation, Chinese numerals, Arabic numerals, and case normalization.
2. Implement one SSOT token/regex set and one pure selector returning `full_text` or `targeted` plus bounded reason codes.
3. Apply precedence: full/composite > explicit targeted > ambiguous full-text.
4. Run `pytest -q apps/api/app/tests/test_attachment_query_strategy.py`; expected: pass.

### Task 1.4: Publish the new Goal and exact authorization mapping

**Files:**

- Modify: `apps/api/config/goal_registry.example.yaml`
- Modify: `apps/api/config/agent_run_registry.example.yaml`
- Modify: `apps/api/config/agent_run_registry.smoke.yaml`
- Modify: `apps/api/app/domain/context/temporary_attachment_scope.py`
- Modify: `apps/api/app/domain/agent_run/policy.py`
- Modify: `apps/api/app/application/goal_routing_service.py`
- Modify: `apps/api/app/application/authorized_scope_service.py`
- Modify: `apps/api/app/application/analysis_directive_service.py`
- Modify: `apps/api/app/tests/test_goal_registry.py`
- Modify: `apps/api/app/tests/test_agent_run_registry.py`
- Modify: `apps/api/app/tests/test_goal_routing_service.py`
- Modify: `apps/api/app/tests/test_authorized_scope_grant.py`
- Modify: `apps/api/app/tests/test_analysis_directive_v1.py`

**Steps:**

1. Add failing tests that targeted selection emits only `knowledge.attachment_targeted_question`, requires only `temporary_attachment`, maps to `grounded_answer`, and authorizes exactly `attachment_targeted_retrieval.v1` plus `temporary-chat-attachment-store-v1`.
2. Add negative tests proving full/composite/ambiguous requests still emit the frozen full-text Goal and that flag-off never emits the new Goal.
3. Add tests proving the ScopeGrant contains no KB IDs, document IDs, business entities, row policies, or field policies.
4. Implement the new registry entries and exact authorization branch without changing full-text entries.
5. Run the focused tests; expected: pass.

**Batch 1 gate:** owner reviews the new Goal/capability semantics and role permissions. No Execution implementation starts until this gate is approved.

**Suggested commit:** `docs(api): define governed attachment targeted retrieval v1`

## Batch 2 — Private chunk index and governed Execution capability

### Task 2.1: Add targeted retrieval and index contracts

**Files:**

- Create: `apps/api/app/domain/context/attachment_retrieval_index.py`
- Create: `apps/api/app/domain/agent_run/attachment_targeted_retrieval.py`
- Modify: `apps/api/app/domain/agent_run/execution_result.py`
- Modify: `apps/api/app/domain/agent_run/planning.py`
- Create: `apps/api/app/tests/test_attachment_retrieval_index_contract.py`
- Create: `apps/api/app/tests/test_attachment_targeted_execution_contract.py`

**Steps:**

1. Write failing validation tests for per-index actor/session ownership hash and single attachment ref; exact ordered multi-file universe refs/index hashes; complete retrieval-universe hash; manifest/chunk binding; index schema/version and creation time; embedding provider/model/version/dimension fingerprint; unique chunk IDs; sorted ranks; score bounds; query hash; policy version; complete-versus-limited retrieval universe; and self-hashes.
2. Define `AttachmentRetrievalIndexV1`, non-persisted `AttachmentRetrievalUniverseV1`, `AttachmentTargetedRetrievalRequestV1`, `AttachmentRetrievedChunkV1`, and `AttachmentRetrievedChunksPayloadV1`.
3. Keep raw query and raw text out of the persisted vector index; raw text is returned only inside the authorized tool result for admitted Evidence.
4. Add the new discriminated payload to `ToolPayload` and the new tool literal without altering existing full-text payload validation.
5. Run the two new contract test files; expected: pass.

### Task 2.2: Add owned derived-index storage

**Files:**

- Modify: `apps/api/app/domain/context/chat_attachment.py`
- Modify: `apps/api/app/infrastructure/storage/chat_attachment_store.py`
- Modify: `apps/api/app/tests/test_chat_attachments_v1.py`

**Steps:**

1. Add failing tests for actor/session isolation, single-attachment ref mismatch, atomic write, hash mismatch, corrupt index, stale provider/model/version/dimension fingerprint, and deletion with attachment/session.
2. Add owned read/write methods for `retrieval_index.json` under the existing attachment directory. Every read/write first validates the same metadata ownership boundary as `read_owned_analysis_manifest`.
3. Store only contract JSON with vectors/hashes/identities; never log or expose it via upload/download/list DTOs.
4. Rebuild rather than migrate any stale derived index.
5. Run `pytest -q apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_attachment_retrieval_index_contract.py`; expected: pass.

### Task 2.3: Implement pure locator, lexical, semantic, and fusion ranking

**Files:**

- Create: `apps/api/app/domain/retrieval/attachment_targeted.py`
- Create: `apps/api/app/tests/test_attachment_targeted_ranker.py`

**Steps:**

1. Write failing tests for clause number, heading path, page/table/row locator, keyword, paraphrase embedding, exact-match protection, RRF, stable ties, duplicate chunks, multi-file order, neighbor expansion, and token truncation.
2. Implement deterministic locator normalization and lexical scoring.
3. Reuse the narrow `EmbeddingProvider` protocol for query/chunk vectors, but do not import a vector-store implementation.
4. Fuse only rankings produced from the same sealed `AttachmentRetrievalUniverseV1`. Keep exact hits ahead of non-exact hits.
5. Return a typed empty/low-confidence decision rather than arbitrary top results.
6. Run `pytest -q apps/api/app/tests/test_attachment_targeted_ranker.py`; expected: pass.

### Task 2.4: Compile and execute one exact-scope targeted node

**Files:**

- Create: `apps/api/app/application/temporary_attachment_targeted_plan_compiler.py`
- Create: `apps/api/app/application/temporary_attachment_targeted_tool.py`
- Modify: `apps/api/app/application/plan_executor.py`
- Modify: `apps/api/app/application/container.py`
- Create: `apps/api/app/tests/test_temporary_attachment_targeted_plan.py`
- Create: `apps/api/app/tests/test_temporary_attachment_targeted_tool.py`
- Modify: `apps/api/app/tests/test_execution_plan_validator.py`

**Steps:**

1. Add failing tests for default-off compilation, exact Goal/grant/source/attachment closure, request/route/manifest/index hashes, timeout/call budgets, and PlanValidator approval.
2. Add tool tests for cold-index build, warm-index reuse, stale-index rebuild, exact-hit provider independence, semantic provider failure, foreign session, scope broadening, tampering, cancellation, embedding batch/call/deadline limits, and index-build budget exhaustion.
3. Compile one `attachment_targeted_retrieval` node; do not invoke the current full-text node and do not schedule a second node.
4. Register the tool and PlanExecutor source/payload mapping only when the flag is on. Recheck the flag at compilation/execution so a pending targeted RoutePlan cannot run after rollback.
5. Apply the 12,000-token budget to the typed tool payload before Evidence admission/Analysis handoff, not only to prompt formatting.
6. Bound embedding documents per batch, total provider calls, total embedded chunks, timeout, and cancellation under one Execution deadline; no internal unbounded retry.
7. Ensure error messages and observability contain stable codes/counts/hashes, never attachment text, raw identity, or vectors.
8. Run the three focused test files; expected: pass.

**Batch 2 gate:** exact authorization/isolation tests are 100% green; owner reviews the hybrid ranking policy and sample retrievals before Evidence work.

**Suggested commits:**

- `feat(execution): add private attachment retrieval index`
- `feat(execution): retrieve targeted attachment chunks in exact scope`

## Batch 3 — Evidence, verified answer, Delivery, and single-primary integration

### Task 3.1: Add distinct targeted-hit Evidence

**Files:**

- Modify: `apps/api/app/domain/evidence/candidates.py`
- Modify: `apps/api/app/domain/evidence/normalizers.py`
- Modify: `apps/api/app/domain/evidence/provenance.py`
- Modify: `apps/api/app/domain/evidence/conflicts.py`
- Modify: `apps/api/app/application/evidence_citation_catalog_v1.py`
- Create: `apps/api/app/tests/test_attachment_targeted_evidence_contract.py`
- Modify: `apps/api/app/tests/test_temporary_attachment_citation_catalog_v1.py`

**Steps:**

1. Write failing tests proving targeted hits cannot deserialize as `AttachmentChunkSupportContentV1` and cannot claim whole-manifest processing completeness.
2. Add `AttachmentRetrievedChunkSupportContentV1` with retrieval policy/hash/rank/match/provenance fields and explicit `retrieval_universe_status`.
3. Require the sealed retrieval universe, RoutePlan requirement subjects, Directive subjects, and ScopeGrant refs to represent the same complete requested attachment set. Allow actual hit subjects to be a non-empty subset of that universe; reject hits outside it, index/manifest sets inconsistent with it, duplicate ranks, invalid scores, or missing index lineage.
4. Extend provenance/conflict/citation handling while preserving one Evidence-owned `CitationItem[]` path.
5. Run focused Evidence/citation tests; expected: pass.

### Task 3.2: Add query-specific verified Analysis

**Files:**

- Create: `apps/api/app/domain/agent_run/attachment_targeted_analysis.py`
- Modify: `apps/api/app/domain/agent_run/attachment_semantic_analysis_ports.py`
- Create: `apps/api/app/application/attachment_targeted_analysis_strategy.py`
- Create: `apps/api/app/application/attachment_targeted_analysis.py`
- Modify: `apps/api/app/infrastructure/llm/attachment_semantic_completion.py`
- Create: `apps/api/app/tests/test_attachment_targeted_analysis_strategy.py`
- Create: `apps/api/app/tests/test_attachment_targeted_analysis.py`
- Modify: `apps/api/app/tests/test_attachment_semantic_completion_adapter.py`

**Steps:**

1. Add failing tests that the coordinator accepts only `knowledge.attachment_targeted_question` plus a `grounded_answer` directive; requires the Directive subjects, Evidence requirement subjects, ScopeGrant attachment refs, and sealed retrieval universe to be exactly equal; and allows actual targeted-hit subjects to be only a non-empty subset of that authorized universe.
2. Add failing tests that candidate claims answer the exact user query, cite only selected `AttachmentRetrievedChunkSupportContentV1` Evidence, distinguish “not found” from a negative fact, and expose retrieval limitations.
3. Add a bounded `targeted_answer` completion operation and strict structured response validation.
4. Reuse `AnalysisHandoffServiceV2`, `ClaimVerifierV2`, `VerifiedSnapshotBuilderV2`, and `AnalysisOutputAdapterV1`.
5. Add `AttachmentTargetedVerifiedAnalysisV1`; do not reuse or rename the full-text artifact, full-text coordinator, or its `document_analysis` validation branch.
6. Reject any claim whose cited Evidence is absent, out of scope, full-text Evidence, or semantically unsupported. Each Claim binds only the attachment subjects represented by its actual cited hits, not every attachment in the universe.
7. Convert empty/low-confidence Evidence into a non-deliverable/refused Analysis outcome with stable reasons; never assert that the requested clause or fact is absent from the document.
8. Run focused Analysis tests; expected: pass.

### Task 3.3: Add a contract-specific Delivery profile

**Files:**

- Create: `apps/api/app/application/attachment_targeted_delivery.py`
- Create: `apps/api/app/tests/test_attachment_targeted_delivery.py`

**Steps:**

1. Add failing tests for verified direct answers, file/page/heading/table/row citations, mandatory retrieval-scope limitation text, typed no-hit refusal, and claim/catalog closure.
2. Build only existing `AnswerViewModelV1/V2` and `CitationItemV2` shapes.
3. Present “仅覆盖与问题相关的召回片段，不代表全文审查” on every targeted answer, including an exact locator hit.
4. Accept only the targeted Analysis artifact and targeted-hit Evidence. Do not reuse the full-text Delivery closure, which intentionally requires all full-text Evidence refs.
5. For no-hit/low-confidence outcomes, project only the typed Analysis refusal. Delivery must not invent a clarification, fact, or retrieval request.
6. Never expose retrieval scores, vectors, raw authorization detail, or unpresented Evidence.
7. Run the Delivery tests; expected: pass.

### Task 3.4: Add one neutral attachment-primary dispatcher with isolated profiles

**Files:**

- Create: `apps/api/app/application/attachment_primary_dispatcher.py`
- Create: `apps/api/app/application/attachment_targeted_primary_runtime.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/application/chat_service.py`
- Create: `apps/api/app/tests/test_attachment_targeted_primary_runtime.py`
- Create: `apps/api/app/tests/test_attachment_primary_dispatcher.py`
- Modify: `apps/api/app/tests/test_route_plan_cutover.py`
- Modify: `apps/api/app/tests/test_chat_ingress_compatibility.py`
- Modify: `apps/api/app/tests/test_chat_api.py`
- Modify: `apps/api/app/tests/test_chat_delivery_view_sse_v1.py`

**Steps:**

1. Add failing contract/end-to-end tests for a minimal `AttachmentPrimaryResultV1` containing only outcome, `view_model`, `compatibility_text`, presented citations, safe lineage refs, and bounded reason codes. It must not carry a full-text/targeted union of Execution batches, Evidence bundles, Analysis artifacts, raw chunks, vectors, or ranks.
2. Add failing tests showing the dispatcher accepts an already validated RoutePlan and selects exactly one registered profile by Goal.
3. Keep `AttachmentFullTextPrimaryRuntime` and its frozen full-text contracts unchanged. Register it as the full-text profile without adding targeted unions or branches to that class.
4. Implement the targeted profile with its own compiler, targeted Evidence closure, targeted Analysis artifact, and targeted Delivery profile while reusing the shared PlanExecutor, Execution/Evidence orchestrator, Claim verifier, Snapshot builder, and AnswerView/citation surfaces.
5. Keep the dispatcher free of attachment-store, tool, Evidence-normalization, Analysis, and Delivery logic. It only validates the Goal-to-profile registry, delegates once, and returns `AttachmentPrimaryResultV1`; no query reclassification occurs downstream.
6. Limit `ChatService` changes to a transport interlock: recognize the already completed RoutePlan, call the dispatcher, and project the minimal result. It must not receive mode-specific Execution/Evidence/Analysis artifacts, inspect attachment text, re-decide full-text versus targeted, call a tool, or build citations.
7. Preserve the required `LegacyChatIngressAdapter` QueryEnvelope compatibility entry. Prove targeted failure is terminal and never calls attachment preview `build_model_context`, `LegacyExecutionIntentAdapter`, old RAG/KB retrieval, or the full-text tool.
8. Add non-streaming tests proving Delivery `compatibility_text` becomes `ChatResponse.answer` while the frozen legacy `ChatResponse.citations` remains empty. Attachment citations remain in the structured AnswerView/server-side Delivery result.
9. Add streaming tests allowing the one existing `ContextEvent.standalone_query`, while proving no extra query copies and no attachment text, chunks, vectors, ranks, or authorization detail enter SSE. `answer_delta`, citations, and `answer_view` must come only from Delivery projection.
10. Prove full-text route answer text and citation catalog are byte-for-byte unchanged when the targeted flag is on.
11. Run focused dispatcher/primary/chat/API/cutover tests; expected: pass.

**Batch 3 gate:** one top-level attachment dispatch, one selected profile, one-chain trace, claim/Evidence/citation closure, typed no-hit refusal, streaming/non-streaming privacy, and full-text non-regression are green. Owner reviews real cited answers for at least DOCX and XLSX before rollout.

**Suggested commits:**

- `feat(evidence): admit governed attachment retrieval hits`
- `feat(analysis): verify targeted attachment answers`
- `feat(chat): integrate targeted retrieval in attachment primary chain`

## Batch 4 — Evaluation, rollout, and rollback proof

### Task 4.1: Add a new isolated evaluation set

**Files:**

- Create: `tests/evaluation/attachment_targeted_retrieval_cases_v1.jsonl`
- Create: `tests/evaluation/test_attachment_targeted_retrieval_v1.py`
- Modify: `tests/evaluation/README.md`

**Steps:**

1. Add owner-reviewed cases for DOCX/XLSX/PDF: exact clause, Chinese/Arabic numbering, heading, keyword, semantic paraphrase, table row, multi-file collision, no-hit, full-document request, composite request, and ambiguous request.
2. Run train/eval isolation checks before accepting any historical bad case into the new set.
3. Gate proposed thresholds:
   - explicit locator Recall@8: 100%;
   - heading/keyword Recall@8: at least 95%;
   - semantic paraphrase Recall@8: at least 90%;
   - citation-to-source locator correctness: 100%;
   - actor/session isolation and no-fallback cases: 100%;
   - full-text routing/output regression cases: 100%.
4. The owner decides whether these thresholds are sufficient for cutover.

### Task 4.2: Run focused and broad regression gates

Run from repository root:

1. `pytest -q apps/api/app/tests/test_attachment_query_strategy.py apps/api/app/tests/test_temporary_attachment_targeted_plan_compiler.py apps/api/app/tests/test_temporary_attachment_targeted_tool.py apps/api/app/tests/test_attachment_targeted_evidence_contract.py apps/api/app/tests/test_attachment_targeted_analysis.py apps/api/app/tests/test_attachment_targeted_delivery.py apps/api/app/tests/test_attachment_targeted_primary_runtime.py apps/api/app/tests/test_attachment_primary_dispatcher.py`
   - Expected: all targeted-path tests pass.
2. `pytest -q apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_authorized_scope_grant.py apps/api/app/tests/test_temporary_attachment_execution_plan.py apps/api/app/tests/test_temporary_attachment_full_text_tool.py apps/api/app/tests/test_attachment_execution_evidence_contract.py apps/api/app/tests/test_attachment_full_text_analysis.py apps/api/app/tests/test_attachment_full_text_delivery.py apps/api/app/tests/test_attachment_full_text_primary_runtime.py apps/api/app/tests/test_route_plan_cutover.py`
   - Expected: all current full-text tests pass unchanged.
3. `pytest -q tests/evaluation/test_attachment_targeted_retrieval_v1.py tests/evaluation/test_route_plan_frozen_eval.py tests/evaluation/test_execution_evidence_frozen_eval.py tests/evaluation/test_regression_v2.py`
   - Expected: new thresholds and all frozen regressions pass.
4. `pytest -q apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_container_wiring.py apps/api/app/tests/test_chat_ingress_compatibility.py apps/api/app/tests/test_chat_api.py apps/api/app/tests/test_chat_delivery_view_sse_v1.py`
   - Expected: flag/dependency matrix passes; trusted QueryEnvelope compatibility ingress remains; preview/legacy execution are not called; non-stream compatibility text and SSE privacy are correct.
5. `pytest -q`
   - Expected: complete backend suite passes.
6. From `apps/web`: `npm run test`
   - Expected: complete frontend suite passes; no shared event/DTO changes.
7. Run `python -m ruff check apps/api/app`, `npm run lint` from `apps/web`, and `git diff --check`.
   - Expected: no violations.

### Task 4.3: Cut over locally and prove rollback

**Files:**

- Modify: `.env`
- Modify: `docs/api/attachment_targeted_retrieval_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`

**Steps:**

1. With all prior gates green and owner approval recorded, set `FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1=true` in root `.env` and restart API workers.
2. Verify a greater-than-20,000-character attachment with:
   - an exact clause query;
   - a paraphrased clause query;
   - a whole-document summary query.
3. Confirm the first two use targeted retrieval and source locators; the third still uses the existing full-text all-chunk path.
4. Exercise the complete rollback matrix, including targeted-on/full-text-off startup refusal, targeted runtime terminal failure, and a pending targeted plan resumed after the flag turns off.
5. Set only the targeted flag to `false`, restart, and confirm all attachment requests return to the current full-text primary without preview or legacy-execution changes.
6. Set the existing full-text flag to `false` with targeted also `false`, restart, and confirm the bounded 20K/file and 48K/request compatibility path. Restore the accepted local configuration afterward.
7. Re-enable targeted only after rollback proof is recorded.
8. Update docs with flag value, prerequisites, restart requirement, provider/fingerprint and authorized external-data boundary, protected-index lifecycle, DeliveryView dependency, pending-plan behavior, failure semantics, and rollback evidence.

**Batch 4 gate:** human owner accepts thresholds and real-file results. Only then is the capability complete.

**Suggested commits:**

- `test(eval): gate attachment targeted retrieval v1`
- `chore(config): enable targeted attachment retrieval locally`

## Final acceptance checklist

- [ ] Owner approved this plan and the two new cross-layer contract names.
- [ ] Full-text Goal/tool/payload/Evidence/Analysis contracts are unchanged.
- [ ] `AttachmentFullTextPrimaryRuntime` remains unchanged and is selected only as the current full-text profile.
- [ ] Ambiguous and whole-document requests still use full-text analysis.
- [ ] Targeted retrieval uses only actor/session-owned manifests and indices.
- [ ] Exact locator matches outrank semantic/model output.
- [ ] Each semantic index is single-attachment/version-bound; a request-scoped hashed universe combines multiple indices without persisting an orphanable set index.
- [ ] Targeted Evidence cannot claim whole-document coverage.
- [ ] Every delivered factual claim resolves to admitted Evidence and one citation catalog.
- [ ] No-hit, provider failure, timeout, tampering, and budget exhaustion fail closed.
- [ ] Every targeted answer shows that retrieval scope is not a full-document review.
- [ ] Non-stream answer text and SSE answer/citation/view events are Delivery projections; the existing single ContextEvent query is preserved, with no extra query copy or chunk/vector/rank/authorization leakage.
- [ ] `LegacyChatIngressAdapter` remains the trusted compatibility ingress; no legacy execution/old RAG/preview fallback runs.
- [ ] Flag-off rollback restores the current full-text route.
- [ ] Existing full-text flag-off rollback remains the 20K/file and 48K/request compatibility path.
- [ ] Backend, frontend, frozen evaluation, new retrieval evaluation, lint, and diff checks pass.
- [ ] System operating guide and ADR/API docs match the live runtime.

## Parallel implementation boundaries after approval

Subagents may be used only after Batch 1 contracts are accepted:

- Agent A: private index contract/storage and storage tests.
- Agent B: pure ranker and retrieval evaluation harness.
- Agent C: targeted Evidence/Analysis/Delivery tests against accepted contracts.
- Primary agent: Query Routing, authorization, compiler/tool integration, shared registries/configuration, final merge, and all gates.

Agents must not edit the same shared contract files concurrently. Each batch is integrated and reviewed before the next begins.
