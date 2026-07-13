## 2026-07-03 P1-P8 platform spine from skeletons to verifiable behavior

### Problem Solved
- After P0, V2 still had many 501/skeleton platform capabilities: upload pipeline, session persistence, observability reads, offline experiments, governance exports, release stamping, reliable audit, evidence storage, and index versioning.

### What Changed
- P1-P4 completed async upload, session/message persistence, observability read APIs, badcase reject, offline experiments, retrieval analysis, release snapshots, query catalog, datasources, and exports.
- P6 extended release manifests and stamped `release_id` onto live QueryLog/Audit records.
- P7 added outbox, evidence store, restricted/core read split, retention, and execution spans.
- P8 added per-KB collection resolver, `IndexVersionRegistry`, rebuild service, and real active index version ids in release `index_map`.

### Why This Design
- Gate tests use real flows instead of placeholder bodies so API shape cannot pass without behavior.
- `release_id` is pinned at process startup, trading hot-switch convenience for immutable request-level reproducibility.
- Outbox is limited to audit/release operations that must not be lost; fire-and-forget telemetry stays lightweight.
- P8 avoids vector migration: legacy KBs fall back to `kb_default`, new versions write new collections, and old collections remain rollback assets.

### Key Files
- `apps/api/app/application/ingestion_service.py`: upload/parse/chunk/index flow and P8 collection resolution.
- `apps/api/app/application/chat_service.py`: chat path, `release_id`, evidence, and spans.
- `apps/api/app/application/db_service.py`: DB query path and audit records.
- `apps/api/app/infrastructure/observability/outbox.py`: reliable audit outbox.
- `apps/api/app/infrastructure/observability/evidence_store.py`: persisted CitationItem-shaped evidence.
- `apps/api/app/domain/knowledge_base/index_registry.py`: index version lifecycle and active collection lookup.
- `apps/api/app/application/index_rebuild_service.py`: rebuild raw KB files into a new collection and produce validation JSON.
- `scripts/release/snapshot.py`: release manifest writer; after P8, `index_map` uses active index version ids.
- `docs/reports/p1_report.md` through `docs/reports/p8_report.md`: phase evidence.

### Verification Evidence
- P1 gate: 5 passed.
- P2 gate: 6 passed.
- P3/P4 gate: 9 passed.
- P6 gate: 5 passed.
- P7 gate: 7 passed.
- P8 gate: 5 passed.
- Latest P8 closeout: backend full suite `217 passed, 12 skipped`; ruff format/check green; frontend `vue-tsc`, `eslint`, `vitest`, and build green.
- P7/P8 reports include manual transcripts and confirm the SSE event schema was not changed.

### Technical Points I Must Understand
- Contract pins cannot be weakened; only pure placeholder bodies may be replaced with real tests based on their docstrings.
- Reproducibility requires live-path `release_id`, not just a manifest file.
- Outbox is a reliability boundary for must-not-lose events, not a universal logging mechanism.
- Index versioning must create a new collection per version; activation changes registry state and does not delete old assets.

### Current Boundaries And Risks
- P3 Recall/MRR/nDCG still lack relevance judgments; placeholder values are not retrieval-quality metrics.
- P8 rebuild/activate has no HTTP write route yet; future work needs permission, audit, and operation-state design.
- The worktree includes concurrent frontend redesign changes, so phase ownership must be separated before review/commit.

### 60-Second Interview Version
> We took a RAG V2 platform that still had many contract skeletons and made the core platform spine verifiable phase by phase. P1-P4 delivered upload, sessions, observability, experiments, and governance reads. P6 connected release manifests to the live request path by stamping `release_id`. P7 added reliable audit outbox, evidence, and spans. P8 added per-KB index versioning: each rebuild writes a new collection, activation only flips registry state, legacy KBs keep reading `kb_default`, and old collections remain rollback assets. Every phase was backed by gate tests, full gates, and manual transcripts.

## 2026-07-06 File content dedup, rename, and replace lifecycle

### Problem Solved
- The knowledge-base upload path treated every upload as a new random `file_id`, so identical bytes in the same KB could create duplicate jobs, duplicate vectors, and confusing file management behavior.
- The product also needed two separate operations: rename as metadata-only, and replace as an explicit content-changing rebuild that preserves file identity.

### What Changed
- Added `content_hash` to `IngestionJob` and `ingestion_jobs`, with Alembic baseline `20260706_0000` and head `20260706_0001`.
- Added one dedup predicate signature, `find_by_content_hash(kb_id, content_hash)`, implemented by both memory and SQLite job stores.
- Upload now hashes validated bytes before generating a new `file_id`; same KB duplicate content returns 409 without disk write or embedding.
- Added `PATCH /api/knowledge-bases/{kb_id}/files/{file_id}` to rename a file by updating job state and vector metadata only.
- Added `POST /api/knowledge-bases/{kb_id}/files/{file_id}/replace` to keep `file_id`/`job_id`, preserve display name, store new bytes, and rebuild derived chunks/facts.

### Why This Design
- Dedup is scoped to KB because KB isolation is product semantics; cross-KB identical content remains allowed.
- Failed jobs are excluded from dedup so users can retry a failed ingest; `needs_ocr` remains included because the same bytes would reproduce the same OCR-needed state.
- Rename does not call embedding because citations read `file_name` from vector metadata; a metadata update is enough.
- Replace is explicit rather than hidden inside upload, so file identity and user intent remain clear.

### Key Files
- `apps/api/app/api/documents.py`: upload dedup, rename endpoint, replace endpoint.
- `apps/api/app/domain/ingestion/models.py`: `content_hash` and progress source of truth.
- `apps/api/app/domain/ingestion/job_store.py`: memory dedup predicate.
- `apps/api/app/infrastructure/persistence/sqlite_registry.py`: SQLite dedup predicate and `content_hash` mapping.
- `apps/api/app/infrastructure/vector/base.py`: vector metadata rename protocol.
- `apps/api/app/infrastructure/vector/memory_store.py`: in-memory metadata rename.
- `apps/api/app/infrastructure/vector/sqlite_store.py`: SQLite vector metadata rename.
- `apps/api/alembic/versions/20260706_0000_baseline.py`: baseline schema.
- `apps/api/alembic/versions/20260706_0001_add_ingestion_content_hash.py`: content hash migration.

### Verification Evidence
- D0-D3 focused tests: `28 passed, 2 warnings in 3.59s`.
- Backend full suite: `250 passed, 8 skipped, 2 warnings in 8.70s`.
- Frontend tests after TS mirror change: `13 passed (13), 42 passed (42)`.
- Vue type check: `npx vue-tsc -b` exited 0.
- Alembic temp DB paths covered by tests: empty `upgrade head`, existing baseline `stamp+upgrade`.

### Technical Points I Must Understand
- A dedup rule must have one predicate owner; routes should call the store method, not fork the condition.
- File rename is metadata consistency, not a retrieval rebuild.
- File replace is identity-preserving rebuild: raw bytes change, derived artifacts are dropped and rebuilt, but `file_id` remains stable.
- `create_all` does not solve existing-table schema evolution; adding columns needs Alembic.

### Current Boundaries And Risks
- Real `data/app.db` was not migrated during implementation; it must be migrated only after review.
- Frontend UI wiring for rename/replace is not part of this backend lifecycle memory unless a later reviewed change connects it.
- Worktree contains concurrent frontend changes; review must separate ownership before commit.

### 60-Second Interview Version
> We made knowledge-base file management content-aware without breaking KB isolation. Upload computes a SHA-256 after validation and before allocating a `file_id`; duplicates in the same KB return 409 and do not hit disk or embeddings, while failed jobs remain retryable. Rename became a pure metadata operation that updates the file record and vector `file_name` used by citations. Replace became an explicit endpoint that keeps `file_id` and `job_id`, stores new bytes, clears old chunks/facts, and rebuilds derived artifacts. The schema change is covered by Alembic and by temp-DB tests for both empty and existing databases.

## 2026-07-07 Full-system smoke testing and discovery of two critical production defects

### Problem Solved
- P0-P9 claims to be a complete platform, but there was no integrated end-to-end test covering the entire system on a fresh database.
- Two real production defects were hiding in the system: audit incompleteness (database exceptions left no trace), and offline experiment pollution (behavioral tracks leaked into live audit logs).

### What Changed
- Implemented `scripts/smoke/full_smoke.py` (779 lines): one-command E2E verification of the full system on an isolated smoke DB.
  - Stage `run`: KB lifecycle, file upload with governance (dedup 409 / rename / replace / disable-enable), five chat routes with hard SSE-order assertions, session mirroring, observability with core-restricted redaction, bad-case loop with isolation gate, real-IR experiments, governance reads, release snapshot, index rebuild-activate.
  - Stage `verify-restart`: restart survival validation—row counts immutable, no outbox redelivery, verbatim messages, release pinning, retrieval continuity.
  - Environment guard: refuses to run against anything not clearly `smoke_*` prefixed.
- Fixed audit completeness defect (commit 82982a3, part 1):
  - Root cause: real Oracle/MySQL executors let raw driver exceptions escape; `db_service` only caught `SqlExecutionError`, so live connection failures bypassed `_record_audit` entirely—refused answer with empty text (latency 16ms) and NO audit row.
  - Fix: two-layer defense: (1) executors wrap any driver exception into `SqlExecutionError` (oracle_execution_failed / mysql_execution_failed), (2) db_service adds final audit-boundary except that logs the stack, audits outcome=error reason=executor_failure, and returns standard refusal text.
  - Verification: same order query now writes audit row (outcome=error, reason=oracle_execution_failed, slot_keys=[order_no], release_id stamped) and returns real refusal.
- Fixed offline experiment pollution defect (commit 82982a3, part 2):
  - Root cause: ExperimentService swapped offline sink to NullSink AFTER Container.__init__ had already handed the real sink AND outbox to DbService—behavioral-track db cases streamed audit rows into live audit.jsonl/outbox (36 of 37 rows in smoke audit log were experiment leakage).
  - Fix: new `_offline_container()` rebuilds db_service with NullSink + outbox=None so every offline audit path is a dead end.
  - Verification: full experiment run leaves audit.jsonl byte-identical (38 -> 38 lines).
- Tests added: unwrapped-executor audit pin (spy sink, slot keys only), oracle/mysql wrapper units (injected boom engines), offline-container dead-end pin.

### Why This Design
- Smoke testing must cover the full system, not just unit-test islands, to surface multi-layer emergent bugs.
- Audit is a security and compliance boundary; it cannot be weakened by catching only one exception type at one layer.
- Offline isolation must be structural (new container) not syntactic (flag check), because container.__init__ happens before offline mode is known.
- Restart verification ensures the system does not lose or duplicate state on process restart—critical for reliability claims.

### Key Files
- `scripts/smoke/full_smoke.py`: full-system E2E test (779 lines).
- `apps/api/app/application/db_service.py`: audit-boundary except block.
- `apps/api/app/infrastructure/db/mysql_executor.py`: driver exception wrapping.
- `apps/api/app/infrastructure/db/oracle_executor.py`: driver exception wrapping.
- `apps/api/app/application/experiment_service.py`: `_offline_container()` builder.
- `apps/api/app/tests/test_db_and_routing.py`: audit exception unit tests.
- `apps/api/app/tests/test_retrieval_experiments.py`: offline container dead-end tests.

### Verification Evidence
- Smoke test stage `run`: 70 PASS (original 2 FAIL: one assertion error fixed, one uncovered the real bugs).
- Smoke test stage `verify-restart`: 7/7 PASS.
- Audit exception units: pass (spy sink verifies slot_keys captured, outcome=error recorded).
- Oracle/MySQL wrapper units: pass (exception injection verifies wrapping into SqlExecutionError).
- Offline container dead-end: pass (NullSink verifies no real sink received).
- Backend full suite (from 2026-07-06): 250 passed, 8 skipped.

### Technical Points I Must Understand
- Audit is a security boundary. Every code path, every exception handler, every layer must guarantee a record. Weak points hide in multi-layer exception handling (executors, service layer, routing layer).
- Isolation must be structural, not syntactic. A flag check or a sink swap is too late if the real object was already handed over; you must rebuild the whole service.
- Smoke testing finds emergent bugs. A unit test for executor exception handling passes. A unit test for offline experiment passes. But the full system smoke test found they interact in a way that leaks audit rows into production.
- Restart validation is distinct from functional testing. The system might work fine during a single run but lose or duplicate state on restart—a separate concern that requires explicit verification.

### Current Boundaries And Risks
- The smoke DB is SQLite. Oracle/MySQL real connection failures are covered by wrapper units but not by full-system verification. Future smoke stages might add Oracle/MySQL test containers.
- Real `data/app.db` has not been re-tested after these fixes; if it contains stale state from before the fixes, a fresh smoke run on an old database might still find leftovers.

### 60-Second Interview Version
> We built a comprehensive end-to-end test suite on an isolated smoke database to verify P0-P9 as a complete system. The first run surfaced two production defects: (1) audit incompleteness—real database exceptions bypassed audit recording because only one exception type was caught; we fixed it with two layers: executors wrap driver exceptions into a standard error type, and db_service adds a final audit-boundary except block; (2) offline experiment pollution—behavioral tracks leaked into live audit logs because the container passed real sinks before offline mode was set; we fixed it by restructuring `_offline_container()` to build a complete service with NullSink. Both defects are now covered by focused unit tests and verified by the full smoke run, which includes a restart stage that validates no state loss or duplication on process restart.

## 2026-07-08 Multi-turn topic inheritance and deterministic table-answer fallback

### Problem Solved
- A user-reported screenshot bug: a terse follow-up like "分别有哪些型号" (and what models, respectively) after a substantive turn about a specific company returned an empty or off-topic answer. The user recalled a prior "memory" fix and asked why it still broke.
- Root cause turned out to be three independent layers, not one: (1) `resolve_context` only inherited the prior turn's topic for four narrow patterns (verify/correction/continue/"X呢"); a subject-less follow-up fell through to a bare `new_question` branch that discarded context entirely; (2) even once the topic was re-attached, the table-fact evidence builder dropped the one field (`row_text`) that actually carried "牌号" (grade), so grade-enumeration questions were structurally unanswerable; (3) the LLM intermittently returned empty text or partial/wrong enumerations for table-heavy prompts regardless of (1)/(2).

### What Changed
- `resolver.py`: added `_is_subjectless_followup` — a two-pronged deterministic detector (leading continuation cue, or a bare interrogative/attribute opener) guarded by `_SUBJECT_PREDICATE_RE` so self-contained questions with their own subject+verb never get rewritten. On match, folds the prior substantive turn plus its company entity into `standalone_query`. Also hardened the existing "X呢" entity-substitution branch so a subject-less fragment ("分别有哪些牌号呢") can no longer be spliced in as a fake company name.
- `planner.py` (`_evidence_from_fact`): evidence text now prefers the fact's full `row_text` (prefixed with company) over the old `company+product_model+specification` assembly, which silently dropped any column not in that fixed triplet — including 牌号.
- `chat_service.py`: added `_wants_model_grade_enumeration` intent detection and `_model_grade_answer`, which builds a complete 型号→牌号 Markdown table directly from ALL retrieved table-fact evidence, bypassing the generator for this question class entirely. Compound "型号+牌号" questions skip decomposition (one table answers both halves instead of duplicating it).
- Separately wired a GLM-based question decomposer (`domain/context/decomposer.py`) for genuinely multi-topic turns, gated by a deterministic `looks_multi_question` pre-check so simple turns never pay for an LLM call.

### Why This Design
- The architecture deliberately replaced V1's free-text LLM query rewriting with a deterministic `ContextResolution` — so topic inheritance had to stay regex/rule-based, not become another LLM call.
- Concatenating the prior turn into `standalone_query` (rather than trying to extract just the subject) was chosen because retrieval is keyword+vector: extra anchor terms only help recall, and it is parse-risk-free.
- For enumeration questions, a deterministic aggregation over the full evidence set is strictly more reliable than "let the model summarize the retrieved chunks" — the model only ever sees the same evidence, so if it can construct the answer, so can straight-line code, without the model's occasional empty/partial output.

### Key Files
- `apps/api/app/domain/context/resolver.py`: `resolve_context`, `_is_subjectless_followup`, subject/continuation/interrogative regex set.
- `apps/api/app/domain/retrieval/planner.py`: `_evidence_from_fact` row_text preference.
- `apps/api/app/application/chat_service.py`: `_wants_model_grade_enumeration`, `_model_grade_answer`, `_group_models_and_grades`, decomposer-skip for enumeration.
- `apps/api/app/domain/context/decomposer.py`: GLM question decomposer.
- `apps/api/app/tests/test_context_resolver.py`, `test_retrieval_answer.py`, `test_chat_service.py`, `test_question_decomposer.py`.

### Verification Evidence
- `test_context_resolver.py`: 17 passed (includes 6 new cases covering the exact screenshot input, bare-attribute variants, and a regression guard for self-contained questions that must NOT inherit).
- Combined resolver/window/chat-service/chat-api/memory-window suite (venv python): 44 passed.
- `test_gate_p0.py`: 5 passed.
- Cross-checked `_evidence_from_fact` and `_model_grade_answer` directly against the real `data/app.db` (23 table_fact rows for one company): output matched the user's source spreadsheet exactly, 型号-by-型号.
- Frontend (unrelated same-day work, `vitest run`): 15 test files / 47 tests passed.

### Technical Points I Must Understand
- Two different "memory" mechanisms exist in this codebase and must not be conflated: the memory *window* (how many past rounds are retained, `select_memory_window`) versus topic *inheritance* (whether a turn's topic gets folded into `standalone_query`). Retrieval routes never read the raw history list — only `standalone_query` reaches them — so a correctly-sized window is useless if inheritance itself is missing.
- A structural bug can look like three unrelated bugs from three different bug reports; the fix for report 1 (resolver) was necessary but not sufficient, because reports 2/3 exposed independent bottlenecks further down the same pipeline.
- False-positive risk in a subject-less-follow-up detector is the central design constraint: a `_SUBJECT_PREDICATE_RE` guard (subject + production verb ⇒ self-contained) is what keeps genuine new questions from being incorrectly rewritten.

### Current Boundaries And Risks
- The LLM's intermittent empty-text generation for table-heavy prompts is worked around (deterministic fallback) but not root-caused; still open.
- This work landed in a working tree that had not been committed since at least 2026-07-07 and was concurrently edited by another session touching the same files (`resolver.py` also gained an unrelated `_STYLE_FOLLOWUP_RE` feature from that other session); commit attribution had to be deferred pending user confirmation rather than guessed.

### 60-Second Interview Version
> A user reported that a natural follow-up question returned an empty answer, and recalled we'd already fixed "chat memory" once — so why did it break again? I traced it to two different mechanisms that get conflated: a memory *window* (how much history is retained) and topic *inheritance* (whether that history reaches retrieval at all) — only the window had been fixed before. I added a deterministic, regex-based subject-less-follow-up detector, guarded against false positives on self-contained questions. But fixing inheritance alone didn't fully solve it: I traced the pipeline further and found the evidence builder was silently dropping the exact field the user was asking about, and separately that the LLM was unreliable on table-enumeration prompts regardless. Rather than keep patching the model side, I added a deterministic aggregation path that builds the answer directly from retrieved evidence for that question class, verified against the real production database, so correctness no longer depends on the model behaving.

## 2026-07-09 Generation-layer reliability: LLM follow-up rewriter + disabling GLM thinking

### Problem Solved
- Two chat-answer failures the deterministic layers couldn't reach: (1) follow-ups outside the regex vocabulary ("在建产能有多少" after a 日本东丽 turn) lost their topic and retrieved company-agnostic garbage; (2) grounded doc answers were truncated mid-sentence after ~35s (retrieval was correct, not refused, no error) — the visible answer just stopped.

### What Changed
- LLM query rewriter (`domain/context/rewriter.py`): a small model (glm-4-flash, 15s/256tok) folds the 5-round memory window into a standalone query, but ONLY for the residual "classified new_question + history exists" case. The deterministic ladder stays the fast path; guards before the LLM call are: raw query with a valid DB slot is never rewritten (must not mangle an order number), a self-contained subject+predicate query skips the LLM (it otherwise "polished" complete questions), and any failure degrades to the original resolution. Span attr `rewrite`(llm/rules/none) on chat.context.
- Disabled GLM thinking for answers (`infrastructure/llm/generator.py`): added `GLMConfig.thinking_type` + `_apply_thinking(body, type)` that sends `{"thinking":{"type":"disabled"}}`; wired through factory; set `thinking_type: disabled` + `max_tokens 1500→2048` on the glm config.

### Why This Design
- The architecture deliberately replaced V1's free-text LLM query rewriting with a deterministic `ContextResolution`; the user explicitly overrode that for the residual follow-up case ("rules don't generalize, land the LLM brain"). Keeping the LLM strictly downstream of the ladder + behind guards preserves the fast path and the DB-slot invariant while gaining generalization.
- glm-5.1 is a *thinking* model: `reasoning_content` and `content` share the `max_tokens` budget, but our SSE delta parser only reads `content`. So hidden reasoning silently consumed the budget and truncated the answer. Grounded Q&A is "answer from evidence" — it does not need chain-of-thought — so disabling thinking is the correct, cheaper, faster choice rather than just raising max_tokens (which keeps the 35s think latency).

### Key Files
- `apps/api/app/domain/context/rewriter.py`: `LlmQueryRewriter`, prompt/parse, self-contained guard.
- `apps/api/app/application/chat_service.py`: `_rewrite_with_context` (residual-case gate + DB-slot guard).
- `apps/api/app/infrastructure/llm/generator.py`: `thinking_type`, `_apply_thinking`, GLM/Ollama streaming.
- `apps/api/app/infrastructure/llm/factory.py`: `build_query_rewriter`, thinking passthrough.
- Tests: `test_query_rewriter.py`, `test_llm_streaming.py`, rewriter cases in `test_chat_service.py`.

### Verification Evidence
- Live A/B on the configured model+key (prompt "用200字介绍北京", max_tokens=1500, stream):
  - thinking ON (default glm-5.1): 23.3s, reasoning=1605 chars, content=200, finish_reason=stop.
  - thinking DISABLED: 11.1s, reasoning=0, content=252, finish_reason=stop.
- End-to-end (real config, open-ended 东华能源 intro, max_tokens=2048, thinking=disabled): 35s/~150 chars truncated → 22s/1292 chars ending in a proper 。
- Query-log proof of the bug: two doc requests, latency 35578ms/31515ms, refused=False, truncated at 151/240 chars (different lengths ⇒ thinking-budget, not a fixed cap).
- Rewriter live: "在建产能有多少"→"日本东丽在建产能有多少"; comparative "和东邦比哪个强度高" inherits; self-contained "贵州能源生产什么型号…" skips in 0ms.
- Backend suite: 321 passed, 8 skipped.

### Technical Points I Must Understand
- A reasoning model's thinking tokens count against `max_tokens` even when you don't render them; parsing only `delta.content` hides the cost, it doesn't remove it.
- "Truncation length varies per request" distinguishes a dynamic budget drain from a fixed max_tokens cutoff (which truncates at a constant token count).
- Put the LLM strictly downstream of deterministic rules and behind invariant guards, so it can only *add* recovery, never break the fast path or corrupt a valid DB slot.

### Current Boundaries And Risks
- glm-4.5 (`decompose_model`) returns HTTP 429 "余额不足" on this account — a billing issue, so multi-question decomposition silently degrades to `[query]` and never actually runs here.
- The Oracle side (order queries) is only half-fixed: the display no longer masquerades a connection failure as "no rows", but thick-mode (Instant Client via `ORACLE_CLIENT_LIB_DIR`) is untested and needs a user-side download.
- Config changes require a backend restart to take effect.

### 60-Second Interview Version
> A grounded answer kept getting cut off mid-sentence after ~35 seconds, and the obvious suspects — top_k, retrieval — were provably fine. I ran a two-shot A/B against the live model and found the answer model was a *thinking* model: for a trivial prompt it produced 1600 characters of hidden reasoning and only 200 of actual answer, and that reasoning was silently eating the token budget so long answers hit the cap mid-content. The fix wasn't "raise max_tokens" — that keeps the 35s think — it was to disable thinking for grounded Q&A, which needs no chain-of-thought; verified end-to-end the same query went from 35s/truncated to 22s/complete. In the same effort I landed an LLM follow-up rewriter for the cases hard rules couldn't generalize, kept strictly downstream of the deterministic ladder and guarded so it can never rewrite an explicit order number or over-polish a self-contained question.
## 2026-07-10｜Answer Budget 六批闭环：从固定 RAG 到预算化回答管线

### 解决的问题
- 固定 Top-K、无上下文预算、固定输出上限和机械历史窗口彼此独立，导致多文件证据覆盖不足、长答案截断、历史噪声和超大结果集不可控。
- 生成截断、上下文裁剪和策略降级缺少统一观测，线上只能看到“不完整答案”，无法判断是检索、预算还是模型结束原因。

### 做了什么
- Batch 1：建立 token 估算、11 类确定性 query classifier、策略配置矩阵和 QueryLog v2 地基。
- Batch 2：按 query type 分配 candidate/rerank/context 预算，加入来源覆盖选择，同时保留 table aggregation 完整表事实。
- Batch 3：按 prompt 估算动态钳制输出 token，把 `max_tokens`、usage 和 `finish_reason` 贯穿 GLM/Ollama、AnswerService、QueryLog 与 span。
- Batch 4：在固定窗口后加入纯 WorkingMemorySelector，按主题相关性选择轮次，并压缩超长内容、保留订单号/型号/公司等标识符。
- Batch 5：对超大结构化结果使用 deterministic summary-export，对 47 行业主验收表保持完整 one-shot。
- Batch 6：实现默认关闭的分层 Map-Reduce；同步 generate 全部在线程运行，失败回退 one-shot，citations lineage 不变。

### 为什么这样设计
- 六批按“分类 → 检索 → 上下文 → 输出 → 记忆 → 策略”依赖顺序推进，每批都能单独回归，避免一次跨层大改无法定位回归来源。
- 所有新决策都确定性优先、故障安全；LLM 只做内容生成，不能决定引用来源、DB 业务槽或审计语义。
- `map_reduce_enabled=false` 是正式兼容边界：关闭时不增加模型调用，不改变答案/SSE/策略结论，甚至不新增零值 span 属性。

### 核心链路 / 关键文件
- `apps/api/app/domain/query/classifier.py`：语义 query type 单一来源。
- `apps/api/app/domain/retrieval/policy.py`、`selection.py`：候选、覆盖与 token 上下文选择。
- `apps/api/app/domain/tokens/estimator.py`、`budget.py`：估算与输出预算恒等式。
- `apps/api/app/domain/context/working_memory.py`：相关轮次选择与瞬态压缩。
- `apps/api/app/domain/generation/strategy.py`、`map_reduce.py`：one-shot / summary-export / map-reduce。
- `apps/api/app/application/chat_service.py`：接线、降级、SSE 输出和聚合数字观测。

### 验证证据
- 测试：六批最终收集 434 个 API 测试，426 passed、8 skipped；Ruff 全绿。
- Gate：默认关闭的 50,001-token summary 仍 one-shot；开启后 citations=selected evidence；异常时输出原 one-shot 且策略为 `map_reduce_degraded`。
- 实测：47 行上海石化表保持完整输出；150 行触发 summary-export；真实 GLM usage/finish_reason 可观测。

### 我必须理解的技术点
- retrieval score、rerank score、context selection score 必须分清语义和生命周期。
- token 预算是跨层约束，不是只设置 provider 的 `max_tokens`。
- 历史窗口与工作记忆选择不同：前者限制候选历史，后者决定哪些轮次真正进入 resolver/rewriter。
- citations 必须源自模型实际看到的 selected evidence；改变答案策略不能重建第二套引用。

### 当前边界与风险
- Map-Reduce 默认关闭，尚未做真实 GLM 开启后的成本、延迟和质量评估。
- `map_groups/map_partials` 当前写入 span；持久化 QueryLog 是否新增字段受 Batch 6 文件边界冲突限制，待复核。
- 启发式 token 估算误差约 ±25%，需要持续用真实 provider usage 校准。

### 60 秒面试表达
> 我把一个固定 Top-K、固定输出长度的企业 RAG 管线拆成六个依赖有序的预算层：先做确定性语义分类，再按问题类型分配候选和上下文预算，用来源覆盖选择避免单文件霸榜；随后把输出 token、真实 usage 和 finish_reason 贯穿到观测层，再加入故障安全的工作记忆选择。对于 100 条以上结构化结果，我们输出确定性摘要和预览；对于超长总结，提供默认关闭的 Map-Reduce，所有同步模型调用在线程执行，失败自动回退 one-shot，引用仍严格对应 selected evidence。最终 434 个测试全量回归，且默认关闭时保持协议和行为兼容。
