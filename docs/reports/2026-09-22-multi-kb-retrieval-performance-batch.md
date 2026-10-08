# Multi-KB Retrieval Performance Batch — phase report

Date: 2026-09-22

## Outcome

Phases 1–6 are implemented behind `FF_V2_GLOBAL_KB_RERANK_V1` and a typed
`RetrievalProfile`. Structural acceptance is green: one embedding computation and one global
batch rerank for a three-KB request; either rollback control restores three per-resource rerank
calls. The authorized five-layer chain, pinned Release lineage, CoverageSelector and
Evidence/Citation boundaries remain in place.

The real online Phase 7 A/B is not claimed complete. The running local API rejected both the
existing deployment key and in-process deployment-key request with HTTP 401 because trusted
query ingress requires an interactive authenticated principal. No identity or ScopeGrant was
bypassed. Consequently the quality thresholds and 7–12 second live target remain owner-gated;
no Recall, Citation Accuracy or live latency number is fabricated below.

## Phase 0 — baseline and audit

Files: `.planning/2026-09-22-multi-kb-retrieval-performance/{task_plan,findings,progress}.md`
and this report.

- Actual chain: `AuthorizedResourceRoutingService -> AnswerService -> RetrievalPlanner ->
  per-KB Hybrid -> CrossEncoder -> cross-KB RRF/dedup -> EvidencePack`.
- Query embedding is executed inside vector-store query. A request-local single-flight cache had
  already produced `computations=1`, `hits=3`, `unique_keys=1`, but no explicit retrieval context
  existed.
- Three KB workers called the same local CrossEncoder under one process lock. Recorded calls were
  approximately 8.1 s, 6.4 s and 6.4 s; total Retrieval was approximately 20–21 s.
- RRF uses the unchanged `RRF_K=60`; evidence identity performs cross-resource dedup;
  CoverageSelector ran inside each KB before fusion.
- Raising CrossEncoder batch size 16 to 32 produced approximately 23 s and was rolled back to 16.
- The prior live run did not emit the newly introduced per-KB dense/lexical/Hybrid and
  RRF/dedup/Coverage fields. Those fields are now instrumented, but their fresh baseline values
  require the same authenticated run that blocks Phase 7; they are not backfilled or estimated.

## Phase 1 — request-scoped embedding

Files: `domain/retrieval/request_context.py`, `domain/retrieval/planner.py`,
`infrastructure/vector/{base,memory_store,sqlite_store}.py`, and
`application/answer_service.py` under `apps/api/app/`.

- Added immutable `RetrievalRequestContext` and additive vector-store `prepare_query` /
  `query_prepared` seams.
- `AnswerService` prepares one context before concurrent workers and passes the same read-only
  value to each KB. No cache or vector survives the request.
- Production SQLite/InMemory stores consume the precomputed vector directly; legacy stores and
  `query(text)` remain compatible.
- Test result: three KBs -> one `embed_query` call.

## Phase 2 — raw multi-KB Hybrid recall

Files: `apps/api/app/application/{retrieval_service,answer_service}.py` and
`apps/api/app/tests/test_multi_kb_global_rerank.py`.

- Added `RetrievalService.retrieve_raw()` for governed table-fact/vector recall without any
  reranker or context selection.
- Each raw result retains its exact snapshot artifacts and authorization inputs only for the
  current request.
- Public `retrieve(top_k=...)` remains unchanged and is covered by a compatibility test.

## Phase 3 — RRF, dedup and candidate budgets

Files: `apps/api/app/domain/retrieval/policy.py`,
`apps/api/app/application/retrieval_service.py`, and both application YAML mirrors.

- Added typed `RetrievalProfile`: per-KB recall Top20 and global rerank Top30 by default.
- Existing RRF is reused with `k=60`, followed by an explicit pass over the existing evidence
  identity. Exact identifier and complete-table safety protections remain outside semantic
  quotas.
- Test result: three resource traces each report 20 candidates; one global input contains 30.

## Phase 4 — global CrossEncoder

Files: `apps/api/app/domain/retrieval/{rerank,evidence}.py`,
`apps/api/app/infrastructure/rerank/{cross_encoder,model_access_provider}.py`,
`apps/api/app/infrastructure/llm/model_runtime_scope.py`,
`apps/api/app/application/{retrieval_service,chat_service}.py`, and the global-rerank test.

- Raw candidates are fused and deduplicated before one `rerank_candidates` batch.
- The local CrossEncoder now reports lock queue wait and inference separately while preserving
  its serialized-model safety and failure fallback.
- Test result: global strategy -> one invocation with 30 pairs; retained baseline -> three
  invocations.

## Phase 5 — Coverage and Evidence

Files: `apps/api/app/domain/retrieval/selection.py` and
`apps/api/app/application/{retrieval_service,answer_service}.py`.

- Existing `CoverageSelector.for_context()` runs only after global rerank.
- Identifier completeness and guarded table-start recovery remain after Coverage; global table
  context is keyed by KB/file/table.
- Access is checked before fusion and repeated after any post-rerank backend recovery read.
- `EvidencePack` is still the sole downstream evidence carrier; Analysis, Citation, SSE and
  frontend files were not changed.

## Phase 6 — compatibility and rollback

Files: `apps/api/app/core/config.py`, `apps/api/app/application/container.py`, root `.env` and
`.env.example`, both application YAML mirrors, and the global-rerank test.

- Runtime flag: `FF_V2_GLOBAL_KB_RERANK_V1`.
- Current root `.env`: `true`; `.env.example`: `false`.
- Local YAML profile: `global`; example YAML profile: `per_resource`.
- Prerequisite: `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true`; existing snapshot pinning, access
  revalidation and reranker configuration continue to apply.
- Restart required after environment or YAML changes.
- Rollback: set the flag false or profile strategy `per_resource`, then restart. No index rebuild
  or code rollback is required.

## Phase 7 — evaluation status

Historical note: the stand-alone observation comparator, its CLI and its dedicated tests
were subsequently removed under the owner's direct-implementation instruction. The ADR,
system operating guide, and this report remain as historical context.

- At that checkpoint a pure observation comparator existed for Recall@10, MRR,
  nDCG@10, coverage, citation, correctness and latency. It was not on the serving path.
- Frozen evaluation suite: `145 passed, 31 skipped` (skips are catalogue-declared existing
  phase skips).
- Multi-KB targeted/config tests: `97 passed`.
- Configuration mirror tests: `76 passed`.
- Scoped full backend run reached `5902 passed, 39 skipped, 5 failed`; the five failures identified
  a legacy vector-store call-order regression introduced by the prepared-vector refactor. The
  implementation was corrected so legacy reads perform DB/source filtering and embedding-space
  validation before calling the embedder. The affected vector, failure-order, global-rerank and
  evaluation suites then passed `28 passed`.
- A root-level bare `pytest` remains unsuitable because it also collects copied verification
  workspaces and permission-denied historical log trees. The scoped backend run additionally had
  to ignore `test_activate_knowledge_analysis_egress.py`, whose referenced script is absent from
  the current worktree; neither issue belongs to this Batch.
- Ruff targeted lint: all checks passed.
- Real online global A/B: pending an interactive authenticated principal with the existing
  authorized three-KB scope. Baseline evidence remains approximately 20–21 s Retrieval and three
  rerank calls; no post-change live latency or quality delta is asserted yet.

## Residual risks and owner gates

- Owner must review routing priority, per-resource snapshot/ScopeGrant binding, table-context
  isolation and citation correspondence before traffic cutover.
- RRF's existing dynamic per-resource quota is unchanged. Protected identifiers/table facts may
  legitimately expand Top30; traces expose the actual input count.
- Aggregate dense/Hybrid times sum per-resource work while total retrieval latency is wall time;
  per-resource trace entries carry the individual measurements.
- Full live acceptance still requires the same authorized case set for both strategies and the
  thresholds in the task: Recall@10 regression <=2%, Citation Accuracy regression <=1%, no key
  Evidence/Source Coverage bad-case regression, and target Retrieval P50 <10 s where feasible.
