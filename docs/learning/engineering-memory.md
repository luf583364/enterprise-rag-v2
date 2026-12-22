## 主题索引

2026-10-27 整理。本文件保存可复用经验、历史背景与证据入口，不是当前总进度表或另一套执行规则。默认规则见 [AGENTS](../../AGENTS.md)，方法见[排错手册当前执行区](troubleshooting-playbook.md#修复与交付执行规则)；这里只按任务检索相关专题。

| 专题 | 历史经验及权威/证据入口 |
| --- | --- |
| 企业知识问答中的业务同义词 | [用户叫法与资料术语不一致](#business-term-equivalence)：关系分类、检索边界、成对验收和年休假案例 |
| 用户结果、证据层级与返工 | [交付经验](#delivery-evidence-history)、[十五天复盘](../reports/2026-10-26-fifteen-day-engineering-retrospective.md)；执行方法统一由手册维护 |
| 上下文与路由演进 | [早期上下文](#context-history)、[历史输入](#history-input-history)；[QueryEnvelope](../api/query_envelope_v1.md)、[RoutePlan](../api/route_plan_v1.md)、[五层ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)及[路由修复证据](../../logs/routing-intent-fix-20261024-01/REPORT.md) |
| 模型参数与接入 | [thinking历史](#thinking-history)、[接入经验](#model-access-history)；[型号兼容报告](../reports/model-addition-20261026/REPORT.md) |
| Office R2/R3与后续验收 | [Office历史及就地状态说明](#office-history)；[有效进度入口](../plans/2026-10-22-enterprise-skills-v1/progress.md)、[批准增量](../decisions/2026-10-23-office-copy-and-semantic-verification-increments.md) |
| 记录与五层快照 | [记录历史](#recording-history)；[批准合同](../decisions/2026-10-23-required-conversation-recording-v1.md)、[限定结项及后续具体缺陷](../reports/2026-10-25-recording-status.md) |
| 资产复用与路线收缩 | [资产去向与验证等级](#asset-review-history)；[10月27日审查及停止决定](../reports/2026-10-27-reusable-assets-review.md)，不授权新实施或删除 |

使用原则：批准合同决定边界，相关验收证据支持完成状态；日期较新不自动推翻合同。各条目的“当前/未完成”、配置、次数及授权均限记录时点，后续说明在原条目旁标注；不能推定当前进程已加载。缺少依据保留待核实，不因此重跑验收。历史“我必须理解/面试表达/待理解点”是可选学习材料，可按用户本次要求或已确认的长期学习偏好使用；解释过不等于用户已经掌握，历史材料不作为人员能力证明，个人学习记录不自动写入本文件，也不改变工程验收或发布门禁。

<a id="business-term-equivalence"></a>
## 2026-11-06 用户叫法与资料术语不一致

**适用场景。** 用户使用口语、简称或业务别称提问，生效资料使用正式术语。期望同一意图的等价问法找到同一条款；条件、所求事实或业务概念发生变化时，回答应随之变化。以下是设计与验收口径，运行实现待验证。

| 词之间的关系 | 建议行为 |
| --- | --- |
| 业务范围内已确认等价，如人事制度里的“年假／年休假” | 保留原问，在选库和检索时共用同一条已确认映射。原词与正式词共同参与召回；回答可沿用用户叫法，引用显示文件正式条款。 |
| 上下位或仅相关，如“休假／年休假”“年假／调休” | 可作查找相关章节的线索。用户问全部假别应保留范围，问调休应查调休条款。 |
| 简称有多个可能含义 | 先用当前业务域、用户指定范围及上下文消歧。只有不同解释会实质改变答案且现有信息不足时，才问一个具体的澄清问题。 |

**处理边界。** 由业务负责人确认术语、别名和适用范围；模型提出的新别称可作为待审候选。Query Routing 保留原问题中的对象、时间、数量边界、否定和所求事项，Execution 在同一授权范围和生效版本内检索。Evidence 与 Analysis 仍按原问题核对条款及例外。例如“刚满 10 年有几天年假”要核对工龄分界；“年假怎么申请”需要流程依据；“我还剩几天年假”需要本人的已休与余额数据，制度额度不能证明个人余额。

**如何验收。** 固定账号和发布版本，先对照自动选库与指定库，再只替换一个变量：同义问法应得到一致结论和有效引用；边界值变化应正确改变答案；相关概念不得串答。记录原问、扩展词、选中库与版本、召回及送入核验的切片 ID 和最终引用。按链路定位首次丢失正确切片的位置，分别处理选库、召回、证据筛选或核验问题。

**通用修复计划与交付顺序**

1. 建立跨业务对照样例。从生效资料选取人事以外至少一个业务域，并记录预期来源和可回答范围。例如产品手册中经资料确认的全称与缩写；物流中“发货／签收”可作为必须区分的反例。每组用同一账号、版本、问题条件对照原词与别称，在自动选库及指定库两个入口记录首个偏离。不要为每个词对编写路由分支，也不要把相似度高当作业务等价的证明。
2. 在共享查询理解中保留原问，把可用的等价表达作为辅助检索词。显式等价关系要有业务域、依据及适用范围；选库与库内检索使用同一个解释。遇到未登记的说法，仍以原问走已有语义检索，可从批准画像或命中文档取得候选用词；新词只能帮助找证据。多义且上下文不足时保留不同解释，不新增全局替换。用户输入的标识符、数值、单位、边界、时间、否定和动作不随术语扩展而改变。
3. 在已授权且版本固定的知识库内合并原问与扩展表达的候选，用原问重排、核验。先复用现有检索预算；证据不足且出现新的有依据用词时才有界补查。候选按原切片身份去重，保留原文件、页码或条款引用。失败时区分库不可用、未召回相关内容、已召回但证据不足，使用已有管理诊断入口查看各阶段 ID。
4. 类级验收包括等价表达、上下位词、相关非同义词、跨域同名简称、未登记叫法、条件或诉求改变、越权资源七类。等价问法比对证据和结论；反例检查错答、无谓追问和越权；已有正式用语的正确回答也要回归。在两个业务域的真实聊天入口通过并能定位失败切片之后，再据实判断是否扩大覆盖。

**案例依据。** 请求 `79a41b03-09e0-4c56-815b-43a45fcc6400` 进入企业知识问答，最终记录 `KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY`。检查时，`policy-v2` 生效索引的《考勤4.png》第 1 页包含 6.4 年休假规定；字面查“年假”命中 0 个切片，“年休假”命中 4 个。历史记录缺少完整的逐切片轨迹，只能将术语差异列为排查线索，不能据此断定该次拒答的唯一原因。

**已接线的范围。** 本地词表见 [business_terms.json](../../apps/api/app/domain/retrieval/business_terms.json)。以库 ID 指定适用范围，`equivalents` 每组是已确认等价的表达，`distinct` 排除容易被误拆的完整术语。新增关系需核对业务依据并测试正反例。发布或撤回词表后重启 API；无需重建向量。词面选库复用同一词表；冻结画像的语义排序沿用原合同。受治理的混合检索在原问候选旁最多保留两个词面候选，继续走原范围、快照、重排、证据与核验路径。未知叫法使用原有检索。日志可按请求关联库版本、候选切片及核验输入，业务原文不写入新增日志。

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

<a id="context-history"></a>
## 2026-07-08 Multi-turn topic inheritance and deterministic table-answer fallback

> 适用性（2026-10-27 整理）：以下为当时旧链路的失败与处置。规则-only继承次日已有LLM补充，后续职责由[五层ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)、[QueryEnvelope](../api/query_envelope_v1.md)和[RoutePlan](../api/route_plan_v1.md)约束；[语义任务上下文报告](../reports/2026-10-15-semantic-task-context-integration.md)记录后续接线。不能据此恢复chat_service直写最终答案的旧做法，也不能把历史拼接当默认正确策略。

### Problem Solved
- A user-reported screenshot bug: a terse follow-up like "分别有哪些型号" (and what models, respectively) after a substantive turn about a specific company returned an empty or off-topic answer. The user recalled a prior "memory" fix and asked why it still broke.
- Root cause turned out to be three independent layers, not one: (1) `resolve_context` only inherited the prior turn's topic for four narrow patterns (verify/correction/continue/"X呢"); a subject-less follow-up fell through to a bare `new_question` branch that discarded context entirely; (2) even once the topic was re-attached, the table-fact evidence builder dropped the one field (`row_text`) that actually carried "牌号" (grade), so grade-enumeration questions were structurally unanswerable; (3) the LLM intermittently returned empty text or partial/wrong enumerations for table-heavy prompts regardless of (1)/(2).

### What Changed
- `resolver.py`: added `_is_subjectless_followup` — a two-pronged deterministic detector (leading continuation cue, or a bare interrogative/attribute opener) guarded by `_SUBJECT_PREDICATE_RE` so self-contained questions with their own subject+verb never get rewritten. On match, folds the prior substantive turn plus its company entity into `standalone_query`. Also hardened the existing "X呢" entity-substitution branch so a subject-less fragment ("分别有哪些牌号呢") can no longer be spliced in as a fake company name.
- `planner.py` (`_evidence_from_fact`): evidence text now prefers the fact's full `row_text` (prefixed with company) over the old `company+product_model+specification` assembly, which silently dropped any column not in that fixed triplet — including 牌号.
- `chat_service.py`: added `_wants_model_grade_enumeration` intent detection and `_model_grade_answer`, which builds a complete 型号→牌号 Markdown table directly from ALL retrieved table-fact evidence, bypassing the generator for this question class entirely. Compound "型号+牌号" questions skip decomposition (one table answers both halves instead of duplicating it).
- Separately wired a GLM-based question decomposer (`domain/context/decomposer.py`) for genuinely multi-topic turns, gated by a deterministic `looks_multi_question` pre-check so simple turns never pay for an LLM call.

### Why This Design
- 当时的设计判断（已被后续演进取代）：The architecture deliberately replaced V1's free-text LLM query rewriting with a deterministic `ContextResolution` — so topic inheritance had to stay regex/rule-based, not become another LLM call.
- 当时的设计判断（“只会有益/无风险”不再适用）：Concatenating the prior turn into `standalone_query` (rather than trying to extract just the subject) was chosen because retrieval is keyword+vector: extra anchor terms only help recall, and it is parse-risk-free. 后续历史判定和语义上下文要求按当前任务选择历史，同时保留来源许可，不盲目拼接。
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

<a id="thinking-history"></a>
## 2026-07-09 Generation-layer reliability: LLM follow-up rewriter + disabling GLM thinking

> 适用性（2026-10-27 整理）：这里的5轮历史改写、超时、token参数和thinking结论只对应7月实现及试验。当前上下文以[QueryEnvelope](../api/query_envelope_v1.md)和[语义上下文证据](../reports/2026-10-15-semantic-task-context-integration.md)为准；thinking按精确型号/协议适配，[10月26日报告](../reports/model-addition-20261026/REPORT.md)已证实GLM-5.3需enabled/low。旧结果保留，不是跨型号禁用thinking或新调用的授权。

### Problem Solved
- Two chat-answer failures the deterministic layers couldn't reach: (1) follow-ups outside the regex vocabulary ("在建产能有多少" after a 日本东丽 turn) lost their topic and retrieved company-agnostic garbage; (2) grounded doc answers were truncated mid-sentence after ~35s (retrieval was correct, not refused, no error) — the visible answer just stopped.

### What Changed
- LLM query rewriter (`domain/context/rewriter.py`): a small model (glm-4-flash, 15s/256tok) folds the 5-round memory window into a standalone query, but ONLY for the residual "classified new_question + history exists" case. The deterministic ladder stays the fast path; guards before the LLM call are: raw query with a valid DB slot is never rewritten (must not mangle an order number), a self-contained subject+predicate query skips the LLM (it otherwise "polished" complete questions), and any failure degrades to the original resolution. Span attr `rewrite`(llm/rules/none) on chat.context.
- Disabled GLM thinking for answers (`infrastructure/llm/generator.py`): added `GLMConfig.thinking_type` + `_apply_thinking(body, type)` that sends `{"thinking":{"type":"disabled"}}`; wired through factory; set `thinking_type: disabled` + `max_tokens 1500→2048` on the glm config.

### Why This Design
- The architecture deliberately replaced V1's free-text LLM query rewriting with a deterministic `ContextResolution`; the user explicitly overrode that for the residual follow-up case ("rules don't generalize, land the LLM brain"). Keeping the LLM strictly downstream of the ladder + behind guards preserves the fast path and the DB-slot invariant while gaining generalization.
- 当时glm-5.1场景的原判断（非通用规则，后续限定见下句）：glm-5.1 is a *thinking* model: `reasoning_content` and `content` share the `max_tokens` budget, but our SSE delta parser only reads `content`. So hidden reasoning silently consumed the budget and truncated the answer. Grounded Q&A is "answer from evidence" — it does not need chain-of-thought — so disabling thinking is the correct, cheaper, faster choice rather than just raising max_tokens (which keeps the 35s think latency). 当前适用性：当次改善不能推导所有有据问答都不需要推理，或其它型号都接受disabled；后续协议适配见本条开头链接。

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

## 2026-07-13｜Business Workspace 分批交接：计划制定、业主纠偏重构、Batch 1-4 独立复核与精确提交

### 解决的问题
- 需要在不影响现有 Knowledge Workspace 的前提下新增 Business Workspace（数据查询/描述性分析/报表），团队采用"Codex 实现、Claude 复核提交"分工，必须有可执行、可验收、依赖有序的分批计划，且每批复核不能只信 Codex 自己的阶段报告。
- 计划制定时对生产数据源的初步审计得出"OR_ORDER 表没有数量/产品/区域字段"的误判，业主纠正后需要在不推翻已批准设计的前提下做最小、精确、全局一致的修订。

### 做了什么
- 只读审计 + 3 个并行 Explore 子代理交叉核实，产出 8 份计划文档（00 主计划 30 节 + 01-07 号 Batch 工单），每份工单末尾附可直接粘给 Codex 的执行提示词，冻结"Codex 完成后停止、Claude 独立复核后精确提交"的交接协议。
- 业主指出"数据实际存在，是应用访问链路未开放"后，把问题定义从"没有生产数据源"改写为 Database Analytics Readiness（访问限制八层清单），Batch 2 轨道 B 从"可执行 Adapter 骨架"改成"纯审计 + 纯契约"（`SalesSourceBinding`，无 DB driver import），删除可执行 `sales_adapter.py` 设计。
- 复核 Batch 1-4 时不采信阶段报告的"全绿"结论：3 个并行子代理分别核对每批 diff 是否越出工单允许清单、SSE/citation 等冻结契约是否被破坏；自己独立重跑全量 pytest / ruff / vue-tsc / eslint / vitest / build；对"33 个文件 ruff format 不过与本批无关"的说法，用 `git show HEAD:<path>` 逐个还原到提交前状态实测验证，而不是采信文字描述。
- `container.py`、`test_persistence_sqlite.py` 被本批和另一并发会话同时改动、内容纠缠：用 `git hash-object -w` 构造"HEAD + 只含本批那几行"的目标内容，`git update-index --cacheinfo` 直接把这个 blob 写入暂存区，全程不碰 working tree，把两条工作线精确分离后再提交。
- 复核中发现一处跨批次交互产生的死代码：Batch 3 给 `chat.py` 加的 `workspace_mode` 拦截比 Batch 1 写在 `chat_service.py` 内部的同类分支更早触发，导致后者对真实 API 不可达，只被两个直调测试维持；未当场顺手改，用 `spawn_task` 派发为独立后台任务。

### 为什么这样设计
- "Codex 实现、Claude 独立复核提交"要求复核方对"全绿"结论保持怀疑，只有能重新推导出证据的结论才可信；直接采信阶段报告等于放弃复核的意义。
- 用 git 底层命令而不是补丁或整文件 add：两文件的改动在同一处上下文里物理纠缠，补丁法依赖上下文匹配容易失败，重建目标 blob 再挂进索引不依赖这一点，且不改动 working tree，并发会话的工作不会丢失。
- 发现的死代码没有当场修——它牵涉判断"哪条分支才是权威实现"和改写另一批次已验收的测试，属于需要显式决策的架构问题，不是可以顺手带过的清理。

### 核心链路 / 关键文件
- `docs/plans/business-workspace/00_master_plan.md`：总纲，含 Owner Decision Matrix、Metric/Dimension Registry、Batch 依赖图。
- `docs/plans/business-workspace/02_sales_semantic_layer.md`：轨道 A（Canonical Sales Model + Smoke Dataset）与轨道 B（纯审计 + 纯契约）解耦设计。
- `apps/api/app/application/business_service.py`、`apps/api/app/domain/analytics/`：Business Capability Router、Analytics Planner、Governed Query Builder、Statistical Analyzer、Narrative Generator。
- `apps/api/app/application/chat_service.py` / `apps/api/app/api/chat.py`：workspace_mode 分发的两个入口，及复核中发现的分支覆盖关系。

### 验证证据
- 测试：独立重跑全量 `pytest -q` 通过（与 Codex 自报的 481 passed, 8 skipped 一致）；`ruff check` 全绿；前端 `vue-tsc`/`eslint`/`vitest`（18 files/58 tests）/`build` 全部独立重跑通过。
- Gate：并行子代理逐条核实 SQL 注入防护（复用 `catalog.py._validate_catalog_sql` 而非重写）、Decimal 全程无 float 参与运算、narrative 数字篡改回退纯模板、权限差异化 + denied audit 记录。
- 提交：`5c85320`，72 文件 8756 行新增，精确排除约 15 个并发会话文件，`git status` 复核确认并发文件未被污染。

### 我必须理解的技术点
- 复核 AI 生成代码时，"阶段报告说 X"和"X 为真"是两件事，尤其是"这个 Gate 例外与本批无关"这类免责声明，必须用可复现的命令验证，不能只读文字。
- `git hash-object -w` + `git update-index --cacheinfo` 可以在不碰 working tree、不依赖 `git apply` 上下文匹配的情况下把"目标提交内容"和"当前工作区内容"完全解耦——处理"同一文件被两条不相关工作线同时改动"比补丁更可靠。
- 跨批次的死代码不一定在单批复核时能发现——分支覆盖关系是批次之间的交互效应，必须在全部批次都到位后再检查一次组合后的控制流，不能假设"每批各自测试通过"就等于"组合起来行为正确"。

### 当前边界与风险
- Batch 5（Report Service）疑似已经开工（工作区出现 `domain/reporting/`、`test_period_resolver.py` 等文件），但还没有正式工单确认和阶段报告，尚未复核。
- 工作区里另有一套完全不同命名的"business.*"对话侧组件（挂在 `/dialogue` 而不是 `/business` 路由），来源不明，与已提交的 Batch 1-4 方案是否冲突还未查清。
- 死代码清理任务已派发但结果未验证。

### 60 秒面试表达
> 我们采用"Codex 实现、Claude 独立复核提交"的分工：Codex 按工单交付四个批次并写阶段报告，我不直接采信"全绿"结论，而是用三个并行子代理逐条核对 diff 边界和冻结契约，自己独立重跑全部测试和 lint。复核中发现两个文件被这一批和另一个并发会话同时改动、内容纠缠，我用 git 底层的 hash-object/update-index 手工构造出"只含本批改动"的 blob 直接写入暂存区，不触碰工作区，把两条工作线精确分离后再提交。还发现一个只有在全部四批叠加后才会暴露的死代码——后面批次加的更早拦截让前面批次写的分支变成不可达，这种跨批次交互的问题是分批复核最容易漏掉的一类，需要在收尾时单独走一遍组合后的控制流。
## 2026-07-14—报告快照与对话查询规划

### 解决的问题
- 报告生成需要可复核、可持久化的结果边界；对话中的“第一个问题是什么”“刚才问了什么”等元问题会因只保留最近五轮而失效。

### 做了什么
- 交付 `ReportService`：以 `ReportSnapshot`、内容哈希和 SQLite 表保存不可变报告，周期解析和模板注册与分析执行分离。
- 交付 `ConversationQueryAgent`：先执行订单号等确定性槽位护栏，再输出唯一 `QueryPlan`；`ConversationHistoryExecutor` 从全量 history 做纯 Python 定位，history recall 不调用路由、检索或回答模型。

### 为什么这样设计
- 报告以快照而不是重新计算的分析请求为导出/审计边界，避免后续数据或口径变化改写历史结果。
- 元问题的答案就在会话记录中，走 RAG 会引入无关证据和伪引用；而普通追问仍需要沿用已有 resolver/router，不能被元问题分支吞掉。

### 核心链路 / 关键文件
- `apps/api/app/application/report_service.py`：报告生成与快照服务。
- `apps/api/app/domain/reporting/`：周期、模板与快照契约。
- `apps/api/app/domain/context/{agent,query_plan,history_executor}.py`：约束式规划与历史定位。
- `apps/api/app/application/chat_service.py`：将 QueryPlan 接入既有 chat 执行链。

### 验证证据
- 报告服务提交 `89c5975`；对话规划提交 `375206b`。
- 对话规划阶段全量后端回归：`524 passed, 8 skipped`；真实服务元问题复测为零检索命中、空 citations。

### 我必须理解的技术点
- 单一 `effective_query` 必须是 slots、分类、router 和执行链的共同输入，不能让各层各自重写问题。
- 历史元问答与 RAG 的正确边界是“记录定位”而非“语义检索”。

### 当前边界与风险
- 服务端会话尚未成为 source of truth，`request.history` 仍由客户端提供；后续持久化需要引入稳定 turn ID。
- 真实 Oracle 数据源不可达不影响本次规划验证，但不构成生产数据源可用性的证明。

### 60 秒面试表达
> 我把报告能力设计为不可变快照，而不是每次导出重新跑分析；同时把多轮对话改造成受约束的 QueryPlan。订单号等确定性业务槽位始终优先，只有历史元问题才从全量会话做纯定位并跳过 RAG，因此既解决远距离回忆，又不会引入伪引用或改变普通问答的路由语义。

## 2026-07-15｜可信描述性分析与产品范围 RAG 证据主链

### 解决的问题

- 原 Business Workspace 更像固定问法验证页：时间表达、比较、动态图表、多轮、明细和导出没有形成统一的受治理链路。
- 产品知识可以被检索，但缺少销售产品与知识文档的可靠身份桥梁，存在跨产品串证据和把背景冒充原因的风险。

### 做了什么

- 用 48 条冻结问题和直接 SQL 真值定义受支持/澄清/拒绝边界，支持年、半年、季度、月、日期范围、同比、环比、趋势、Top N、明细和有限多轮。
- 规则优先；LLM 只输出封闭语义 JSON 候选，规则与候选统一经过注册表、权限、时间、预算和 SQL 校验。
- Decimal 确定性统计区分零值、缺失、空桶和无数据；`PresentationSpec` 根据结果形状选择一张主图和一个主表。
- 页面、明细和 Markdown/HTML/CSV/XLSX 统一读取包含计划、来源版本、口径、trace 和 hash 的不可变快照。
- 增加版本化产品身份与产品知识注册表；只允许 enabled 的精确绑定，每次最多检索一次，并在向量评分前限定 `kb_id + product_master_id + active`。
- 知识证据继续使用 `CitationItem`，独立展示并固定声明“不构成因果证明”；无绑定、无证据或异常只降级 T0。

### 为什么这样设计

- “可自由提问”必须限定在已批准指标、维度和时间组合内；通用 NL2SQL 会绕过业务口径、权限和资源边界。
- 图表可靠性来自少量确定性模板，而不是让 LLM 临时设计页面或由前端重新计算业务数字。
- 产品 RAG 的关键不是多检索，而是先确认身份、范围和文档状态；只有精确范围检索才能让引用可审计。
- 快照必须同时冻结数据事实和知识证据，否则旧报告会随数据库或知识库变化而失去可解释性。

### 核心链路 / 关键文件

- `apps/api/app/domain/analytics/{planner,time_model,statistical,presentation,conversation_context}.py`：受治理计划、统计、展示和有限多轮。
- `apps/api/app/application/business_service.py`：确定性分析与增强编排。
- `apps/api/app/domain/analytics/{product_identity,product_knowledge_binding,enrichment}.py`：产品绑定和 T1 证据。
- `apps/api/app/domain/retrieval/{planner,metadata}.py`：检索前范围过滤。
- `apps/api/app/domain/reporting/snapshot.py`：不可变事实/证据快照。
- `apps/web/src/components/business/AnalysisMessageCard.vue`：组合展示，不二次计算事实。

### 验证证据

- 冻结计划 48/48；年度、月/季趋势、同比、环比和无数据事实与 LF_CESHI 只读 SQL 对拍。
- 第一阶段：后端 `624 passed, 8 skipped`；前端 `26 files / 93 tests`；LF 8 问探针全部通过。
- 第二阶段：后端 `634 passed, 8 skipped`；前端 `26 files / 94 tests`；产品范围、跨产品隔离、T0 降级和清空向量后的旧快照回放全部通过。
- 完整 Business Workspace smoke 的黄金问题、报告、四种导出和 enrichment 五步 PASS。

### 我必须理解的技术点

- LLM 候选不是可执行计划；只有服务端重新校验并绑定版本/权限后的计划才可执行。
- 平均订单金额必须是 `SUM / COUNT(DISTINCT)`；金额和变化率不能由前端浮点二次计算。
- T0 数据事实、T1 知识背景和未来 T2/T3/T4 必须是可选、分区、可降级的累积章节。
- 引用正确性依赖产品身份、知识库、有效状态和快照版本四个边界同时成立。

### 当前边界与风险

- LF_CESHI 产品和区域字段为空，客户/渠道语义未确认；当前不能声称真实产品分析已完成。
- enrichment 默认关闭，启用前还需要真实产品主数据、文档元数据、角色密级矩阵和引用题库。
- 生产 Oracle/MySQL、真实并发 SLA 和三名目标用户盲测未完成。

### 60 秒面试表达

> 我把固定问法式销售分析改造成受治理的对话分析：先用冻结题库和直接 SQL 真值约束语义，再由规则优先、受限 JSON LLM 兜底生成计划，所有数值用 Decimal 和受控 SQL 计算，展示层只从少量稳定模板中选择一张主图。随后在同一结果和快照上叠加产品范围 RAG：产品必须经过精确主数据绑定，检索在评分前限定知识库、产品和有效状态，知识背景与数据事实严格分区，失败只降级 T0。页面、明细、报告和导出都读取同一不可变快照，因此数据或知识库变化不会改写旧报告。

## 2026-07-15｜数据库身份系统与统一双引擎对话路由

### 解决的问题

- 浏览器依赖 API Key，缺少真实人员、角色、会话撤销和管理员人员管理；前端同时存在 RAG 与经营分析两个问答入口，用户必须自己判断引擎。

### 做了什么

- 新增 `users / auth_sessions / user_preferences / user_activity_log`，使用 scrypt 密码哈希和只保存 SHA-256 token digest 的服务端会话。
- 登录使用 HttpOnly、SameSite=Lax Cookie；实现失败锁定、改密/重置/停用撤销会话、软删除、最后管理员和禁止自停用保护。
- 实现管理员人员 CRUD、个人资料、会话管理、默认知识库/分页/流式偏好和账户活动记录；前端不存密码或 session token。
- 新增顶层路由：显式偏好 > 强规则 > 一次受约束 LLM > 澄清，标签固定为 knowledge/analytics/hybrid/clarify。
- 单引擎继续走既有 RAG Chat 或 Analytics API；Hybrid 使用“确定性分析 → 产品绑定 → 知识证据”的固定 DAG。
- 用 `workspace_trace_id` 关联路由、Query Log、Audit 和 Span；只记录结构化标签和耗时，不记录思维链或敏感正文。
- `/dialogue` 成为统一入口，并提供“自动/经营数据/企业知识”与后端知识库单选范围。

### 为什么这样设计

- 身份数据与客户业务数据库解耦，才能先在 SQLite 验证、以后通过同一 SQLAlchemy/Alembic 契约切换 MySQL。
- 顶层路由只决定能力，不复制两个引擎的内部规划；这样统一入口不会降低单引擎质量，也避免自由 Agent 绕过治理。
- 强规则覆盖高确定性业务信号，LLM 只处理歧义且输出封闭候选，兼顾速度、安全与未来路由数据飞轮。

### 核心链路 / 关键文件

- `apps/api/app/domain/identity/`、`application/identity_service.py`、`infrastructure/persistence/identity_store.py`：身份与会话主链。
- `apps/api/app/api/{auth,identity}.py`、`alembic/versions/20260715_0007` 至 `0010`：API 与数据库演进。
- `apps/api/app/domain/workspace/intent_router.py`、`application/workspace_routing_service.py`：顶层决策和 Trace。
- `apps/api/app/api/workspace_routing.py`、`packages/shared-types/src/workspace-routing.ts`：前后端契约。
- `apps/web/src/{stores/dialogue.ts,views/DialogueView.vue,components/dialogue/DialogueComposer.vue}`：统一入口和知识范围。

### 验证证据

- 顶层路由、fallback、trace 与 API 目标测试 20 项通过；强规则 10,000 次平均 0.0031 ms、P95 0.0034 ms。
- 路由检查点前端 `30 files / 102 tests`，typecheck 和 build 通过；最终前端回归记录 109 tests passed。
- 身份模块最终定向回归 `41 passed`；真实 SQLite 升级到 Alembic `0010`，完整性检查为 `ok`，登录探测从 500 恢复为 401。

### 我必须理解的技术点

- `create_all()` 不会升级已有表；身份模型、Alembic head 和真实部署库版本必须一起发布和检查。
- 路由日志需要支持纠错数据飞轮，但日志不是思维链仓库；应保存标签、原因、版本、置信度、耗时和人工修正。
- 用户明确选择知识库时必须原样传递 `kb_id`；“不绑定”不能被静默替换为硬编码默认库。

### 当前边界与风险

- 2026-07-15 末未重新跑最终合并态后端全量，只完成身份定向测试、迁移检查和接口探针。
- 正确管理员密码的浏览器登录仍需业主确认；截图中暴露的密码应轮换。
- 行级权限、多租户和正式 MySQL 身份库仍属于上线前批次。

### 60 秒面试表达

> 我把 API Key 演示登录升级为数据库身份系统：密码使用 scrypt，浏览器只拿 HttpOnly Cookie，数据库只保存 token digest，并实现锁定、会话撤销、最后管理员保护、人员管理和账户审计。同时把 RAG 与经营分析统一到一个对话入口，顶层采用显式偏好、强规则、一次受约束 LLM、最终澄清的决策链；两个引擎内部保持不变，混合问题只走固定 DAG。所有决策通过 trace ID 关联查询和审计，既保留单引擎质量，又为后续路由数据飞轮提供可治理样本。

## 2026-07-16｜冻结报告统一渲染模型与安全 HTML 预览

### 解决的问题

- 报告 Preview 和各导出格式直接理解 `ReportSnapshot`/JSON 结构，导致布局、业务语义和格式实现耦合；HTML 仍是调试型 JSON 展开，无法形成正式、可追溯且安全的企业报告。
- 报告接口曾依赖客户端角色/创建者字段，无法可靠隔离同角色不同用户；Artifact 也缺少模板、渲染输入和最终字节的完整追溯。

### 做了什么

- 建立纯构建链 `ReportSnapshot -> ReportRenderModel -> PreviewModel / HtmlReportRenderer`；Builder/Renderer 不访问 SQL、Analytics Executor、LLM 或 RAG，也不修改 Snapshot。
- 用服务端 `IdentityPrincipal` 和 `ReportAccessPolicy` 统一保护任务、详情、预览、导出和下载；同角色不同用户隔离，管理员可审计访问。
- 增加 Snapshot/Render Input/Artifact 三层 Hash 和 Alembic 0011 provenance 字段，下载时校验最终文件完整性。
- 固定 `sales_analysis_v1` 白名单模板，使用 Jinja 自动转义、StrictUndefined、离线 CSS、SVG/PNG、严格 CSP 和 sandbox iframe；图表失败降级冻结表。
- 前端分析卡片复用同一冻结报告提供正式 HTML 预览和导出入口，明细预览硬限制 20 行。

### 为什么这样设计

- Snapshot 负责不可变事实，RenderModel 负责稳定业务展示语义，Renderer 只负责格式；这样未来增加正式 XLSX/PDF 时不需要重新解释数据库和分析计划。
- 权限必须依据服务端身份，Hash 必须分层，否则“事实未变”“模板未变”“文件未损坏”三种不同结论无法被独立证明。
- HTML 安全需要模板转义、资源策略、SVG 清洗和浏览器隔离同时存在，任一单点都不能代替完整防线。

### 核心链路 / 关键文件

- `apps/api/app/application/report_render_model_builder.py`：从冻结快照构建统一渲染语义。
- `apps/api/app/domain/reporting/render_model.py`：KPI、图表、表格、明细和 lineage 契约。
- `apps/api/app/application/report_access_policy.py`：稳定用户归属策略。
- `apps/api/app/infrastructure/reporting/{template_loader,chart_renderer,html_renderer}.py`：受控模板、静态图表和正式 HTML。
- `apps/api/app/api/reports.py`：安全 Preview、Export、Download 与 Audit/Outbox。
- `apps/web/src/components/business/ReportPreviewDrawer.vue`：sandbox HTML 预览。

### 验证证据

- R1 专项 30 passed；R2 HTML 专项 8 passed；报告域回归 31 passed。
- 后端全量 721 passed / 8 skipped；Ruff lint 全绿；前端 36 files / 118 tests、typecheck、build 全绿。
- Owner 访问 Preview/Export/Download 为 200；同角色其他用户为 403；25 行快照只预览前 20 行；HTML Artifact 下载字节与落盘内容一致。
- Wheel 确认包含模板/CSS；恶意 Narrative/SVG 仅作为转义文本或被拒绝，不形成脚本或外部资源节点。

### 我必须理解的技术点

- 三层 Hash 的输入和证明对象不同，模板升级不能改变 Snapshot Hash。
- Decimal 业务值在模型/API 中保持字符串；图表显示副本转 float 不能写回事实模型。
- iframe `sandbox=""`、CSP、SVG 清洗和 Jinja escape 分别防不同攻击面。

### 当前边界与风险

- 正式业务 XLSX 属于 R3，PDF/Playwright/Chromium 尚未实现。
- Linux 私有化镜像需要显式提供批准中文字体；HTML 明细预览目前上限为 20 行。
- 全仓仍有 29 个历史 Ruff format 基线文件和 195 条非 R2 ESLint warning，未混入本批处理。

### 60 秒面试表达

> 我把报告导出从“每种格式直接展开 Snapshot JSON”重构成三层：不可变 Snapshot 保存事实，统一 RenderModel 固化 KPI、图表、表格和 lineage，Renderer 只做 HTML/XLSX 等格式适配。报告权限统一改用服务端用户身份，同角色不同用户隔离；同时引入 Snapshot、Render Input、Artifact 三层 Hash。HTML 采用白名单 Jinja 模板、自动转义、离线 SVG/PNG、严格 CSP 和 sandbox iframe，Renderer 不查数据库、不调用 LLM，失败只降级冻结表。最终专项和全量回归通过，Preview 与下载 Artifact 可逐字节追溯。

## 2026-07-16｜统一对话实时处理链与证据冲突回流

### 解决的问题

- RAG 与经营分析虽然已有统一入口和顶层路由，但消息、处理阶段、引用抽屉和耗时没有形成同一条实时链，用户无法判断系统真正执行到哪一步。
- Retriever 已命中文档时，模型仍可能回答“未在知识库中找到”；旧治理规则既会把错误答案展示给用户，也不会将这种证据冲突识别为 Bad Case。

### 做了什么

- 将知识路径现有 SSE 事件和经营分析结构化状态写入消息级 Trace Snapshot；处理胶囊在执行中即可打开抽屉，阶段、耗时、路由、命中和引用随真实事件同步。
- 将查询方式、知识库和流式输出放入左侧会话设置；对话消息改为同列上下布局，引用只在点击胶囊后打开抽屉，并移除普通用户的原始响应入口。
- 首页接入真实 `/api/admin/overview`，Trace/Bad Case 列表按最新优先展示；Trace 工作台使用固定 8 卡片滚动视口。
- 增加确定性 Evidence/Answer 冲突检测：模型错误否认时回退 extractive answer，Query Log 写 `EVIDENCE_ANSWER_CONTRADICTION`，并自动捕获为 Pending Bad Case 等待人工复核。

### 为什么这样设计

- 处理进度只能来自已有 SSE/结构化状态，不能用定时器伪造后端步骤；Trace 必须绑定到具体消息，才能在完成后继续审计。
- Prompt 约束不能保证模型服从，证据边界还需要输出后的确定性校验；但自动发现的 bad case 只能进入 pending，不能越过人工审核污染训练集。
- 冲突路径在输出前缓冲，是用少量流式体验换取“不向用户展示与证据直接矛盾的答案”的安全取舍。

### 核心链路 / 关键文件

- `apps/api/app/application/answer_service.py`：回答证据冲突检测与 extractive fallback。
- `apps/api/app/application/chat_service.py`：reason code、Query Log 和 Pending Bad Case 捕获。
- `apps/api/app/api/observability.py`：最新优先 Query Log 与冲突候选原因。
- `apps/web/src/stores/dialogue.ts`：统一消息、SSE、业务状态和 Trace Snapshot。
- `apps/web/src/views/DialogueView.vue`、`ChatEvidencePanel.vue`：对话布局和实时 Evidence/Trace 抽屉。
- `apps/web/src/views/HomeView.vue`、`TracesPage.vue`：真实运行数据和诊断工作台。

### 验证证据

- `test_answer_service_replaces_false_no_answer_when_evidence_exists` 验证有 Evidence 时不再展示错误“未找到”。
- `test_evidence_answer_conflict_is_auto_captured_as_pending_review` 验证原因码和 Pending Bad Case。
- 新增 BusinessMessageRenderer、Dialogue Store/View、Composer、Workspace Settings、Evidence Panel 和 MessageBubble 测试；前端全量 118 tests 通过。
- 后端全量 721 passed / 8 skipped，前端 typecheck 与生产构建通过。

### 我必须理解的技术点

- citations 存在不等于答案与证据一致；Evidence、Answer 和治理标签需要分别检查。
- Trace 日志保存决策标签、阶段和耗时，不保存模型思维链。
- 自动 Bad Case 发现与训练数据晋升必须分离，pending 状态是人工治理边界。

### 当前边界与风险

- 当前冲突检测只覆盖确定性“有证据却否认存在”的表达，不是通用事实核验器。
- 首页真实数据依赖 Overview API；接口失败时只提供可见降级，不代表真实业务指标为零。
- 顶层路由到下游 Query Log 的跨链追踪已加入 `workspace_trace_id`，仍需用真实多引擎问题持续验证关联完整性。

### 60 秒面试表达

> 我把两个引擎的统一入口补成了真正可诊断的对话链：RAG 继续使用冻结 SSE，经营分析使用结构化状态，前端把它们统一绑定到每条助手消息的 Trace Snapshot，用户在处理中就能看到真实阶段和耗时，完成后仍可通过引用抽屉复核。更关键的是，我处理了一个跨层可靠性缺陷——检索明明有证据，模型却说没找到。系统现在会确定性识别这种冲突、回退到证据提取答案、写入 Query Log 原因码，并自动送入 Pending Bad Case，而不是直接污染训练集。

## 2026-07-17｜正式报表的多格式渲染与发布完整性

### 解决的问题

- XLSX 仍按 JSON 路径展开，业务阅读体验与 HTML Preview 脱节；PDF 还没有受控渲染、异步状态、文件完整性和部署健康链路。
- “文件生成成功”容易被误当成“可以发布”：标签、CI、后续修复提交之间若不对齐，发布版本的真实边界会被掩盖。

### 做了什么

- R3 将正式业务 XLSX 改为只消费冻结的 `ReportRenderModel`，把业务摘要、图表、冻结明细与追溯信息按固定结构渲染；不重新解释快照 JSON，更不重新查数据。
- R4 固定 PDF 管线为 `ReportSnapshot -> ReportRenderModel -> Jinja HTML/CSS -> Playwright Chromium -> 校验 -> SHA-256 -> 原子移动`，并以 feature flag、资源阻断、临时目录、文件校验和限额守住边界。
- Artifact 使用 SQLite 状态与幂等键，覆盖 `queued/running/ready/failed/denied`、重试、文件 SHA、所有权检查和 Audit/Outbox；PDF 失败不影响 HTML/XLSX。
- 形成真实 Chromium smoke：HTML/PDF/XLSX 的关键销售数值一致，PDF 中文标题和关键数字可提取。
- 发布准备提交创建 `v0.2.0`，但复盘时明确识别出标签早于后续 E2E/格式修复提交，不能把“标签存在”误作“修复已属于该发布”。

### 为什么这样设计

- 冻结事实、展示语义和文件格式必须分层，才能保证同一报告在页面、XLSX、PDF 间一致，同时让模板升级不改写历史事实。
- 异步导出是用户可见状态机，不是单个 HTTP 请求；幂等与哈希保证重试不重复生成、损坏文件不被静默复用。
- 发布标签是精确的 Git 指针。CI 修复发生在标签之后时，必须重跑并确认版本策略，不能用“main 后来修好了”替代对标签本身的验证。

### 验证证据

- R4 后端全量 `742 passed / 8 skipped`；R4 前端 `36 files / 119 tests`、类型检查和生产构建通过；真实 Chromium health 和跨格式 smoke 通过。
- R3 的 WPS 人工打开仍待具备客户端的环境补证；全仓历史 Ruff/ESLint 基线问题未混入功能改动。

### 我必须理解的技术点

- `snapshot_content_hash`、`render_input_hash`、`artifact_sha256` 分别覆盖事实、渲染输入与最终字节，任何一个失败都应定位到不同层，而非笼统叫“导出失败”。
- `BackgroundTasks + SQLite` 适合当前单进程范围；强杀后的运行中任务不能假装自动恢复，必须保留状态并允许受控重试。
- 私有化 PDF 交付还依赖浏览器二进制与中文字体；本机 Windows 成功不能证明 Linux 镜像成功。

## 2026-07-18｜RAGFlow 式会话动作的渐进兼容

### 解决的问题

- “你答得准确吗”“答案不全”“还记得我刚刚问的什么吗”并非普通知识问题；继续增加句式正则会让记忆、核验、纠错和重新检索互相混淆。

### 做了什么

- 保留现有会话历史、`ConversationContextTool`、工作记忆、路由和 SSE，只在 `QueryPlan` 增加 `new/continue/recall/verify/correct/clarify` 封闭动作。
- 回忆动作只读服务器会话原文；核验/纠错强制重放上一条用户问题，不能使用模型自由改写的查询。
- 用户纠错只进入 Pending Bad Case；不会直接修改提示词、索引或训练集。
- 通过 `FF_V2_SHARED_CONTEXT_TOOL` 与 `FF_V2_CONVERSATION_MEMORY_ACTIONS` 双开关灰度和回退。

### 为什么这样设计

- “对话原文”“当前工作记忆”“知识库事实”“跨会话长期记忆”是不同数据层；历史回忆不应被伪装成 RAG 检索。
- LLM 只负责规则未命中时的封闭分类，最终查询、权限和记忆内容仍由确定性代码控制。

### 核心链路 / 关键文件

- `apps/api/app/domain/context/query_plan.py`：封闭 conversation action 契约。
- `apps/api/app/domain/context/{agent,resolver,rewriter}.py`：动作识别和历史查询绑定。
- `docs/decisions/2026-07-18-conversation-context-actions.md`：边界、回退和非目标。

### 验证证据

- 对话动作、QueryPlan、兼容性和 Chat API 测试进入当日全量后端回归；`test_chat_memory_compatibility.py` 通过。
- 全量后端为 `814 passed / 39 skipped / 1 failed`；CTX05 仍把核验问题判为 clarify，根因待确认，因此不能声明整体 Gate 全绿。

### 我必须理解的技术点

- 记忆动作识别和记忆存储是两个问题；本阶段只加动作，不新增跨会话记忆库。
- 核验上一答案不是让模型评价自己，而是重新执行上一条服务器历史问题，并比较受治理结果。

### 当前边界与风险

- 跨会话用户记忆、保留期、删除权、租户隔离和敏感信息治理尚未设计完成。
- CTX05 回归仍需确认中文 fixture/动作分类的真实根因。

### 60 秒面试表达

> 我没有为了“记住刚才说过什么”再建一套向量记忆，而是在既有 QueryPlan 中加入封闭会话动作。回忆直接读取服务器会话原文；核验和纠错重放上一条真实用户问题，LLM 只能在规则未命中时做结构化分类，不能决定查询、权限或记忆内容。纠错只进入待审核 Bad Case，并由双 feature flag 灰度，所以既获得 RAGFlow 式的分层上下文，又不推翻现有 RAG/SSE 架构。

## 2026-07-18｜受治理分析从执行计划到 Verified Analysis Snapshot

### 解决的问题

- 已验证的分析计划仍缺少受预算约束的执行器、证据成熟度门禁、数值 Claim 回指和不可变交付对象；直接让工具结果进入回答会扩大权限、时效和幻觉风险。

### 做了什么

- `PlanExecutor` 按 DAG 依赖调度现有分析、业务查询和知识检索服务，所有结果进入统一 Envelope；失败、超时和预算耗尽显式化。
- `EvidenceAssembler` 检查来源版本、权限、实体、期间、时效和内容 Hash，不拼接不兼容事实。
- `EvidenceSufficiencyJudge` 与 `DeltaReplanner` 只补缺失 requirement；ClaimVerifier 要求每个数字精确回指证据。
- `VerifiedSnapshotBuilder` 冻结 verified claims、evidence refs 和受控 KPI/chart/table；Delivery 层和报告层只读 VAS。
- 报告任务没有 Verified Snapshot 时固定拒绝；`generate_from_verified_snapshot()` 不重新执行分析计划。

### 为什么这样设计

- 工具调用成功不等于证据充分，证据充分也不等于 Claim 已验证；每一层必须有独立可测试的拒绝边界。
- 最小增量计划减少重复查询和源库压力；VAS 让 inline、报告和导出共享同一份已验证事实。

### 核心链路 / 关键文件

- `apps/api/app/application/{plan_executor,agent_tools,evidence_assembler}.py`：执行和证据装配。
- `apps/api/app/domain/agent_run/`：计划、证据、充分性、Claim、VAS 和交付契约。
- `apps/api/app/application/{verified_snapshot_builder,delivery_planner,inline_presentation_builder,answer_composer}.py`：VAS-only 交付。
- `docs/reports/operating-analysis-agent/{03_execution_evidence_gate,04_judge_claim_snapshot_gate}.md`：门禁证据。

### 验证证据

- 03 Gate `32 passed`；04 Gate `37 passed`；两次 `git diff --check` 通过。
- 组件由 feature flag 保护且未接入 live chat，原 RAG/SSE/QueryLog 行为未切换。

### 我必须理解的技术点

- Evidence Bundle 必须携带实体、期间、权限和 `data_as_of`；只有内容相似度不够。
- Claim 的每一个数值都要指向 evidence item；因果措辞不能从描述性事实中自动升级。
- VAS 是已验证分析交付对象，`ReportSnapshot` 是报告冻结对象；二者可以投影，但不能通过重查数据补齐。

### 当前边界与风险

- Knowledge Evidence 暂无权威 `data_as_of`，当前会被 Evidence Assembler 排除。
- VAS ReportJob 暂存进程内；未增加 `verified_snapshot_id` migration 前不具备跨重启恢复能力。
- 03/04 尚未接入 live chat，也未连接客户生产库。

### 60 秒面试表达

> 我把分析 Agent 从“LLM 调工具”拆成受治理流水线：先验证 ExecutionPlan，再由预算控制的 DAG Executor 调用既有服务；工具结果经过权限、实体、期间、时效和版本校验组成 Evidence Bundle。Judge 只允许最小增量补证，ClaimVerifier 要求所有数字精确引用证据，最后冻结为带 Hash 的 VAS。对话、报告和导出只读 VAS，既避免重算漂移，也让每个拒绝点可审计、可回滚。

## 2026-07-18｜冻结快照驱动的管理层叙事报告

### 解决的问题

- 原正式报告更接近调试型数据面板，缺少“结果—变化—关注—证据—口径”的管理层阅读顺序；缺失维度容易留下空白页面，对话中也没有稳定的报告概要交付卡。

### 做了什么

- 将 `sales_analysis_v1` 升级为 2.1.0 动态模板：执行摘要、KPI、销售动量、可用维度、异常、待确认事项、明细、口径和 lineage 按冻结内容生成并重排页码。
- 页面、PDF 和对话报告卡只读取 `ReportSnapshot/ReportRenderModel`；不重新查库、计算 KPI 或补齐未授权字段。
- 新增 `ReportInsightCard`，展示冻结版本、期间、数据截止、KPI、快照叙述、限制和按内容开放的后续问题入口。
- 正式报告只在用户显式生成冻结快照后出现；HTML/PDF 同源，完整明细仍由 XLSX 承载。

### 为什么这样设计

- 管理层先需要结论和边界，再决定是否下钻；报告模板应稳定，数据槽位和条件页应动态。
- AI 解释必须受快照和证据约束；“异常”不能升级成原因，“待确认事项”不能伪装成经营建议。

### 核心链路 / 关键文件

- `apps/api/app/infrastructure/reporting/html_renderer.py`：冻结模型到叙事页面视图。
- `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/{report.html.j2,report.css}`：正式管理层模板。
- `apps/web/src/components/business/{ReportInsightCard,AnalysisMessageCard,BusinessMessageRenderer}.vue`：对话报告交付。

### 验证证据

- 报告域 `47 passed`；无维度快照生成 3 个必要页，完整冻结样本生成标准 10 页。
- 前端目标测试 23 passed；全量 123 tests、typecheck 和 build 通过；相关 Ruff、ESLint 和 `git diff --check` 通过。

### 我必须理解的技术点

- “动态模板”是条件渲染已有数据，不是由模型临时发明页面或指标。
- HTML/PDF 可以共享视觉模板，但 XLSX 应继续保持业务 Sheet 和可筛选明细，而不是模拟 A4 页面。

### 当前边界与风险

- 最新 2.1.0 模板尚缺真实浏览器、PDF逐页、中文字体和 WPS XLSX 人工验收证据。
- 12 页扩展版只有在产品、客户、区域和数据质量索引均有可靠冻结数据时才应出现，不能为页数强行填充。

### 60 秒面试表达

> 我把报告从卡片堆叠改造成管理层叙事模板，但事实边界没有变：所有页面、PDF、XLSX 和对话摘要都只读冻结 Snapshot/RenderModel。模板根据实际 KPI、趋势、产品、客户、区域、异常和明细动态生成，不存在的维度直接跳页；异常只描述现象，后续关注只列证据和待业务确认。这样既有稳定版式，又避免为了填满十页而编造数据。

## 2026-07-20｜Query Routing QR-01～QR-08 可信主干

### 解决的问题

- 原产品的用户输入、客户端历史、旧 doc/db/hybrid/chat 路由和执行路径耦合，难以在客户数据库接入前证明身份可信、权限不扩张、记忆唯一和全链可审计。
- RAG、经营分析和报告如果继续分别扩展，会产生多条编排链、双记忆、重复引用映射和客户定制分叉。

### 做了什么

- 冻结 `Query Routing -> Execution -> Evidence -> Analysis` 四层主链和不可绕过控制面，客户差异只允许进入 Runtime Data Profile、来源绑定和 adapter。
- QR-01 冻结 QueryEnvelope/RoutePlan/Goal/Scope 合同；QR-02/03 建立 actor-owned 服务端会话、revision、幂等单写和短期记忆 Shadow/Primary 迁移。
- QR-04/05 建立安全 Trace lineage 与 AES-256-GCM Restricted Replay，普通 Trace 无载荷，受限读取强制能力、purpose 和持久审计。
- QR-06 将认证身份、owned session、release 和六类运行版本冻结为服务端 QueryEnvelope，再无损适配旧聊天链。
- QR-07/08 建立客户无关 Goal Registry、纯 RoutePlanValidator、LLM 多 Goal 候选、确定性槽位冲突处理和请求级 AuthorizedScopeGrant。
- 所有新增能力按统一配置标准落入 typed 默认关闭字段、根 `.env` 中文注释、example 安全默认、YAML 镜像、真实运行边界和启停回归。

### 为什么这样设计

- 靠近 query 的位置需要 LLM 理解非固定表达，但模型只能产候选；订单号、时间、实体、注册表和授权交集必须由确定性代码控制。
- 记忆只在 Query Routing 读取一次，避免 Retrieval/Analysis 看到不同上下文；QueryEnvelope 固定信任和版本，RoutePlan 固定目标，ExecutionPlan 才固定工具和 DAG。
- 普通 Trace 与 Replay 分层，既能日常定位阶段/原因，又不把 query、历史或客户数据行写入低门槛日志。
- 新主干先作为可调用内部边界，后续先 Shadow 再切流，确保关闭 flag 后现有 RAG、业务查询、引用、日志和 SSE 原样可用。

### 核心链路 / 关键文件

- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`：四层职责、RAGFlow 能力取舍和客户 adapter 原则。
- `apps/api/app/domain/query_routing/query_envelope.py`：服务端可信输入合同。
- `apps/api/app/domain/query_routing/route_plan.py`：Goal/Scope/disposition 输出合同。
- `apps/api/app/application/server_memory_service.py`：顶层短期记忆 Shadow/Primary 和服务端单写。
- `apps/api/app/domain/observability/lineage.py`：无敏感载荷的有序 Trace。
- `apps/api/app/domain/observability/replay.py`：受限 Replay 投影、schema 和读取合同。
- `apps/api/app/application/goal_routing_service.py`：LLM 候选到受治理 Goal/Scope 的内部边界。
- `apps/api/app/application/authorized_scope_service.py`：角色、Goal、来源、实体、资源与行列策略交集。
- `apps/api/app/domain/query_routing/scope_grant.py`：不可变、可哈希、重试不可扩张的授权快照。

### 验证证据

- 测试：后端全量 `975 passed, 39 skipped`；前端 38 个文件、`125 passed`；QR-08 收尾专项 `45 passed`。
- Gate：QR-07 已由 owner 进入 QR-08 的决定确认；QR-08 自动化和文档收尾完成，等待 owner 对角色/来源/partial/denied 的人工 Gate。
- 接口 / 页面 / 重启验证：前端生产构建通过；未连接客户生产库，未切换 RoutePlan 主路径；两个 QR-08 开关写入本地 `.env=true`，修改后仍需重启 API 生效。

### 我必须理解的技术点

- `requested_resources` 不是授权；只有服务端 Grant 能进入后续执行控制面。
- LLM Goal dependency 是业务语义依赖，不是工具顺序；single/composite DAG 仍只归 Execution。
- Grant 的 identity/version/requested goals 不可变，授权集合、outcome 和 expiry 在重试中只能保持或收窄。
- candidate 明文不进普通 Trace；Replay v3 的 candidate 权限与 query/history/Envelope 权限彼此独立。
- Container 中存在服务不等于已切主路径，必须区分“内部可调用”“Shadow”“Primary”。

### 当前边界与风险

- QR-09 PendingRouteState、QR-10 Shadow、QR-11 主路径和 QR-12 客户冻结门尚未实施。
- 当前仅 Smoke 来源；`customer_sales_prod` 为 draft，实体注册表为空，真实客户字段/策略/adapter 未确认。
- 工作树包含大量未提交改动；正式合并前必须按合同、记忆、观测、入口、Goal/Scope 分批审查。

### 60 秒面试表达

> 我们没有直接重写现有 RAG，而是先建立一条可回滚的可信 Query Routing 主干。客户端请求先被转成服务端 QueryEnvelope，身份、会话 revision、release 和数据 profile 都不可伪造；短期记忆只读一次。LLM 只生成多 Goal 候选，订单号、时间和实体由确定性 resolver 覆盖冲突，再通过 Goal Registry 与角色、来源、实体、行列策略取交集生成不可扩张的 ScopeGrant。普通 Trace 只存 hash/ref/reason，敏感候选进入先授权投影再 AES-GCM 加密的 Replay。新服务先内部验证、再 Shadow、最后 Gate 切流，所以客户适配只换 adapter，不需要复制主干，也不会破坏现有 RAG、引用和 SSE。

## 2026-07-21｜Query Routing QR-09～QR-12：从受控澄清到可回滚切流

### 解决的问题

- QR-01～QR-08 已能生成可信 Envelope、Goal 和 ScopeGrant，但缺少跨轮澄清状态、对旧 Router 的真实比较、到现有 Execution 的受控切换以及客户试点前冻结门。
- 如果直接用新 RoutePlan 替换旧路由，一旦模型失败、复合 Goal 无法无损表达或授权过期，就可能静默回退到未授权旧执行。

### 做了什么

- QR-09 建立 actor/session 隔离、有 TTL/次数上限的 PendingRouteState；token 只存 hash，continuation 生成新 revision 并重新校验 Grant。
- QR-10 建立 RoutePlan Shadow 和安全 comparison，仅记录 Goal/scope/reason/latency/hash/ref，不保存 query、history、SQL 或客户行。
- QR-11 通过 `LegacyExecutionIntentAdapter` 把已验证 Goal 无损映射到现有 `doc/db/hybrid/chat/business` 执行接缝；无法无损表达、非 proceed 或 Grant 不匹配全部 fail closed。
- QR-12 建立冻结 route eval、离线 pilot gate、配置/中文注释审计、试点清单和反向回滚顺序。
- 三个运行开关 `FF_V2_PENDING_ROUTE_STATE`、`FF_V2_ROUTE_PLAN_SHADOW`、`FF_V2_ROUTE_PLAN_V1` 均有本地 true、example false、YAML 镜像和真实启停边界。

### 为什么这样设计

- 澄清状态是路由计划的受治理 continuation，不是无界聊天记忆；每轮都必须保持 lineage 并重新确认权限没有扩大。
- Shadow 先证明新旧差异和性能，再由 owner 签阈值；没有连续实际样本时，自动门禁必须返回 INCOMPLETE。
- 主切换只替换 Query Routing 到 Execution 的 typed seam，不重写成熟 RAG/DB/analytics 工具，缩小回归面并保留一步回滚。
- 主 RoutePlan 构建失败不能静默执行旧路径，否则 fail closed 的授权边界会被旧 Router 绕过。

### 核心链路 / 关键文件

- `apps/api/app/infrastructure/persistence/sqlite_pending_route_store.py`：Pending 安全状态与 actor/session 隔离。
- `apps/api/app/application/route_clarification_service.py`：最多两轮澄清、resume/new-query 决策和 revision lineage。
- `apps/api/app/application/route_plan_shadow_compare.py`：安全的新旧路由比较记录。
- `apps/api/app/application/legacy_execution_intent_adapter.py`：RoutePlan 到旧执行意图的无损映射。
- `scripts/smoke/query_routing_pilot_gate.py`：不接客户连接器的离线配置、产物和 comparison 门禁。
- `docs/migration/query_routing_pilot_checklist.md`：Owner Gate、Shadow/性能门和回滚检查表。

### 验证证据

- 测试：Pending、clarification resume、Shadow、cutover、rollback、冻结 eval 和 pilot gate 定向测试通过。
- Gate：24 个配置键镜像、6 个根 `.env` QR 主开关、中文注释和必要产物 PASS；无实际 comparison，因此自动门禁为 INCOMPLETE、Owner Gate 为 PENDING。
- 接口 / 页面 / 重启验证：SQLite 持久化并创建真实 session 后，session message 返回 201、chat 返回 200；未连接客户数据库。

### 我必须理解的技术点

- Shadow on/main off：旧 Router 权威；main on：有效 RoutePlan 权威；release manifest 只固定 provenance，不会启动服务或创建会话。
- Pending continuation 必须重新授权，旧 GrantRef 只是引用，不能作为永久权限。
- `clarify/reject` 的正确行为是工具零调用和兼容终止事件，不是“先查再说没条件”。
- rollback 只能恢复旧功能路径，不能关闭认证、行列策略、只读数据库、Evidence 验证、审计或 Trace。

### 当前边界与风险

- 缺少连续 RoutePlan Shadow 实际样本、owner 差异阈值、真实 LLM p50/p95 和完整反向回滚演练，不能批准客户试点。
- 当前本地开关依赖 SQLite、认证、active release 和注册表；修改 `.env` 后必须重启 API。

### 60 秒面试表达

> 我把新路由从“能生成计划”推进到“能安全切流”。澄清不是无限对话，而是 actor/session 隔离、有 TTL 和最多两轮的 PendingRouteState，每次续接都重新验 Grant。新 RoutePlan 先在 Shadow 中和旧 Router 比较，只写安全 hash/ref/reason；主切换时再通过 typed adapter 无损映射到成熟的 doc/db/hybrid/chat/business 执行链。任何非 proceed、授权不一致或无法无损复合都在工具前 fail closed。最后用冻结评测、配置审计和 pilot gate 阻止没有真实 Shadow 样本的版本进入客户试点，并保留一个开关恢复旧 Router。

## 2026-07-21｜受治理结构化数据交付与统一时间语义

> 时间规则适用性（2026-10-27 整理）：[已批准的10月26日最小增量](../decisions/2026-10-26-business-relative-time-reference-proposed.md)已替代普通自然语言业务问题使用source cutoff的规定；现在按可信QueryEnvelope接收时间与声明时区理解“去年/上月”。数据截止日仍用于覆盖与时效，离线显式参考日期和冻结快照不改。[原ADR](../decisions/2026-07-21-shared-relative-time-report-v1.md)已标明替代关系，[修复证据](../../logs/routing-flexibility-20261026/REPORT.md)单列版本/运行范围，不由本记忆宣布当前服务生效。

### 解决的问题

- 数据库查询虽然已有权限、限行和脱敏，但前端同时渲染临时原始表与最终证据表，字段是物理列名，结果一次性出现，用户无法获得稳定可读的业务交付。
- 显式日期、去年/前年/上个月等相对时间如果在分析和报告各解析一次，会产生周期漂移，也无法针对同一 source cutoff 重放。

### 做了什么

- 在 `apply_result_policy` 之后增加可选 Table Presentation，只消费已授权 `DbResultDTO`；Catalog 决定标题、中文字段、枚举替换和确定性格式。
- 前端选定唯一 answer-facing 表格，先渲染表壳，再按有界批次 reveal 已接收行；明确它不是数据库 cursor/network streaming。
- 建立显式任意日期区间、受治理相对时间和司机运单实体查询，不为示例日期或某个司机写特殊条件。
- Query Routing、描述性分析、追问和报表共同消费同一 `TimeRange`；报表冻结已验证分析及其 period，不再次解析 query 或重查另一周期。
- 新增 `FF_V2_TABLE_PRESENTATION_V1`、`FF_V2_DRIVER_WAYBILL_LOOKUP_V1`、`FF_V2_COMPACT_DATE_RANGE_V1`、`FF_V2_RELATIVE_TIME_V1`，支持独立回滚。

### 为什么这样设计

- 业务字段和枚举属于后端 Catalog 与数据治理，不能复制到前端或交给 LLM 猜，否则会发生语义漂移和脱敏旁路。
- 展示层只能删除/重命名/格式化已批准字段，不能增加列、行或数据源；缺少元数据时回到旧受治理表格。
- 7月21日原规则（普通自然语言入口已被上述批准增量替代）：相对时间必须绑定数据源 reference date，不能依赖客户端/服务器墙上时钟；这样同一 release/source cutoff 才可复现。
- 真流式游标需要新的事务、取消、背压和 SSE row-batch 合同，应与纯展示节奏分开治理。

### 核心链路 / 关键文件

- `apps/api/app/domain/db/table_presentation.py`：已授权结果到 answer-facing 表格的确定性投影。
- `apps/api/app/domain/generation/evidence_table.py`：Evidence 结果的结构化表格输出。
- `apps/api/app/domain/analytics/time_model.py`：显式与相对时间的单一确定性来源。
- `apps/api/app/domain/db/catalog.py`：字段、实体、格式与司机运单查询的受治理语义。
- `apps/web/src/components/DynamicResultTable.vue`：唯一表格渲染和有界渐进 reveal。
- `docs/decisions/2026-07-21-shared-relative-time-report-v1.md`：分析/报表共用 period 与快照边界。

### 验证证据

- 测试：table presentation、evidence/performance table、显式区间、relative time、driver waybill 和前端 DynamicResultTable 专项通过。
- Gate：本地开关为 true，typed/example 默认 false，YAML 镜像与中文用途/依赖/回滚说明已同步。
- 接口 / 页面 / 重启验证：实际订单查询只保留最终结构化表格；前端全量 39 文件、134 tests 与生产 build 通过。

### 我必须理解的技术点

- 先 policy、后 presentation；presentation 绝不能重新取数或还原已脱敏值。
- `TimeRange` 只解析周期，不选择指标、来源、字段或 SQL，也不能扩大 ScopeGrant。
- 报表复用的是 verified analysis snapshot，不是再次执行用户 query。
- 渐进 reveal 是兼容旧 TableEvent 的 UI 能力；真网络流式必须另立版本化合同。

### 当前边界与风险

- 客户字段中文名、枚举、财务日历和 metric binding 必须 owner 审核；当前公历规则不能代表客户会计周期。
- 结果规模扩大前仍需设计 row-batch SSE、取消、背压与游标生命周期。

### 60 秒面试表达

> 我们先把数据库结果通过行列策略、限行和脱敏，再进入可选的 Table Presentation；标题、中文字段、枚举和格式都来自后端 Catalog，前端只渲染唯一的最终表格并分批 reveal，关闭开关即可回到旧事件。时间方面，显式区间、上个月、去年、前年和滚动窗口统一解析成绑定 source cutoff 的 TimeRange，分析和报表共享它，报表只冻结 verified snapshot，不重复解析或重查。这样同时解决了可读性、重复展示、时间漂移和审计重放问题，又没有把 UI 渐进显示冒充成数据库流式游标。

## 2026-07-21｜真实知识库运行态快照控制台

### 解决的问题

- 管理页的知识库数量、状态和 Chunk 数曾是样例或单一活动集合投影，无法解释“任务已解析但 Chunk=0”、staging 有数据或同一文件跨集合重复存储。
- 前端分别调用多个接口会看到不同时点的数据，并可能自行推导 retrievable，形成新的事实源。

### 做了什么

- 建立只读 `GET /api/admin/knowledge-bases/runtime`，在后端同一快照中聚合知识库注册表、摄取任务、受管向量集合和索引版本。
- 定义 active/stored/unique/collectionStats 四类计数，以及 active、staged_only、multi_collection、missing、processing、failed 状态。
- `retrievable` 由后端统一判定：文件启用、任务 ready 且活动集合 Chunk > 0；前端禁止覆盖。
- 未配置的 owner/tag/description/business version 明确显示空值，不用 mock 填满页面。
- 接入真实数据后恢复原管理页 KPI、左列表、右详情/文档表格、桌面等高双栏和双列表分页，仅替换数据源和状态语义。
- 新增 `FF_V2_KB_RUNTIME_CONSOLE`，关闭返回 503，前端不回退静态样例。

### 为什么这样设计

- job 状态、物理存储、活动索引和可检索性是不同事实；管理面必须表达索引生命周期，不能用一个“切片数”代替。
- 一致快照和后端 owned derivation 避免浏览器用多个时点/多套规则拼出错误状态。
- 控制台只读，不做索引激活、集合清理或检索，避免观测页面变成绕过治理的运维入口。

### 核心链路 / 关键文件

- `apps/api/app/application/knowledge_base_runtime_service.py`：多数据源只读聚合与运行态派生。
- `apps/api/app/schemas/console.py`：版本化 runtime snapshot DTO。
- `apps/api/app/api/console.py`：管理认证与 feature flag 边界。
- `apps/web/src/modules/console/pages/KnowledgeBasesPage.vue`：原布局上的真实数据、状态与分页。
- `docs/api/knowledge_base_runtime_snapshot_v1.md`：计数、状态、空值和安全语义。

### 验证证据

- 测试：后端专项 5 passed、管理端相关回归 24 passed；前端专项 4 passed、全量 134 passed；typecheck/build、定向 ESLint/Ruff 通过。
- Gate：接口同时要求 UI flag、runtime console flag 和管理认证；关闭时 503，不允许 mock fallback。
- 接口 / 页面 / 重启验证：TestClient 200，目标文件 active=13、stored=26、unique=13，页面展示真实 processing/multi-collection 事实。

### 我必须理解的技术点

- `activeChunkCount` 回答当前检索能看到多少；`storedChunkCount` 回答物理共存多少；`uniqueChunkCount` 回答去重后有多少事实单元。
- job ready 不等于 active，staging 有 Chunk 不等于 retrievable，同一 Chunk 跨集合副本也不能重复计入 unique。
- 管理页是观测投影，不应自动清 staging、激活版本或修改任务状态。

### 当前边界与风险

- 目标文件仍有 active/staging 双份物理 Chunk；必须通过正式索引生命周期决定清理，不能手工删行。
- 最终布局已通过自动化与 build，但仍待用户截图级视觉验收；后端全量 Gate 受缺失 analytics DB 快照阻塞。

### 60 秒面试表达

> 一个 DOCX 显示“任务已解析、Chunk=0”时，我没有只改前端数字，而是只读核对 job、active index、staging 和物理向量，发现数据先只在 staging，重处理后又同时存在 active/staging。于是建立后端一致的 KnowledgeBaseRuntimeSnapshot，分别报告 active、stored、unique 和 collection role，并由后端统一判定 retrievable。前端保留原管理页布局，只填真实数据，关闭 flag 就明确 503 而不是回退 mock。这样控制台能诚实显示索引生命周期和重复副本，但自身不修改数据。

## 2026-07-22｜Execution → Evidence 中立合同、单次执行 Shadow 与可审计门禁

### 解决的问题

- Evidence 直接读取不同 Executor 的 `rows/metrics/chunks`，导致数据库、RAG、Analytics、调度器或客户 Adapter 一变化，下游就连锁修改。
- 若新旧能力各自执行一次，Shadow 会重复访问客户数据、扩大授权与延迟，并使对比样本失真。
- 只有代码、配置和页面而没有真实样本时，系统容易把“技术可运行”误判成“客户试点可批准”。

### 做了什么

- 冻结 `AgentRunState v1`、`ToolResultEnvelope v1`、`ExecutionResultBatch v1` 和 Evidence 输入合同；DB、Analytics、RAG 分别由 Adapter 转成中立 payload。
- 通过 `EvidenceIngressPort` 和 Normalizer Registry 建立 Evidence 唯一入口，入口完成 policy、provenance、classification、freshness 和合同版本校验。
- 建立 evidence dedup/conflict/coverage、充分性判断和最多一次、不得扩权的 `EvidenceRequirementDelta`。
- 用 `SingleInvocationBridge` 复用同一份已授权 Legacy 结果生成新旧投影；Comparison 只保存安全差异、hash、reason、lineage 和 timing。
- 建立 Comparison API/UI、DAG Graph、Restricted detail 审计与 EE14 离线 Gate；无样本或无 owner 阈值时明确返回 INCOMPLETE/PENDING。

### 为什么这样设计

- 经常变化的调度器、工具协议、数据库和客户 Adapter 留在边缘；Evidence、Judge、Claim 和交付核心只依赖稳定合同。
- 当前 Service 将来迁移 LangGraph 时只需替换 Runtime/NodeResult Adapter，不要求 Evidence 理解 LangGraph 内部状态。
- Shadow 必须单次执行，才能同时满足数据可控、性能可比和不重复读取记忆。

### 核心链路 / 关键产物

- `docs/api/agent_run_state_v1.md` 及 Execution/Evidence 合同文档。
- `docs/decisions/2026-07-22-execution-evidence-runtime-v1.md`。
- `scripts/quality/run_execution_evidence_baseline.py`。
- `scripts/smoke/execution_evidence_pilot_gate.py`。
- `docs/reports/execution-evidence/14_owner_gate.md`。
- `docs/learning/2026-07-22-execution-evidence-refactor-explained.md`。

### 验证证据

- 冻结基线 `38 passed`；EE14 focused `14 passed`。
- 后端全量 `1158 passed, 39 skipped`；Evaluation `50 passed, 31 skipped`。
- EE14 检查点的前端全量 `147 passed`，production build 通过。
- Comparison 样本仍为 0，因此自动 Gate 为 INCOMPLETE、Owner Gate 为 PENDING；未连接客户生产库。

### 当前边界与风险

- 当前只到 passive Shadow，尚未切权威主链；安全 DB slots 为空。
- 最后一次完整前端 Gate 不覆盖随后被打断的顶部栏迁移半成品。
- 共享工作树仍有大量未提交变化和 39 个被删除测试文件，正式提交前必须逐项复核。

### 60 秒面试表达

> 我把 Execution 和 Evidence 之间从“下游理解每种执行器内部格式”改成“每个执行器主动适配版本化中立合同”。DB、Analytics、RAG 的一次已授权结果由 Adapter 转成统一 Envelope，再经过唯一 EvidenceIngressPort 做策略、来源、时效和分类校验。Shadow 不重复查库，而是用 SingleInvocationBridge 对同一结果做双投影；Comparison 只存安全差异和 lineage。这样未来换 LangGraph、MCP 或客户 Oracle 主要新增边缘 Adapter，核心 Evidence/Claim 不重写。门禁在真实样本为零时明确返回 INCOMPLETE，所以技术回归绿色也不会被误报成客户试点已批准。

## 2026-07-22｜实时对象不等于持久化事实：消息与摄取都要保存最终快照

### 解决的问题

- SSE 中表格正常，但刷新会话后结构化结果消失，因为 durable message 只保存文本和引用。
- 摄取已产生 Chunk，任务对象在内存中也已完成，但 SQLite 仍保留首次写入的 `uploaded / 5%`。

### 做了什么

- 为消息增加可空、版本化、有序 typed blocks 的 `structured_result`，由最终水合快照负责跨刷新恢复。
- 同步摄取持久化执行器返回的 final job；异步摄取保留阶段写入，并追加最终幂等回写。
- 增加默认 dry-run 的 reconciliation 工具，只修复超出宽限期、无失败且已有 active Chunk 的 stale 状态，staging-only 不误标 ready。

### 为什么这样设计

- SSE、Pinia、内存 job 是瞬时视图，数据库中的最终快照才是刷新、重启和审计后的事实来源。
- 修复脚本必须保守、可预览、可审计，不能为了让页面“变绿”而覆盖真实失败或索引生命周期。

### 验证与边界

- reconciliation 专项在最终后端全量中 `3 passed`；消息持久化相关用例纳入最终全量回归。
- 旧消息通过 nullable JSON 兼容；状态修复不处理 staging-only、error 或 failure 记录。

### 60 秒面试表达

> 我处理了两个表面不同但本质相同的问题：实时页面有结构化表但刷新丢失，以及 Chunk 已完成但任务仍显示 5%。根因都是“实时对象被误当作持久化事实”。我让消息保存版本化 structured result 最终快照，让摄取路径把执行器返回的 final job 幂等回写；历史脏状态则用默认 dry-run、带宽限期和 active-Chunk 条件的修复工具处理。这样既能跨刷新恢复，也不会把真实失败或 staging 数据伪装成 ready。
## 2026-07-23 受治理路由、证据来源与前端状态机联调闭环

### 解决的问题

- 用户连续反馈“昨天知识总结仍不准”“切换经营数据仍无结果”“数据库结果没有数据源”“Trace 数据查询一直等待”“Bad Case 页面窗口不等长”。这些不是同一个 bug，但都暴露了同一类工程问题：跨层合同和前端状态映射没有完全对应真实数据流。

### 做了什么

- 把相对时间从回答层解释推进到检索执行层过滤，支持今天、昨天、前天、本周、上周、本月、上月、最近 N 天和显式日期，并避免标准号等数字被误识别成日期。
- 补齐 Windows Python `tzdata` 依赖和 timezone fallback，避免 `ZoneInfo("Asia/Shanghai")` 在 RoutePlan build 阶段崩溃。
- 修复 legacy execution intent adapter 的跨模式 scope 校验：business-only 目标不再被旧知识库选择残留拦截，KB/doc/attachment 子集校验只在知识问答 capability 被请求时执行。
- 修复前端 analytics 预检边界：只有 descriptive analytics 和 clarify 才能作为权威终态，精确 lookup/general_chat/business_lookup 必须继续 handoff 到 governed chat/business route。
- 新增安全的 `TableSourceMeta` 并按 SSE 合同同步后端 schema、shared types、前端 types、parser 和测试，让数据库结果显示真实 source name，而不是由前端猜测。
- 修复 Trace 抽屉状态机：DB route 用 table/done/terminal latency 判断执行完成，doc route 继续用 retrieval，失败态不再显示为永久等待。
- 修复 Bad Case 工作台三栏布局：桌面三列共享工作区高度，滚动发生在 panel 内部；窄屏恢复自然高度。

### 为什么这样设计

- Query Routing、Execution、Evidence、Analysis/Frontend 的边界必须靠合同传递事实，不能让后续层“猜”前面发生了什么。前端显示 source、Trace 步骤、业务 handoff 都必须消费明确事件或 route 状态。
- 资源授权应由 capability 驱动。用户切换模式时，旧 KB 选择可以保留为界面状态和审计线索，但不能参与 business-only grant 的硬拒绝。
- 相对时间不是文案问题，是执行计划的一部分；如果它不进入检索过滤，模型仍会在相似旧文档上生成看似合理但日期错误的答案。
- UI 状态机不能把 RAG 的 retrieval 事件当成所有 route 的完成信号；DB、doc、analytics 将来还会继续分化，必须按 route/capability 建模。

### 核心链路 / 关键文件

- `apps/api/app/domain/retrieval/time_scope.py`：知识检索时间范围解析。
- `apps/api/app/application/retrieval_service.py`：消费时间范围并把文件名日期作为结构过滤条件。
- `apps/api/app/application/legacy_execution_intent_adapter.py`：按 capability 执行资源 scope 校验。
- `apps/web/src/api/business.ts`：analytics 预检到 governed chat 的 handoff 规则。
- `apps/api/app/schemas/events.py`、`packages/shared-types/src/events.ts`、`apps/web/src/utils/sseParser.ts`：Table source SSE 合同。
- `apps/web/src/components/business/BusinessMessageRenderer.vue`：数据库结果来源展示。
- `apps/web/src/components/chat-home/ChatEvidencePanel.vue`：DB/doc route 的过程状态机。
- `apps/web/src/modules/console/pages/BadCasesPage.vue`：Bad Case 工作台等高布局。

### 验证证据

- 相对时间知识检索 focused：`51 passed in 10.71s`。
- 跨模式 business routing 相关组合：`77 passed`。
- table source 后端相关：`50 passed`；table source 前端 focused：`40 passed`。
- Trace 抽屉 focused：`5 passed`；前端全量：`174 passed`。
- Bad Case 页面：`npm run test -- BadCasesPage` -> `4 passed`；`npx eslint src/modules/console/pages/BadCasesPage.vue src/modules/console/pages/BadCasesPage.test.ts` 通过；`npm run build` 通过。

### 我必须理解的技术点

- “路由选对了”不等于“执行能进入”：还要看 grant、legacy adapter、前端 mode、analytics preflight 是否在中途截停。
- “页面没有数据源”不应该由 UI fallback 解决；source 是 Evidence/Execution 的 provenance，必须从后端安全合同传来。
- “步骤等待”不一定是后端没结束；也可能是前端用错了 route 的完成信号。
- Windows 本地运行 Python 时，IANA timezone 依赖不是默认总存在；`Asia/Shanghai` 失败会让看似业务路由的问题变成环境依赖问题。

### 当前边界与风险

- 后端 Python 改动需要 API 重启；当前本地 `reload: false`，仅刷新浏览器不能加载后端修复。
- Table source metadata 和修正后的 Trace event 只对新请求可靠；旧会话旧消息不会自动补齐。
- 当前工作树很脏，包含大量并行改动和删除文件，提交前必须按模块拆分复核。

### 60 秒面试表达

> 今天这组问题表面上分别是时间、路由、数据库来源、Trace 状态和 UI 布局，但核心是跨层事实没有按合同传递。相对时间必须进执行过滤，不能只让模型解释；business-only 查询不能被旧 KB 选择残留拦截；analytics 预检不能截停精确业务 lookup；数据库来源不能让前端猜，必须通过脱敏的 TableSourceMeta 从 SSE 合同传递；Trace 过程面板也要按 route 使用真实完成信号，而不是把 RAG retrieval 当成所有路径的状态机。最终修复覆盖后端 schema、shared types、前端 parser、业务渲染和回归测试，避免只针对某个问句或截图打补丁。

## 2026-07-24 Evidence 到 Analysis 合同、被动 Shadow 与后续 LangGraph 边界

### 解决的问题
- Execution/Evidence 已经有受治理 Bundle，但 Analysis 仍缺少正式入口；如果继续让最终回答直接消费检索结果，就无法统一 Claim 校验、比较矩阵、局部证据限制和未来 LangGraph 状态边界。

### 做了什么
- 冻结 `AnalysisInput v1`、`AnalysisHandoff v1`、`AnalysisDirective v1`、`AnalysisCandidates v1`、`AnalysisVerification v2`、`VerifiedAnalysisSnapshot v2` 等合同。
- 让 `RoutePlanService` 在不改变 `RoutePlan v1` 序列化和 hash 的前提下，发布邻接的 `AnalysisDirectiveDecision` 与请求内 `AnalysisDirective`。
- 建立 Analysis Passive Shadow：只消费同一次已授权 Execution/Evidence Shadow 结果，不查数据源、不调用模型、不替换现网答案。
- 新增 Analysis Shadow comparison store/API/UI 和 SQLite migration，用于管理端观察新 Analysis 链路。

### 为什么这样设计
- Routing 负责用户意图和分析目标，Evidence 负责证据治理，Analysis 负责验证后的 Claim 和交付前快照；任何一层都不该从另一层的内部格式里反推语义。
- RoutePlan v1 已经是兼容合同，不能为了 Analysis 改 hash；Directive 作为邻接制品发布，开关关闭后旧链路完全保留。
- Shadow 必须复用同一次 Legacy/Execution 结果，才能避免二次查库、二次授权、二次检索带来的数据访问和性能污染。
- LangGraph 后续只应编排这些合同对象和安全投影，不应把数据库行、Evidence 文本或 provider 私有对象写入普通 checkpoint。

### 核心链路 / 关键文件
- `docs/api/analysis_input_v1.md`：Evidence 到 Analysis 的正式输入合同。
- `docs/api/analysis_handoff_v1.md`：Handoff 请求、结果、状态投影与幂等规则。
- `docs/api/analysis_directive_v1.md`：Routing 发布给 Analysis 的意图和维度选择合同。
- `docs/api/verified_analysis_snapshot_v2.md`：最终 Verified Snapshot v2 闭合合同。
- `apps/api/app/application/route_plan_service.py`：RoutePlan 邻接 Directive 发布边界。
- `apps/api/app/application/analysis_shadow_runner.py`：被动 Analysis Shadow runner。
- `apps/api/app/application/analysis_passive_shadow.py`：接入 EE-13 结果的被动观察器。
- `apps/web/src/modules/console/pages/AnalysisShadowComparisonPage.vue`：管理端对比视图。

### 验证证据
- 基线收口报告记录：后端 `1147 passed, 7 skipped`，evaluation `50 passed, 31 skipped`，前端 `175 passed`，typecheck/build、ruff、Alembic 临时库均通过。
- Analysis/Execution gate 类 focused 测试记录：`38 passed`。
- 配置专项测试：`19 passed`。
- 当前仍未进入人工冒烟和 Owner Gate；Analysis Shadow 不是权威答案路径。

### 我必须理解的技术点
- `AnalysisDirectiveDecision=clarify/rejected` 时必须停止，不能退回 legacy 猜测；只有没有正式 decision 的旧兼容路径才能标记为 `legacy_fallback`。
- Comparison matrix 必须是完整网格，缺失维度是 `missing` 单元格，不是输出时丢列。
- Verified Snapshot 的每个事实、计算、比较和推断都必须回指 Evidence；无法回指就不能进入最终快照。
- 未来 LangGraph 节点应该包装现有纯服务，并在图状态里只保存 ref/hash/status/reason，而不是完整 Evidence 或客户数据。

### 当前边界与风险
- 用户可见答案仍由 Legacy AnswerService/BusinessService/DbService 产生；新 Analysis 只在管理端 Shadow 中观察。
- ExecutionPlan 还没有成为唯一调度入口，订单 lookup 后再查产品标准这类依赖式 DAG 尚未完成。
- Owner 还没有批准最低真实样本量和对比阈值，不能切主链。

### 60 秒面试表达
> 我把 Evidence 到 Analysis 的边界从“下游直接吃检索结果并让模型写答案”改成版本化合同：Routing 发布 AnalysisDirective，Evidence 交付 GovernedEvidenceBundle 和 sufficiency decision，Analysis 只基于这些输入生成闭合的 Verified Snapshot v2。为了不影响现网，我先做被动 Shadow，复用同一次已授权结果，不二次查库、不调用模型、不替换答案，只在管理端存安全 comparison。这样后续迁移 LangGraph 时，图节点只需要编排合同和 ref/hash 状态，核心 Evidence/Claim 校验不重写。

## 2026-07-25｜Analysis Shadow 人工评审门禁与 Delivery/Frontend 合同冻结

### 解决的问题
- 自动 comparison 只能说明新旧链路的结构差异，不能替代真实样本、人工判断和 Owner 切流决策。
- Analysis 同时承担事实验证和展示编排，会让 Chat、Report、Export 与 Frontend 复制格式化和引用逻辑。

### 做了什么
- 为 Analysis Shadow 增加版本化评测、人工 review store/API、管理端复核视图、候选提升规则、试点脚本和审计迁移。
- 冻结 `AnalysisOutputEnvelopeV1 -> DeliveryPlanV1 -> AnswerViewModelV1`，明确 Delivery 是确定性投影边界，Frontend 只按 block registry 渲染。
- 用 `v0.2.3` 发布元数据和 README 一致性测试约束 tag、CHANGELOG、API/Web 版本及仓库首页说明。

### 为什么这样设计
- Shadow 数据不能自动进入 train 或 Primary；人工复核与 Owner Gate 是离线飞轮和线上主链之间的隔离门。
- Analysis 只回答“哪些事实成立”，Delivery 只回答“如何安全交付”，Frontend 不再从 Markdown 猜业务结构。
- 合同先于 LangGraph：未来图节点只包装既有 ports/service，领域 DTO 不依赖框架状态类型。

### 核心链路 / 关键文件
- `apps/api/app/application/analysis_shadow_evaluation_service.py`：评测和人工复核规则。
- `scripts/smoke/analysis_shadow_pilot_gate.py`：试点前自动门禁和 Owner Gate 输入。
- `docs/decisions/2026-07-25-analysis-delivery-frontend-langgraph-ready-v1.md`：Analysis/Delivery/Frontend 边界。
- `docs/api/{analysis_output_envelope_v1,delivery_plan_v1,answer_view_model_v1}.md`：三段交付合同。

### 验证证据
- Git 提交：`3f2ff4d`、`03ffe11`、`38b1bca`、`07eab73`、`f3f0346`。
- GitHub Web/E2E checks 成功；API check 在 Pytest 阶段仍失败，不能视为发布 Gate 全绿。
- 2026-07-26 聚焦回归包含发布元数据一致性测试，共 `55 passed`。

### 我必须理解的技术点
- 自动指标、人工标签和 Owner Gate 是三个不同权限层级，任何一个都不能隐式替代另一个。
- View Model 是 Delivery 的权威快照，不是 Frontend 的临时推断结果。
- tag 的 CI 状态属于该精确提交；后续 main 修复不能反向改变 tag 的事实。

### 当前边界与风险
- Analysis Shadow 仍非权威答案；没有真实样本阈值和人工 Gate 就不能切流。
- 当日 Delivery 只有合同设计，没有运行时实现。

### 60 秒面试表达
> 我把 Analysis Shadow 从“后台看差异”升级为可审计的人工评审门禁：自动 comparison 只产候选，人工复核写正确结果和原因，Owner Gate 决定是否进入下一阶段。同时把 Analysis、Delivery、Frontend 拆成三个版本化合同，Analysis 验证事实，Delivery 规划阅读结构，Frontend 只渲染 View Model。这样既避免 Shadow 污染线上与训练集，也让后续 LangGraph 迁移只替换编排器，不重写领域语义。

## 2026-07-26｜五层主链、Evidence→Analysis Handoff v2 与 Delivery D1/D2

### 解决的问题
- 原四层架构把 Analysis 和 Delivery 合并，事实验证、阅读顺序、格式化和传输副作用缺少稳定边界。
- Handoff v1 没有携带 Routing 的 Directive Decision authority，Result 只保留裸 request hash，无法闭合请求 artifact lineage。

### 做了什么
- 冻结唯一五层主链：`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；Frontend 是边界外消费端。
- 新增自校验 `AnalysisHandoffRequestV2/DecisionV2/ResultV2`、V2 service、adapter 和 refs-only state projection。
- 完成 Delivery D1 合同与 D2 纯实现：Analysis Output Adapter、确定性 Planner、Answer View Projector 和端口。
- 审计 D3 前置条件，确认 Citation Catalog 必须由 Evidence 发布，不能在 Delivery 再造第二套映射。

### 为什么这样设计
- 相邻层只通过版本化 DTO/port 通信，未来 LangGraph 只负责调度和状态转移，不成为新的业务语义源。
- Request/Result 自哈希并绑定 Request/Plan/Scope/Runtime/Directive/Evidence/Sufficiency refs，才能安全重放和审计。
- Delivery 只能引用已验证的 Claim/Data View/Limitation/Evidence/Citation，不能查库、检索、补证或创造数字。

### 核心链路 / 关键文件
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`：五层职责和迁移边界。
- `docs/decisions/2026-07-26-evidence-analysis-handoff-v2.md`：Handoff v2 的 authority/artifact closure。
- `apps/api/app/domain/agent_run/analysis_handoff.py`：V2 自校验 artifact 合同。
- `apps/api/app/application/{analysis_output_adapter_v1,delivery_planner_v1,answer_view_projector_v1}.py`：D2 纯边界。

### 验证证据
- Handoff v2、Analysis Output、Delivery/Answer View 合同、Planner、Projector 与发布元数据聚焦回归：`55 passed`。
- 同日阶段记录：D2 聚焦 `17 passed`、相邻组合 `53 passed`、相关 Ruff check/format 通过。
- 尚未执行后端/前端全量、GitHub API CI、D3 Runtime、人工冒烟或 Owner Gate。

### 我必须理解的技术点
- LangGraph-ready 是合同和状态边界，不是尽早把 `StateGraph` 类型写进领域层。
- Handoff v2 只增强 authority 与 lineage，不改变 AnalysisInput 的业务语义。
- Citation 单一真值必须端到端保持；Delivery 不能为了 View Model 方便再映射一次。

### 当前边界与风险
- EA-02 adapter 未注册，D1/D2 未接容器和主链，用户可见答案没有切换。
- 当前工作树混合多个未提交模块，必须按合同、纯服务、Runtime Shadow 分批复核。

### 60 秒面试表达
> 我把原来的四层主链演进为 Routing、Execution、Evidence、Analysis、Delivery 五层，但没有引入第二套编排。Evidence→Analysis 使用自哈希 Handoff v2，把 Routing authority、Evidence/Sufficiency 和全部关键 refs 闭合；Analysis→Delivery 先做版本化 Output、Plan、View Model，再用无 IO 的确定性 Planner/Projector 验证语义。未来迁移 LangGraph 时，图状态只存 refs/hash/status/reason，节点包装现有 ports，数据库行和完整 Evidence 不进 checkpoint。

## 2026-07-27｜D3–D6 完成 Delivery 主链与同源报表导出

### 解决的问题
- D1/D2 只有合同和纯 Planner/Projector，尚缺 Citation 单一真值、前端稳定渲染、实时/历史一致性和正式报表导出。
- 如果 SSE、持久化消息、Frontend 和各导出器分别解释 Analysis 结果，会产生引用漂移、刷新丢结构、表格截断和多格式数字不一致。

### 做了什么
- D3：由 Evidence 发布唯一 Citation Catalog，通过默认关闭的 passive Shadow seam 交给 Delivery；同一请求不重复检索、不二次授权、不创建第二套 citation mapping。
- D4：实现类型化 Block Registry、统一 Answer View Renderer 和预览页面；Frontend 只渲染版本化 blocks，不再从 Markdown 猜表格、限制或引用。
- D5：新增兼容式 `answer_view` SSE、请求哈希幂等检查、`message-structured-result.v2` 最终快照和历史会话水合；实时和刷新恢复走同一 `AnswerViewModel`。
- D6：建立 `AnswerViewModelV1 -> ReportSnapshot` 纯投影和 HTML/PDF/XLSX/CSV 同源导出；所有格式共享 snapshot hash，截断表格拒绝生成正式报表。
- 保留 `delivery_node / emit_delivery_node` seam 和 refs/hash/status 状态，使后续 LangGraph 只替换编排器。

### 为什么这样设计
- Analysis 只确定事实、计算、推断和限制是否成立；Delivery 决定安全阅读结构；Frontend 和 Export 只能消费既有 View/Snapshot，不能查库、补证或重算。
- Citation Catalog、Answer View 和 Report Snapshot 各自只有一个权威来源，可让实时显示、历史恢复和正式交付在同一事实基础上校验。
- 截断数据不是“还能导出一部分”的展示问题，而是正式报表完整性问题，必须 fail closed，不能由导出器隐藏重查数据。
- LangGraph-ready 应由稳定 port、DTO 和不可变状态投影提供，而不是让领域合同提前依赖框架对象。

### 核心链路 / 关键文件
- `apps/api/app/application/delivery_shadow_runner_v1.py`：D3 被动 Delivery Shadow 边界。
- `apps/web/src/components/delivery/`：D4 类型化 Block Registry 与统一 View renderer。
- `apps/api/app/schemas/events.py`、`apps/web/src/utils/sseParser.ts`：D5 `answer_view` SSE 兼容合同与消费入口。
- `apps/api/app/application/report_delivery_snapshot_v1.py`：D6 不可变报表快照投影。
- `apps/api/app/application/report_delivery_export_v1.py`：同源多格式导出编排。
- `apps/api/app/infrastructure/reporting/business_csv_renderer.py`：稳定中文字段与 UTF-8 BOM CSV。
- `docs/api/report_delivery_snapshot_v1.md`：报表快照的安全、完整性和幂等合同。

### 验证证据
- D3 focused `28 passed`；相邻后端组合 `250 passed, 8 skipped`。
- D4 focused `10 passed`；前端全量 `195 passed`；生产构建通过。
- D5 backend focused `26 passed`；前端全量 `199 passed`；生产构建、Ruff、format 和 `git diff --check` 通过。
- D6 gate `16 passed`，报表兼容 `48 passed`，格式边界 `24 passed`；最终后端全量收集并执行成功 `1318` 项。
- 人工真实请求、开关启用、刷新恢复和正式报表验收尚未执行，Owner Gate 未批准。

### 我必须理解的技术点
- View Model 是 Delivery 的权威交付快照，Frontend state 只是消费和展示状态。
- 同源导出必须共享同一 snapshot/render hash；不同格式只改变表现，不改变事实、限制、引用和表格完整性。
- `answer_view` 应作为兼容式新增事件落在旧 text/citations 之后、done 之前；旧客户端继续工作，新客户端获得结构化能力。
- Feature flag 关闭时必须保持原路径、日志、SSE 和数据控制不变；技术 Gate 绿色不等于切流批准。

### 当前边界与风险
- D3/D5 开关仍默认关闭，当前没有完成本地启用配置和 API 重启后的真实链路验证。
- Delivery/Report 主链尚未经过真实样本 Owner Gate，不能宣称已替代 legacy answer path。
- 工作树包含多日未提交改动，需要按合同、后端运行时、前端和文档分批复核。
- D7/LangGraph 迁移明确延期；当前只冻结可迁移边界，不引入框架依赖。

### 60 秒面试表达
> 我把 Analysis 后的输出从一段临时 Markdown 重构成可验证的 Delivery 主链。Evidence 先发布唯一 Citation Catalog，Delivery 用确定性 Planner/Projector 生成 AnswerViewModel，Frontend 只通过 Block Registry 渲染；实时 SSE 和历史消息都保存同一结构化快照。报表则从该 View 纯投影为不可变 ReportSnapshot，再导出 HTML、PDF、XLSX 和 CSV，所有格式共享 snapshot hash，截断表格直接拒绝正式导出。这样引用和数字只有一个来源，刷新与导出不漂移；未来 LangGraph 只编排现有 ports 和 refs/hash 状态，不重写领域语义。

## 2026-07-28｜每日收尾 Skill 治理与双位置知识沉淀

### 解决的问题
- 每日收尾流程虽然会生成日报，但容易漏掉用户真正需要长期复用的内容：方法论、能力整合、排错手册、工程记忆和求职表达。
- 仓库日报、E:\ 主目录日报和 Obsidian daily 容易变成三套事实摘要，后续回看时无法判断哪一份是权威记录。
- `engineering-memory.md` 和 `troubleshooting-playbook.md` 已有清晰写法，但原 skill 没有把这两个文件作为强制路由目标来检查。

### 做了什么
- 强化 `.agents/skills/daily-project-retrospective/SKILL.md`，把每日收尾改成统一协调器：先收集同一份已核实事实，再按条件路由到仓库日报、工程记忆、排错手册、E:\ 镜像和 Obsidian。
- 新增 `docs/learning/daily/DAILY_TEMPLATE.md`，固定日报中的方法论、能力整合、沉淀路由、学习闭环和求职表达章节。
- 新增 `sync_daily_mirror.py`，只允许同步 `YYYY-MM-DD.md` 与 `DAILY_TEMPLATE.md`，写入 E:\ 前做备份，写入后用 SHA-256 校验。
- 补齐 `2026-07-25.md`、`2026-07-26.md`、`2026-07-27.md` 和日报模板到 `E:\TraeWorkStation\enterprise-rag-v2\docs\learning\daily`。

### 为什么这样设计
- 每日收尾的事实源只能生成一次；仓库日报是工程审计源，E:\ 是同内容镜像，Obsidian 是个人知识系统，不允许三边各自重新总结。
- 工程记忆记录阶段级能力整合，排错手册记录可复用故障诊断，日报记录当天流水和路由结果；三者职责不同，但可以引用同一事实。
- 求职表达需要每日沉淀，因为项目能力不是最后临时整理出来的，而是从每次可验证工程取舍中累积出来的。

### 核心链路 / 关键文件
- `.agents/skills/daily-project-retrospective/SKILL.md`：每日收尾协调规则、路由条件、自检和最终回复合同。
- `docs/learning/daily/DAILY_TEMPLATE.md`：固定日报模板。
- `.agents/skills/daily-project-retrospective/scripts/sync_daily_mirror.py`：E:\ 主目录镜像、覆盖备份和哈希校验。
- `docs/learning/backups/2026-07-28-before-retrospective-skill-update/`：修改 skill 前的三份关键文件备份。
- `docs/learning/backups/2026-07-28-before-longterm-memory-append/`：追加长期记忆前的两份长期文件备份。

### 验证证据
- `quick_validate.py .agents/skills/daily-project-retrospective` 返回 `Skill is valid!`。
- `sync_daily_mirror.py` 语法校验通过。
- 模板关键章节检查通过：`今日方法论沉淀`、`能力整合与连续性`、`今日沉淀路由结果`、`求职表达资产` 均存在。
- E:\ 镜像 SHA-256 校验通过：`DAILY_TEMPLATE.md`、`2026-07-25.md`、`2026-07-26.md`、`2026-07-27.md` 与活动工作树源文件一致。

### 我必须理解的技术点
- Skill 也是工程系统的一部分；如果它没有把方法论和长期记忆写入条件固化，人的复盘习惯会在长会话中退化成“只写当天完成了什么”。
- 镜像不是第二份日报生成器，而是同一文件的可校验副本；如果目标不同，必须先备份再原子替换。
- `engineering-memory.md` 与 `troubleshooting-playbook.md` 不能被日报替代：前者保存能力链路和取舍，后者保存可复用诊断顺序。

### 当前边界与风险
- 这次只调整每日收尾 skill、模板、镜像脚本和长期沉淀，不修改业务代码。
- Obsidian 没有在本次 skill 调整中重新写入，因为这不是一次新的每日收尾；后续执行每日收尾时才应由 `codex-obsidian-journal` 写入。
- 当前工作树仍包含大量此前业务代码和文档改动，提交前必须继续分批复核。

### 60 秒面试表达
> 我把项目复盘从“当天写一份总结”升级成一个可审计的知识沉淀流程：每日收尾只生成一份已核实事实摘要，然后按规则分流到仓库日报、工程记忆、排错手册、E:\ 镜像和 Obsidian。工程记忆沉淀能力链路和架构取舍，排错手册沉淀可复用诊断方法，日报保留当天事实和路由结果。为了避免多份日报漂移，我加了固定模板和镜像脚本，E:\ 只做同内容镜像，写入后用 SHA-256 校验，覆盖前自动备份。这样项目经验可以直接服务后续开发、复盘和求职表达。

## 2026-07-28｜Text-First 摄取中的按需 OCR 与确定性版面噪声治理

### 解决的问题
- 正常文本 PDF、局部乱码页和扫描件需要不同处理；把所有文件默认送 OCR 会增加费用、延迟、隐私暴露面和 provider 故障面。
- 重复页眉、页脚和页码若进入 chunk/embedding，会让文档标题类 query 错排无关页面；等到回答层再修已经破坏 retrieval 与 citation 对应。

### 做了什么
- 保留既有 Text-First parser 为唯一决策点；正常 PDF 本地解析，只有扫描件、图片或被标记的低质量页进入 `OcrEngine`。
- 新增 `GlmOcrEngine`，将选定 PDF 页渲染成 PNG data URI，逐页调用 provider，保留一基页码，并把表格 HTML 归一化为既有 `RawTable`/`MergedRange`。
- 新增可替换 `PdfLayoutNoiseFilter`；v1 仅移除上下 10% 页边距中至少出现三页且覆盖半数页面的重复文本，以及页边独立页码。
- 使用 `FF_V2_GLM_OCR_INGESTION` 与 `FF_V2_PDF_LAYOUT_NOISE_FILTER` 作为真实运行边界；关闭后恢复旧 Text-First/`needs_ocr` 行为。

### 为什么这样设计
- 重型 provider 是既有协议的可替换实现，不拥有“是否调用”的业务语义；确定性页面信号必须先于外部调用。
- 页面级 PNG 避免发送整份 PDF和干净文本页，也符合 provider 已验证的本地输入边界。
- 页边噪声过滤采用保守规则并在“全部删除”时回退原文，宁可保留少量装饰文本，也不静默删除正文。
- OCR 表格只恢复结构，不执行字段语义映射；业务字段仍由既有 preprocessing/mapping gate 管理。

### 核心链路 / 关键文件
- `apps/api/app/domain/ingestion/parsers/pdf_parser.py`：文本、坐标与低质量页信号。
- `apps/api/app/domain/ingestion/parsers/pdf_layout_noise.py`：可替换协议和确定性 v1 过滤器。
- `apps/api/app/infrastructure/ocr/glm_ocr_engine.py`：页面渲染、预算、provider 调用和表格归一化。
- `apps/api/app/infrastructure/ocr/factory.py`：feature flag、密钥和 parser/OCR 组合边界。
- `docs/decisions/2026-07-28-demand-driven-glm-ocr-ingestion.md`：按需 OCR 数据边界与回滚。
- `docs/decisions/2026-07-28-pdf-layout-noise-governance-v1.md`：chunk 前版面噪声治理规则。

### 验证证据
- 2026-07-28 聚焦后端回归：OCR、layout noise、advanced PDF、KB/persistence/config 组合 `89 passed, 2 skipped`。
- 相关 Ruff `All checks passed!`；前端相关 `12 passed`，生产构建通过。
- `.env` 与 `application.local.yaml` 的两个摄取开关为 true；examples 为 false。
- 真实 GLM-OCR、API 重启、旧 PDF 重摄取和检索质量对比今天未执行。

### 我必须理解的技术点
- “支持 base64 图片”不等于“支持本地 PDF base64”；provider transport 必须由实测合同决定。
- 噪声治理必须位于 chunk/index 前，且不能改变 page/source provenance。
- `NeedsOcrError` 是显式终态与重试入口，不应被静默空文本或假成功替代。
- Feature flag 只控制能力启停，不能绕过上传授权、KB 隔离、字段映射或 evidence verification。

### 当前边界与风险
- OCR-only 输出还没有兼容坐标合同，因此 v1 layout-noise filter 不声称处理 OCR 页。
- 新过滤规则只作用于重摄取后的新 chunk/vector；重启不会清理旧索引。
- 当前合并提交在 Python/YAML 配置面保留了同名开关重复声明，需先去重再做全量 Gate。

### 60 秒面试表达
> 我把外部 OCR 接成 Text-First Ingestion 的按需增强，而不是第二条主链：正常 PDF 本地解析，只有扫描件或低质量页才按页渲染 PNG 调 provider，结果回到原有 OcrResult/RawTable 合同。为了从源头减少检索污染，我又在 chunk 前用页边坐标和跨页重复频率过滤页眉页脚，并在过度过滤时回退原文。两个能力都默认关闭、预算有上限、失败显式，关闭开关即可回滚；聚焦 89 项后端回归已通过，但真实 provider 和旧索引重建仍需人工 Gate。

### 2026-11-12补充：最终输入预算与OCR质量分别验收
- 结构分块后加入的标题/表头/单元格键也要计入embedding输入；按当前冻结模型作用域在入库前拆分、持久化同一内容，供应商整批发送前再检查，不在存储内部隐藏切分。
- 当前Embedding-3本地保护为3,040 UTF-8字节，不是精确tokenizer；6个获准样本均接受、共4,433输入token，两个字节边界仅718/976token，可能提前拆块，不能按样本比例放宽或宣称供应商极限已测。
- 同原件预算对照3,187→3,189、TableFact384不变、冻结9问词法顺序不变；本次回读整合129项及候选写盘20项均通过，不证明混合质量提升或新索引发布。
- 后续7页OCR用完授权、6,378token；9份原件形成3,216个隔离候选、既有384事实保留、29项本地测试通过，仍不是质量全通过。第316页原HTML表头16列/合计行17格，首次偏离在供应商；邻近figure_title未绑定caption则是本地适配缺口，两者均未修复。213/217页图示内部覆盖未知。
- 当前v4仍2,748条，隔离重切不自动更新活动索引。字节合规、原文守恒、结构正确、授权检索及最终回答是不同门禁；真实资料只留本机，旧回包可离线复验，不重跑耗尽额度的脚本。
- 入口：`docs/reports/2026-11-12-chunking-embedding-budget.md`与`2026-11-12-chunk-review-readiness.md`；不把两种候选基线混算为收益。

## 2026-07-29｜检索时绑定索引 Provenance 与 Owner 批准的 Analysis Shadow 试点

### 解决的问题
- 文档检索已返回答案和 Citation，但 EE-13 固定输出 `index_version=None`；默认 Provenance Policy 因此拒收全部 `document_support`，Analysis Shadow 得到空 Bundle。
- 如果在 Evidence 下游用 collection、release ID 或当前时间猜版本，虽然能绕过拒收，却无法证明本次实际访问的索引。

### 做了什么
- 新增请求级 `RetrievalIndexBinding(collection, index_version)`，由组合根在检索前一次解析 active index；Planner 使用同一 collection 查询并把 index ID 写入 `EvidencePack`。
- Legacy 安全投影与 EE-13 只传播同一个已授权结果中的版本，不读 Index Registry、不触发第二次检索。
- 无 active version 的 KB 仍从 `kb_default` 返回 Legacy 答案，但 Governed Evidence 保持无版本并失败关闭。
- 重建异常写入不可变 `failed` 版本，同时恢复已有 ingestion job 状态；失败的新构建不污染源文件可用性。
- Owner 批准后构建并激活 `xlsx-v2`：91 chunks、collection `kb_xlsx_v2`、fingerprint `zhipu:embedding-3`。

### 为什么这样设计
- Provenance 的含义是“本次实际访问了什么”，只能在数据访问边界绑定；被动下游只能传播，不能推断。
- Compatibility 与 Governance 分离：Legacy 可继续服务，无版本 Evidence 仍被拒收，避免为了 Shadow 破坏现网或降低治理标准。
- Index build/activate 是独立数据面 Gate；代码补丁不能隐式激活或把一次构建失败变成源文件失败。

### 核心链路 / 关键文件
- `apps/api/app/domain/retrieval/planner.py`：请求级 binding 与实际 collection 查询。
- `apps/api/app/domain/retrieval/evidence.py`：`EvidencePack.index_version`。
- `apps/api/app/domain/knowledge_base/index_registry.py`：active version 解析和 embedding fingerprint 校验。
- `apps/api/app/application/legacy_capability_projector.py`：canonical projection 传播真实版本。
- `apps/api/app/application/execution_evidence_shadow.py`：绑定到 `SourceProvenance.index_version`。
- `apps/api/app/application/index_rebuild_service.py`：失败版本与源 job 状态隔离。
- `docs/decisions/2026-07-29-analysis-shadow-index-provenance.md`：安全边界、回滚与试点证据。

### 验证证据
- 聚焦后端 `49 passed`；后端全量 `1339 passed, 8 skipped`；evaluation pilot gates `20 passed`。
- `xlsx-v1` 保留 restricted-network `failed`；`xlsx-v2` ready、91 chunks、sample query hits 验证后激活。
- 请求 `47f1d012-d009-4ed9-9f2e-2bd0894af831`：4 accepted Evidence、0 rejected、0 data-control blocks；4 verified Claims、0 rejected Claims、Verified Snapshot。

### 我必须理解的技术点
- Active collection 与 active index ID 必须作为一个原子 binding 解析，否则 registry 状态变化可能让查询和 provenance 指向不同版本。
- `kb_default` 是兼容别名，不是不可变版本；允许 Legacy 使用不等于允许 Governance 接收。
- 历史 comparison 是审计记录，新修复不能回写旧 blocked 记录。
- Shadow rollback 是关闭 `FF_V2_EXECUTION_EVIDENCE_SHADOW` 后重启；索引回滚是独立激活上一 ready version。

### 当前边界与风险
- 文档 freshness/data-as-of 和 delta budget 仍缺失，因此试点是 `verified_with_limitations`，不是 fully verified。
- `xlsx-v2` 只证明 Owner 批准的小型试点；生产 KB 扩围、重建和激活仍需单独 Gate。

### 60 秒面试表达
> RAG 已能返回答案和引用，但治理层因缺少 index version 拒收全部文档 Evidence。我没有放宽策略，而是在检索前把 collection 和 active index ID 原子绑定，查询和 Evidence 共享同一个 request-local binding，Shadow 只传播同一结果。Owner 批准后我重建并激活 91 个 chunk 的 `xlsx-v2`，真实请求接收 4 条 Evidence 并生成 4 个 verified Claims；无版本 Legacy KB 仍可回答，但治理层继续失败关闭。

## 2026-07-29｜运行观测按操作问题重组为三段验收

### 解决的问题
- 运行观测混入数据源、Release、系统设置和多套静态演示页；“能力对比”和“Analysis Shadow”按内部模块命名，管理员难以判断各页负责什么。
- 同一请求的执行一致性、Evidence 治理和答案质量是相邻阶段，但旧信息架构既重复展示又缺少上下游交接。

### 做了什么
- 二级导航收敛为运行总览、请求诊断、问题闭环和评测中心；检索质量与模型实验合为一个真实接口驱动页面。
- 删除无真实后端数据支撑或重复的静态页面；旧 URL 确定性重定向，跨职责真实页面保留路由但隐藏运行观测侧栏。
- Trace 重组为 `01 请求诊断 → 02 执行链路对比 → 03 答案质量复核`；两个验收工作台通过同一 `request_id` 互跳。
- 执行/证据页只判断新旧执行和治理差异；答案页只消费 Governed Evidence，区分自动合同检查与人工质量判断。
- reason codes 用首项 + `+N` 弹层，避免侧栏横向溢出；Bad Case 待审/已审列表增加分页。
- 2026-07-30 补充：把局部控制台导航扩展为产品级角色信息架构；普通用户只看首页、对话、知识库和个人中心，管理员额外进入运营质量与系统治理，所有入口复用单一导航注册表、角色可见性和确定性重定向。
- 2026-07-30 补充：左右 rail 统一支持拖拽、键盘调整和窄屏收起；删除静态页后以真实 Evaluation Center、Trace 和治理页面承接操作任务。

### 为什么这样设计
- 管理界面应按操作员要回答的问题组织，而不是按后端模块或开发阶段命名。
- 相邻阶段共享 request context 和跳转，但判定职责不能复制：Execution/Evidence 不评分答案，Analysis/Delivery 不重新执行工具。
- 删除静态占位页可以减少“看起来有功能但没有真实数据”的错误承诺；重定向保留旧收藏地址的确定性兼容。

### 核心链路 / 关键文件
- `apps/web/src/modules/console/nav.ts`：四个常驻运行入口。
- `apps/web/src/modules/console/routes.ts`：真实页面、重定向与跨职责隐藏规则。
- `apps/web/src/modules/console/pages/TracesPage.vue`：三段验收和 request_id 互跳。
- `apps/web/src/modules/console/pages/EvaluationCenterPage.vue`：检索质量/模型实验页内切换。
- `apps/web/src/modules/console/pages/AnalysisShadowComparisonPage.vue`：Governed Evidence 到人工答案质量复核。
- `docs/plans/2026-07-29-observability-navigation-simplification-design.md`、`2026-07-29-trace-capability-boundaries-design.md`：信息架构与验收合同。

### 验证证据
- 前端全量 `62 files / 220 tests passed`，生产 `vue-tsc -b && vite build` 通过。
- 导航、路由、评测中心、Trace 三阶段、上下游互跳、空态/权限态相关测试通过。
- `trace-redesign-check.png` 只显示登录页，不能作为 Trace 页人工视觉验收。
- 2026-07-30 全量复核：`63 files / 229 tests passed`，production build 通过；主 JS chunk 876.69 kB 的体积警告保留为后续拆分项。

### 我必须理解的技术点
- “流程互链”与“职责合并”不同：共享 request_id，但每层只做自己的判定。
- 旧 URL 重定向是删除静态页面后的兼容合同，不能让收藏地址落到空白页。
- 自动检查只能验证 contract/coverage/citation binding，不能冒充人工答案评分。

### 当前边界与风险
- 页面重组和大量静态页面删除仍未提交，需要 Owner 审查删除范围和真实页面保留边界。
- 已认证管理员视角的视觉验收未完成；当前截图是登录页。
- 角色导航自动化已补齐，但普通用户/管理员的已认证人工视觉验收仍未完成；测试绿色不能代替页面层级、删除范围和旧 URL 迁移审查。

### 60 秒面试表达
> 我把运行观测控制台从按后台模块堆菜单，重组为管理员真正要回答的三个问题：请求哪里出错、新旧链路是否执行一致、答案是否值得交付。两个验收工作台共享 request_id 并互跳，但不复制判定；执行页不评分答案，答案页不重新查数据。静态占位页被删除，旧 URL 用重定向兼容。前端 220 项测试和生产构建通过，但已认证视觉验收仍保留为独立 Gate。

## 2026-07-30｜上下文预算质量门控与受控 Primary

### 解决的问题
- 工作记忆、Evidence、模型输入和输出各有上限，但缺少一个确定性规则决定哪些完整语义单元进入请求；简单截断可能拆开一轮对话或 Evidence 与 citation/provenance。
- 新装配器即使单测通过，也不能只靠布尔开关直接替换 Legacy；没有配对质量指标、稳定 Canary、Owner 批准和失败回退就无法解释 Primary 风险。

### 做了什么
- 引入只含安全数字的 `ContextBudgetPlanV1`，先旁路观察 query/memory/evidence/output 预算与 overflow，不改变正式回答。
- 引入 `ContextAssemblyPlanV1`：以完整 user/assistant round 和完整 EvidenceItem 为原子块，按 priority/ordinal/stable ID 确定性 keep/drop，required overflow 显式记录。
- 引入质量比较、质量门和 rollout 决定，覆盖 Evidence recall、答案完整性、citation correctness 与 latency；Canary 使用 governed subject 的稳定 10,000 桶。
- Query Routing 只计算一次 rollout，Memory 与 Analysis Evidence 共用该决定；任何配置、门禁或装配异常都在答案可见前回退 Legacy。
- Owner 在本地明确接受尚未完成真实配对采样的风险，批准 `primary`；示例配置仍全部默认关闭。

### 为什么这样设计
- “观测、选择、质量判断、发布批准”必须是四类独立事实；把它们压进一个开关会让失败原因和回滚不可审计。
- 原子块计划只保存 ID、计数和 reason code，原始文本仍归各层所有，因此未来可映射到 LangGraph node/state 而不引入共享可变 prompt。
- 人工批准是 Primary 必要条件，模型和自动 Gate 都不能替代业务风险接受。

### 核心链路 / 关键文件
- `apps/api/app/domain/context/budget.py`：安全预算编译。
- `apps/api/app/domain/context/assembly.py`：完整语义块确定性选择。
- `apps/api/app/domain/context/quality.py`：配对指标、质量门和 rollout 决定。
- `apps/api/app/application/context_quality_cutover.py`：运行态 Shadow/Canary/Primary 与 Legacy fallback。
- `apps/api/app/application/chat_service.py`、`answer_service.py`：同一 rollout 在 Memory/Evidence 两阶段消费。
- `docs/api/context_quality_cutover_v1.md`、`docs/decisions/2026-07-30-context-quality-cutover-v1.md`：合同、门禁和回滚。

### 验证证据
- 上下文预算与授权资源组合 focused 共 `71 passed`；后端全量 `1399 passed, 7 skipped`。
- 前端 Context Budget Trace 面板纳入全量 `63 files / 229 tests passed`；production build 通过。
- `python -m ruff check apps/api/app` 与 `git diff --check` 通过。
- 本地 `.env` 为 compiler/assembly/quality cutover 全开、rollout=`primary`、gate/owner/primary approval=true；examples 保持 false/shadow。

### 我必须理解的技术点
- required overflow 是显式风险而不是允许静默切片；完整 EvidenceItem 的 provenance/citation 边界不可拆。
- 同一请求不能让 Memory 走 Legacy、Evidence 走 budget-v1；rollout 决定必须在 Query Routing 生成一次并传递。
- 自动测试证明合同和回滚，不证明真实答案质量；配对采样与生产批准仍是独立 Gate。

### 当前边界与风险
- Owner 本地直接 Primary 是显式风险接受，不代表已经获得真实 Legacy/budget-v1 配对统计或生产批准。
- 普通 Trace 只记录预算、计数、drop reason 和采用路径，不保存 raw query、history、evidence 或 prompt。

### 60 秒面试表达
> 我把上下文优化从一个危险的“裁剪开关”拆成四个可审计决定：先用 ContextBudgetPlan 观察容量，再用原子装配计划完整保留或丢弃对话轮次和 EvidenceItem，然后用召回、完整性、引用正确率和延迟做配对质量门，最后由 Owner 批准 Shadow/稳定 Canary/Primary。Memory 与 Evidence 共用一次 rollout，任何异常都回退 Legacy。后端 1399 项、前端 229 项和 evaluation 50 项回归通过；本地 Primary 是 Owner 的明确风险接受，真实配对样本和生产批准仍单独保留。

## 2026-07-30｜授权上界内的确定性资源选择与多知识库 Evidence 合并

### 解决的问题
- 对话入口要求用户手工选单一知识库，未选择时又容易隐式使用第一个 KB；“用户可访问哪些资源”和“本次该查哪些资源”被混成同一事实。
- 直接让模型选择 KB 会形成第二授权源；在多个 KB 各自回答后再拼文本，又会丢失 index provenance、partial failure 和 citation 对应。

### 做了什么
- 建立角色过滤的 `AuthorizedResourceCatalog`，只从活动、可检索、版本可信的知识库生成请求级不可变资源快照；普通用户只见共享/自有资源，管理员按授权目录看全量。
- 定义 `ResourceSelectionPlanV1`，支持 `auto`、显式 `scoped` 和 `all_authorized`；按名称、领域、routing terms、entity types、description 和 priority 做确定性选择，自动最多 3 个、全授权最多 10 个。
- `AuthorizedScopeGrant` 继续决定最大允许范围，Selection 只能取子集；零信号采用有界 fan-out，显式 scope 无法使用时失败关闭。
- Execution 对选中 KB 做有界检索；Evidence 按稳定 ID 去重并保留每个资源/索引 lineage，单资源失败返回 limitation，全部失败才终止。
- `resource_selection` 作为安全 SSE 投影同步后端 schema、shared types、前端类型、parser 和测试；UI 默认 auto，并显示实际搜索/命中资源。

### 为什么这样设计
- 授权、可用目录、请求选择和实际执行是四个不同边界：Grant 给上界，Catalog 给当时可用快照，Selection 给本次子集，Evidence 证明实际访问。
- 确定性 selector 可复现、可回放、可测试，且不能覆盖订单号等业务槽位；模型将来只能提供建议，不能扩大 scope。
- 多资源结果必须在 Evidence 层合并，而不是在 UI 或答案字符串中二次映射 citation。

### 核心链路 / 关键文件
- `apps/api/app/application/authorized_resource_catalog.py`：角色/所有权过滤与资源快照。
- `apps/api/app/domain/agent_run/resource_selection.py`：版本化选择计划和确定性 selector。
- `apps/api/app/application/authorized_resource_routing_service.py`：Grant、Catalog 与选择计划组合。
- `apps/api/app/application/answer_service.py`：多 KB 有界检索、partial failure 和 Evidence merge。
- `apps/api/app/schemas/events.py`、`packages/shared-types/src/events.ts`、`apps/web/src/utils/sseParser.ts`：安全 SSE 单一合同。
- `docs/api/resource_selection_plan_v1.md`、`docs/migration/2026-07-30-authorized-resource-routing-primary-handoff.md`：边界、Primary 验证和回滚。

### 验证证据
- 资源目录、selector、service、scope request、多资源 merge、business router 和 SSE focused 纳入 `71 passed`。
- 后端全量 `1399 passed, 7 skipped`；evaluation `50 passed, 31 skipped`。
- 前端全量 `63 files / 229 tests passed`，production build 通过；SSE parser、对话 scope 设置和 Evidence 面板均有回归。
- `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 为本地 Primary 意图；example/YAML 安全默认 false，关闭并重启恢复旧单 KB 路径。

### 我必须理解的技术点
- “authorized”不等于“selected”；selector 只能收窄，重试、delta replan 和 partial failure 都不能扩权。
- active collection 与 index version 必须绑定到资源快照和 Evidence lineage，不能由下游根据 KB 名猜测。
- 实际搜索资源可以安全展示，未授权/隐藏资源的存在、名称和失败细节不能泄露。

### 当前边界与风险
- 自动化 Gate 已通过，但真实 `auto/scoped/all_authorized`、跨用户隔离、部分失败和生产 KB 扩围仍需 Owner 人工验收。
- 当前实现不支持文档/附件临时资源，也不做 LLM 资源选择或一轮 delta expansion；这些不能借“自动路由”顺带扩展。

### 60 秒面试表达
> 我把多知识库自动路由设计成授权链上的收窄步骤，而不是让模型决定权限。QueryEnvelope 和 RoutePlan 先拿到 AuthorizedScopeGrant，目录再冻结当前用户可见且有 active index 的资源快照，确定性 selector 根据名称、领域和实体信号选最多三个资源，显式全授权模式也有十个上限。Execution 只查选中子集，Evidence 按稳定 ID 合并并保留每个索引 lineage，单点失败受限继续、全部失败才终止；SSE 只暴露实际搜索/命中资源。后端 1399 项和前端 229 项测试通过，但跨用户攻击验证与生产扩围仍由 Owner Gate 控制。

## 2026-07-31｜文档 RAG 从被动 Shadow 到单次检索五层 Primary

### 解决的问题
- Execution/Evidence、Analysis 和 Delivery 已有类型化 Shadow，但都在 Legacy 答案完成后旁路运行；新链成功也不掌握用户答案，失败也不能阻止未治理自由文本交付。
- 多知识库结果若先合成一个虚假 index version，会破坏 provenance；若由新链重新检索，又会重复访问数据、放大延迟并使对比失真。

### 做了什么
- 新增 `FF_V2_DOCUMENT_RAG_PRIMARY_V1`，只切换 `doc` 路由；本地为 true，examples 为 false，关闭并重启恢复旧文档路径。
- 复用同一轮已授权检索，每个选中 KB 最多一次；按 `kb_id/index_version` 把已返回 Evidence 拆成同一 `ExecutionResultBatch` 的多个节点。
- 将既有 Execution/Evidence、Analysis 和 Delivery 纯合同包装为严格 Primary：Evidence、Claim、Citation 或 Delivery 任一关键闭包失败即拒绝，不生成 Legacy 自由文本。
- `AnswerViewModelV1` 成为唯一权威结果；`answer_delta` 和旧 `CitationsEvent` 只从同一 View/Citation Catalog 确定性投影。
- DB、Hybrid、Business、归因和报告路径保持不变，避免一次切换全部能力。

### 为什么这样设计
- 先转移结果权威、保留唯一数据访问，可以验证五层闭包而不引入第二次检索或一次性重写整个执行入口。
- Compatibility 与 Authority 分离：旧客户端仍收到文本/引用，但不能再形成第二套事实和 Citation 映射。
- Feature flag 控制真实行为边界，启动时强制校验 QueryEnvelope、ScopeGrant、资源路由、Evidence、Analysis、Delivery、SQLite 与 Trace 依赖。

### 核心链路 / 关键文件
- `apps/api/app/application/document_rag_primary_runtime.py`：严格 Primary 协调和兼容投影。
- `apps/api/app/application/chat_service.py`：单次检索后、旧答案生成前切入 Primary。
- `apps/api/app/application/execution_evidence_shadow.py`：多 KB Execution node 与 Governed Evidence。
- `apps/api/app/application/analysis_passive_shadow.py`：Verified Analysis 和唯一 Delivery View。
- `docs/migration/2026-07-31-document-rag-primary-cutover-handoff.md`：开关、依赖、人工验收和回滚。

### 验证证据
- 2026-07-31 当前工作树 focused `64 passed`；后端全量 `1425 passed, 7 skipped`；evaluation `50 passed, 31 skipped`。
- 前端全量 `63 files / 229 tests passed`；production build 通过。
- Ruff、`git diff --check` 通过；真实本地配置成功导入并构造 109 条路由。

### 我必须理解的技术点
- “使用五层组件”不等于“取得答案控制权”；Primary 必须在 Legacy 生成前闭合并定义失败语义。
- 多资源 provenance 属于每个 Execution result/Evidence item，不能用一个聚合版本覆盖。
- fail closed 只作用于启用的文档 Primary；开关关闭时恢复完整 Legacy，而不是在同一请求中静默降级。

### 当前边界与风险
- 当前仍是“旧 AnswerService 检索后包装 ExecutionResult”的迁移桥，检索尚未真正由 ExecutionPlan/PlanExecutor 发起。
- 真实单/多 KB、无证据、刷新、Trace、跨用户和开关回滚人工验收未执行；本地 true 不等于生产批准。

### 60 秒面试表达
> 我把文档 RAG 从“新链只做 Shadow”切成真正的五层 Primary，同时坚持单次检索。每个授权知识库最多查一次，结果按 KB 和索引版本进入 Execution，Evidence 做准入与充分性，Analysis 只生成 verified Claims，Delivery 产生唯一 Answer View；旧文本和引用只是同一视图的兼容投影。任何关键闭包失败都不回落未治理答案，关闭开关则完整恢复 Legacy。当前后端 1425 项、evaluation 50 项和前端 229 项测试通过，但真实跨用户与回滚验收仍保留为 Owner Gate。

## 2026-07-31｜Artifact-first 的五层运行时与 LangGraph-ready 边界

### 解决的问题
- 若直接把完整 Query、SQL、Evidence、Prompt 和工具调用塞入 LangGraph，会让 Graph 与 PlanExecutor 各自拥有 DAG，并把敏感 payload 写入普通 checkpoint。
- 未来 pause/resume、bounded replan 和受控写回需要宏编排状态，但领域合同不能依赖 `StateGraph`、`Command` 或 provider/checkpointer DTO。

### 做了什么
- 新增 `AgentRunStateV2/AgentRunStatePatchV2`：只保存 refs、hash、revision、lifecycle、next_action、预算和安全错误；Patch 绑定 expected revision、幂等键和 source node。
- Patch 应用器强制相邻层迁移、节点字段所有权、引用不变、预算不扩张、终态不可回退和最多一次 bounded delta。
- 新增 `RequestScopedArtifactResolver`：按 request/actor/run/runtime/scope/hash/type/TTL/容量校验完整 Pydantic Artifact，完成后按 run 显式释放。
- 定义 `FiveLayerNode/FiveLayerRuntime` Protocol 和 `CurrentFiveLayerRuntime` 参考实现；Macro 只调度五层与 persist/emit，Execution Micro DAG 仍由 PlanExecutor 独占。
- 本批不安装 LangGraph、不新增 flag、不接 Container/ChatService，不改变当前流量。

### 为什么这样设计
- 节点采用 `produce → resolver.put → validated ref → state patch`，避免 checkpoint 指向不存在或未校验的输出。
- State 与 Artifact 分离后，框架替换只需适配局部 Patch/条件边，不必改领域 DTO、SSE、Frontend 或 Citation 合同。
- 当前 Resolver 明确是进程内验证实现；在加密、审计、TTL、删除和 hash 校验的 Durable Store 获批前，不伪称可跨进程恢复。

### 核心链路 / 关键文件
- `apps/api/app/domain/agent_run/state_v2.py`：五层状态、Patch 和纯状态转换。
- `apps/api/app/application/artifact_resolver.py`：受治理请求级 Artifact 存取。
- `apps/api/app/application/five_layer_runtime.py`：框架中立节点/运行时端口。
- `apps/api/app/application/current_five_layer_runtime.py`：当前服务参考调度器。
- `docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`：Macro/Micro DAG、checkpoint 和恢复取舍。

### 验证证据
- Foundation 交接记录专项 `19 passed`；2026-07-31 收尾组合 focused `64 passed`。
- 后端全量 `1425 passed, 7 skipped`；Ruff 和 `git diff --check` 通过。
- 测试覆盖 state 生命周期、Patch 幂等/revision/owner、一次 Delta、Resolver 身份/scope/runtime/hash/type/TTL/容量和 transition 上限。

### 我必须理解的技术点
- `thread_id` 应等于 `agent_run_id`，不能用 session_id；会话记忆仍只在 Query Routing 读取一次。
- Scope 过期、Runtime 改变、Artifact 丢失或 hash/type 不一致都必须重新创建 AgentRun，恢复不能自动换更宽 Grant。
- persist/emit 未来进入可恢复 Graph 前需要幂等 Outbox，不能只靠 framework retry。

### 当前边界与风险
- `CurrentFiveLayerRuntime` 尚未装配真实五层节点或在线调用；项目没有 LangGraph 依赖和 durable checkpoint。
- Resolver 进程重启即丢失、不支持多实例，容量参数还需基于真实 Evidence/Delivery 压测。
- 当前 V1/V2 State 并存，未来迁移不能把 V1 checkpoint 静默解释为 V2。

### 60 秒面试表达
> 为了引入 LangGraph，我没有先把现有 Service 套进 StateGraph，而是先冻结框架中立边界。AgentRunStateV2 只保存 ref、hash、revision、预算和 next action；完整 Evidence、Analysis 和 Delivery 对象进入受 request、actor、ScopeGrant、runtime、hash、type、TTL 和容量约束的 Artifact Resolver。节点先保存 Artifact，再提交幂等 Patch；Graph 将来只做五层 Macro，Execution 内 DAG 仍由 PlanExecutor 独占。本批 64 项聚焦和 1425 项全量测试通过，但没有 LangGraph 依赖、Container 接线或 durable store，因此只称 ready foundation。

## 2026-08-11｜五层运营只读投影与版本化 BadCase 复核依据

### 解决的问题
- 五层运行事实散落在 Query Log、Audit、Span、Evidence、Comparison 和 Shadow Store，前端若自行拼接会形成第二套权威与脱敏规则。
- 旧 BadCase 的自由 metadata 没有 reviewer、revision 和可靠关联，无法证明人工结论基于哪次请求与哪版复核。

### 做了什么
- `OperationSnapshotV1` 以后端白名单只读投影固定五层的 status、authority、安全 metrics、artifact refs 和 availability；Query Log 是锚点，可选源缺失只形成 `partial/legacy_only/not_recorded`。
- BadCase 在既有 `metadata_json["governed_review_link"]` 保存版本化小合同；内存/SQLite 原子检查 revision，服务端绑定 reviewer 和时间，终态动作要求当前 revision，并继续经过 frozen-eval 隔离门。
- Operation Snapshot 仅由真实管理员会话读取；不返回 Query、答案、SQL、Prompt、客户行、Replay payload 或自由 metadata，也不调用检索、LLM、数据库工具或 Delivery。

### 为什么这样设计
- 控制面是现有权威记录的安全消费端，不是第六业务层；Shadow 有记录不等于 Primary 已切流。
- 小规模 revisioned 合同可以复用现有 JSON 持久化缝隙，但必须有闭合字段、乐观并发、旧 DTO 脱敏和 payload-free 动态关联。

### 核心链路 / 关键文件
- `apps/api/app/application/operation_snapshot_service.py`：五层安全聚合与可用性语义。
- `apps/api/app/domain/observability/operation_snapshot.py`：闭合合同、枚举和白名单。
- `apps/api/app/application/badcase_review_link_service.py`：revision、reviewer、关联和隔离门。
- `apps/api/app/infrastructure/persistence/sqlite_badcase.py`：原子 revision 持久化。
- `docs/api/{operation_snapshot_v1,badcase_review_link_v1}.md`：API 与安全边界。

### 验证证据
- Operation Snapshot 历史定向 `60 passed`，前端定向 `15 passed`；BadCase B1 合同及相邻回归 `26 passed`。
- 2026-08-11 收尾后端全量 `1542 passed, 7 skipped`；前端 `69 files / 253 tests`；Evaluation `51 passed, 31 skipped`。
- 实现提交：`025bdec`；安全审计未发现 Critical/High/Medium 问题。

### 我必须理解的技术点
- `status` 描述阶段结果，`authority` 描述结果是否影响用户交付，`availability` 描述观测来源能否读取，三者不能互相推断。
- Query Log 保留窗口外的统一快照需要 Durable Operations Index，不能用全表扫描冒充。
- `promoted` 只代表训练候选，不代表进入 frozen eval、通过 Release Gate 或上线。

### 当前边界与风险
- Operation Snapshot Batch A 已提交但未推送，生产合并与后续批次仍需 Owner Gate。
- BadCase B3 的管理员 API、Feature Flag、审计写入和前端尚未接入，当前不能宣称新复核运行能力已启用。

### 60 秒面试表达
> 我没有让运营台直接并行读取底层 Store，而是在后端做了 payload-free 的五层快照：每层同时给出状态、Primary/Shadow/Legacy 权威性和可用性，缺数据就显式 partial，不伪造成成功。人工质量闭环则把版本化复核链接放进既有 BadCase JSON，用 revision 防覆盖、服务端绑定 reviewer，终态提升仍通过 frozen-eval 隔离。这样控制台不是第六运行层，也不会复制 Evidence 或评测事实；全量后端 1542 项和前端 253 项通过，B3 写入入口仍保留在 Owner Gate。

## 2026-08-11｜活动索引门禁与 Document Primary 失败终态闭环

### 解决的问题
- “已授权知识库”被误当成“当前可检索资源”，无活动索引的 KB 被送入 Document Primary；全部检索失败后，SSE ErrorEvent 又被固定 DoneEvent 投影成完成态空答案。
- 精确合同/订单锚点可能被语义 reranker 的 Top-K 预算挤掉，外部 embedding 不可用时失去本可确定性命中的本地证据。

### 做了什么
- Authorized Resource Catalog 只把活动 `index_version` 纳入 Document Primary；`scoped/all_authorized` 目录不完整时 fail closed，`auto` 仅在明确命中活动资源时忽略无关未就绪 KB。
- 全部资源失败抛 `AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE`，部分失败保留剩余 Evidence；客户端 ErrorEvent 是业务终态，DoneEvent 只关闭流。
- 精确标识符采用 exact-first 和稳定源行顺序，语义检索只作回退；Evidence/Trace 保留版本 lineage 和安全失败计数。

### 为什么这样设计
- 授权只定义最大范围，Catalog 和活动索引继续收窄本次候选；不能通过 Legacy fallback、混合 embedding 维度或未验证答案掩盖不可用。
- 传输终止与业务终态必须分开；失败一旦确认，后续协议收尾事件不得把状态回退为成功。

### 核心链路 / 关键文件
- `apps/api/app/application/authorized_resource_catalog.py`：活动索引候选资格。
- `apps/api/app/application/answer_service.py`：多资源部分/全部失败语义。
- `apps/api/app/domain/retrieval/{identifiers,planner,selection}.py`：精确标识符优先。
- `apps/web/src/stores/dialogue.ts`：ErrorEvent/DoneEvent 单调状态机。
- `docs/migration/2026-08-10-live-document-retrieval-recovery-handoff.md`：运行事实和回滚。

### 验证证据
- 历史修复聚焦后端 `44 passed`、前端 `45 passed`；2026-08-11 全量 Gate 同上。
- 当前运行库只有 `xlsx-v2` active：91 chunks、`zhipu:embedding-3`、2048 维；PDF 无活动版本。

### 我必须理解的技术点
- 可检索资格至少要求授权、active index、匹配的 embedding fingerprint 和可用 provider；任一缺失都不能靠“库存在”推断。
- 精确业务标识符描述的是有界逻辑行集，应先确定性召回再进入展示预算，不能和普通语义候选同权竞争。

### 当前边界与风险
- PDF 必须由 Owner 选择继续使用智谱或切换本地 BGE 后从原始文件重建；2048/512 维向量不能热切复用。
- 关闭 `FF_V2_DOCUMENT_RAG_PRIMARY_V1` 可恢复旧文档路径，但不能绕过 RBAC、授权范围和 Evidence 验证。

### 60 秒面试表达
> 我处理的不是一个特殊问句，而是一条跨层故障：授权目录把无活动索引的库选进 Primary，全部检索失败后后端发 error，前端又被 done 改成“完成但没答案”。修复后授权仍只是上界，Catalog 必须绑定 active index；部分失败保留证据、全部失败类型化；前端把 error 设为单调终态。精确合同号还走 exact-first，不再被语义 Top-K 挤掉。当前全量后端 1542 项、前端 253 项通过，但 PDF 因无活动索引继续明确失败，等待 Owner 选择 embedding 重建方案。

## 2026-08-11｜按层孵化报告 Skill 与真实浏览器展示门禁

### 解决的问题
- 单个“报告 Agent”若同时规划数据、分析、创建 Citation 和渲染文件，会跨越 Execution/Analysis/Delivery，并在迁移 LangGraph 时形成第二编排器。
- 功能页面和录屏若依赖 Mock、假空态或人工修库，只能证明界面存在，不能证明企业链路可复现。

### 做了什么
- 新增 `plan-report-requirements`、重构 `consulting-analysis`、新增 `deliver-enterprise-report`，分别只输出有界需求、Evidence-bound candidates 和确定性交付计划。
- 用三种合成冻结 ReportSnapshot 复用正式 renderer 生成 HTML/PDF/XLSX、截图、manifest 和 hash，覆盖完整、受限、图表降级。
- 用类型化 `ShowcaseScene[]` 驱动真实登录、旗舰链路、全路由 Tour、讲解资产和运行审计；预检检查 admin、active index、关键开关、Release provenance、Playwright 与 FFmpeg。

### 为什么这样设计
- 先验证关闭输出形状、失败语义和越层禁令，再批准运行时 DTO/Port/Feature Flag；Skill 或 Graph 都不获得隐藏数据访问。
- 演示工程沿用发布工程标准：真实认证、单一场景源、fail-closed 预检、媒体完整性和产物 hash。

### 核心链路 / 关键文件
- `.agents/skills/{plan-report-requirements,consulting-analysis,deliver-enterprise-report}/`：三层能力合同。
- `apps/api/scripts/report_skill_visual_audit.py`：确定性合成视觉审计。
- `apps/web/e2e/showcase/`、`scripts/showcase/`：真实浏览器、运行审计与媒体流水线。
- `docs/showcase/fde-demo-final-acceptance.md`：声明、证据和发布边界。

### 验证证据
- 三个 Skill 校验通过；报告 manifest=`PASS`，23 个制品、3 份 PDF 9/9/8 页。
- Showcase 合同 `13/13`；真实浏览器旗舰与 Tour 各 1 passed，runtime audit 0 issues；视频解码、抽帧和 SHA-256 通过。
- 前后端、Evaluation、Ruff、ESLint、类型/构建与 PowerShell AST 门禁全绿。

### 我必须理解的技术点
- Analysis 只提出 Evidence-bound candidates，只有确定性 Claim 验证后的结果才能交给 Delivery；Delivery 不能创造事实、计算、范围或 Citation。
- 合成审计用于验证表达和降级，不代表真实经营结果；真实浏览器展示也不等于正式 Release 已激活。

### 当前边界与风险
- Report Skills 未注册运行时 Capability、未发布 DTO/Port、未加 Feature Flag，也未完成 Owner 手工质量验收。
- Showcase 面试展示通过但正式 Release 仍受 provenance Gate 阻止；主片实际 4 分 31 秒，与 8～12 分钟设计目标需统一。

### 60 秒面试表达
> 我没有把报表做成一个跨层超级 Agent，而是先拆成 Execution 的证据需求、Analysis 的证据绑定候选和 Delivery 的确定性版式三个 Skill；再用同一冻结快照生成 HTML、PDF、XLSX，连缺失指标和图表降级都作为正式审计场景。展示侧也不做 Mock：Playwright 从真实登录走经营分析、知识证据、Citation 和五层 Trace，运行审计捕获 5xx 与前端异常，视频再过编码、解码、抽帧和 hash 门禁。面试展示已通过，但 Skill 运行时接线和 Release provenance 仍明确未完成。

### 2026-08-12 补充｜受治理叙事进入真实 ReportSnapshot
- 新增 `ReportNarrativeSnapshotV1`，把 Verified Summary/Finding 的文本、Claim、Citation、Evidence、Data View 和文本 hash 原样投影到报告边界；Delivery 只安排语义位置，renderer 不总结、不计算、不调用模型。
- `ReportDeliveryFinalizerV1` 负责持久化和 Answer View 终态：成功后 `pending -> ready` 并写入真实 report ID/hash，失败降级 artifact、记录审计但保留文本回答；同 ID 不同内容 hash 失败关闭。
- `FF_V2_GOVERNED_REPORT_NARRATIVES_V1` 代码/示例默认 false，本地验证 true，依赖 Delivery View Model，关闭后恢复旧单段 narrative；Alembic `20260812_0022` 只增加可回滚的 typed narrative JSON 列。
- 三个合成治理快照的 HTML/PDF/XLSX manifest 为 PASS，完整/受限/图表降级 PDF 均为 5 页；这证明真实 renderer 接缝与降级表达，不代表生产数据或 Owner 内容质量验收。
- 边界：这关闭了 Analysis/Delivery 到 ReportSnapshot 的一段真实接缝，但三个报告 Skill 尚未整体注册为运行时 Capability，Owner verification、迁移最终验证和全量 Gate 仍未完成。

## 2026-08-12｜Document Normalization v1 原子摄取与可检索性证明

### 解决的问题
- 解析、标准化、TableFact 构建和索引写入挤在一个编排器中；“写入完成”不能证明文件已在当前授权查询范围内可检索。
- 文件替换或 staging rebuild 中途失败可能破坏旧 vectors/facts/job；候选 TableFact 提前进入 active 仓库还会制造跨版本事实。
- XLSX 宏、外链、公式、隐藏 Sheet 和压缩炸弹需要 fail-closed 资源边界，但第三方 Agent Skill 不能成为生产 API 依赖。

### 做了什么
- 冻结唯一主链：`Parser -> DocumentNormalizer -> Evidence Builder -> Atomic Publisher -> Retrieval Verifier`；raw SHA-256 保持唯一内容身份。
- Atomic Publisher 对同文件 vectors/facts 原子替换并保留旧派生备份；替换 API 同步恢复旧 raw、job 和质量统计。
- staging facts 写入 `sha256(index_id)` 版本 sidecar；activate 前校验 schema/hash/count/KB/file/fact_id 和冻结的 job/file/content/raw/enabled 源快照，漂移或路径逃逸拒绝切换。
- Retrieval Verifier 对目标 collection 执行真实查询并强制 `kb_id + file_id + enabled`；zero hit 使 rebuild 失败，旧 active index 保持不变。
- XLSX 始终执行 ZIP member、解压规模、压缩比、Sheet/行/列和单元格上限；增强开关只增加不执行公式/宏、不跟随外链的本地安全画像。

### 为什么这样设计
- 完成状态必须同时证明结构已标准化、派生数据可补偿发布、真实查询能命中；否则只能是 `pending_activation` 或 `failed`。
- 候选与活跃事实隔离后，索引版本才真正绑定 vectors 和 TableFacts；激活检查的是冻结来源，而不是重新猜测当前文件集合。
- 第三方 Skill 可以贡献检查思路，但生产实现必须受仓库合同、Feature Flag、权限、脱敏和回滚约束。

### 核心链路 / 关键文件
- `apps/api/app/domain/ingestion/normalization.py`：统一标准化合同与版本。
- `apps/api/app/application/ingestion_evidence_builder.py`：纯 Evidence/TableFact 构建。
- `apps/api/app/application/ingestion_index_publisher.py`：原子替换与补偿。
- `apps/api/app/application/ingestion_retrieval_verifier.py`：带 scope 的真实检索证明。
- `apps/api/app/domain/ingestion/xlsx_normalization.py`：XLSX 安全画像与资源门禁。
- `docs/decisions/2026-08-12-document-normalization-v1.md`：状态、激活与回滚边界。

### 验证证据
- 实施记录确认 Normalizer、Builder、Publisher、Verifier 有独立合同测试，并覆盖增强开/关、资源门禁、replace 回滚、ready/pending_activation、rebuild zero-hit、sidecar 完整性、源漂移、路径逃逸、KB 级事务和 activation 补偿。
- `FF_V2_ENHANCED_XLSX_NORMALIZATION` 默认/示例 false、本地 true，四面镜像与真实 parser boundary 有测试。
- 2026-08-12 没有留存可回读的完整 pytest 数字；提交前仍需复跑全量 Gate，不能把测试目录存在写成全绿。

### 我必须理解的技术点
- `ready` 是当前 query collection 的真实可检索事实；候选 collection 已验证但尚未激活时只能是 `pending_activation`。
- 应用层补偿覆盖可捕获异常，不等于跨 vectors/facts/job/registry 的 ACID；硬崩溃需要 activation journal/reconciliation。
- Parser/Normalizer 版本和安全计数用于审计，不应演化成与 raw SHA-256 竞争的第二内容身份。

### 当前边界与风险
- 本地开关 true 需要 API 重启才生效；关闭只撤增强画像，资源安全门禁、统一主链、原子发布和真实检索验证不可绕过。
- 真实客户 XLSX/PDF 扩围、硬崩溃自动收敛、完整 Gate 和提交仍未完成。

### 60 秒面试表达
> 我把文档摄取从“解析后写向量”重构成可证明的发布链。Parser 只恢复来源结构，Normalizer 统一表格与续表，Evidence Builder 不写存储，Publisher 原子替换同一文件的 vectors 和 facts，最后用带 KB、文件和启用过滤的真实查询决定 ready。staging facts 进入版本 sidecar，激活前对冻结的内容 hash、raw hash 和启用状态做漂移检查；替换失败恢复旧 raw、job 和派生数据。XLSX 的宏、外链、公式和压缩炸弹风险由本地 fail-closed 规则处理，第三方 Skill 不进入生产依赖。当前合同和专项覆盖已形成，但跨存储硬崩溃仍需 journal，全量 Gate 和提交保持未完成。

## 2026-08-13｜Query Understanding Brain v1 与单一受治理聊天入口

### 解决的问题
- 共享回答模型同时承担语义理解，难以稳定表达复合 Goal、澄清、不支持和零工具直答；模型候选还可能被误当成可执行决定。
- 前端在 `/api/chat` 前调用 workspace route / analytics probe，会形成第二路由器，先于服务端 RoutePlan 截停或改写请求。

### 做了什么
- 在 Query Routing 接入专用 GLM-5.1 structured candidate；模型只输出闭合意图、Goal 候选、缺失信息和置信度，不得输出 SQL、工具参数、资源 ID、角色或权限。
- 由纯 `QueryHandlingPolicy` 按“禁止/授权 -> 确定性槽位 -> Goal 与执行适配能力 -> 模型候选”裁决 `route / route_composite / governed_plan / unsupported / clarify / reject / direct_answer_no_tools`。
- 统一交互式聊天入口：每个问题只提交一次 `/api/chat`，`workspace_mode` 只表达偏好；GoalRouting、ScopeGrant、RoutePlan 和 LegacyExecutionIntent 仍是唯一执行决定者。
- 普通知识与闲聊走零业务工具直答；因果解释在没有受治理能力时明确不支持，不伪装成描述性分析。

### 为什么这样设计
- 模型擅长解释多样表达，系统擅长裁决权限、注册能力和确定性事实；两者通过 typed candidate 分离，既提升理解力又不转移执行权。
- 客户端预检只要能终止请求，就已经是权威路由。删除第二判断后，记忆、授权、澄清与 Trace 才能绑定同一 QueryEnvelope。
- 失败显式化比隐藏回退更安全：依赖缺失时 Container fail closed，provider timeout/非法 JSON 不能进入业务执行，未知能力返回 unsupported。

### 核心链路 / 关键文件
- `apps/api/app/domain/query_routing/query_handling_policy.py`：七种确定性处置。
- `apps/api/app/application/goal_routing_service.py`：候选到 Goal/Scope 的受治理边界。
- `apps/api/app/infrastructure/llm/factory.py`：专用理解 provider 与启动依赖门禁。
- `apps/web/src/api/business.ts`：单次 `/api/chat` 提交。
- `docs/migration/2026-08-13-query-understanding-brain-v1-handoff.md`：开关、回滚、测试与真实 provider 边界。

### 验证证据
- 冻结合同 `61 passed`；RoutePlan + Query Routing + Understanding `76 passed`；受影响后端 `188 passed`；定向 GLM/config 最后一轮 `28 passed`，ruff 与 py_compile 通过。
- 12 个真实 GLM-5.1 语义场景均曾各自通过；同一限速批次为 `9/12 PASS`，3 个 timeout 单次复核通过，不能宣称批次稳定性全绿。
- 全量后端为 `1554 passed, 5 skipped, 2 failed`；失败来自 README/package-lock 仍为 0.2.3 的发布元数据漂移，不是理解链断言失败。
- 实现提交 `46dffd2`；`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1` 与 `FF_V2_UNIFIED_CHAT_INGRESS_V1` 本地 true、示例 false，关闭后重启 API 可回滚。

### 我必须理解的技术点
- typed candidate 不是 RoutePlan；确定性业务标识符约束相关 Goal，但不能吞掉复合请求的其他目标。
- `direct_answer_no_tools` 只能覆盖不依赖企业私有证据的公开常识/闲聊，且必须证明业务工具为零。
- 实际 provider 单条通过、冻结 JSONL 门禁和生产延迟 SLA 是三类不同证据，不能互相替代。
- 统一入口关闭时，旧客户端仍可使用兼容 API，但统一 UI 不能静默恢复双路由。

### 当前边界与风险
- 因果解释、外部市场知识和资源自动选择仍不在 V1；不能让模型自行补齐未注册能力。
- Provider retry 保持 0，超时安全闭锁；同批 12/12 稳定性仍待 owner 验收。
- `v0.2.4` 发布元数据尚有 README/package-lock 漂移，修复并复跑全量 Gate 前不能称 main deployable。

### 60 秒面试表达
> 我把 GLM-5.1 放在 Query Routing 的候选层，而不是让它直接选工具。模型只负责理解单目标、复合目标和缺失信息；确定性策略按授权、业务槽位、Goal Registry 和执行适配能力输出七种处置。前端原本还会先调 analytics/workspace 预检，实际上形成第二路由器，我把它收敛成每次只发一次 `/api/chat`，所以记忆、权限、澄清和 Trace 都绑定同一 QueryEnvelope。受影响后端 188 项通过，12 个真实语义场景都曾通过，但同批还有 3 次 provider timeout，我明确把它保留为稳定性 Gate，而不是包装成全绿。

## 2026-08-14｜Versioned Entity Registry v1：管理态、不可变发布与请求级过滤闭环

### 解决的问题
- 静态实体表无法安全支持管理员维护，也不能证明解析、授权与执行过滤使用同一版本；直接读取草稿会让半成品进入在线请求。
- 实体匹配若被当成授权，模型候选或别名可能绕过来源、逻辑字段和行列控制，退化成无过滤查询。

### 做了什么
- 建立草稿、确定性校验、不可变 release、活动指针与审计四类状态；SQLite trigger 禁止发布记录更新/删除。
- 完整 `source_binding_version` 同时绑定请求可见来源目录与活动实体投影；已开始请求继续使用固定快照，历史版本不可恢复时 fail closed。
- Query Routing 做确定性最长非重叠匹配，ScopeGrant 收窄实体/来源；Execution compiler 只输出已批准逻辑绑定，不暴露物理表、列、SQL 或凭据。
- 增加管理员 API 与 `/admin/dictionaries` 页面、历史版本 CAS 激活、feature flag 回退和冻结 E2E；当前字段目录故意使用 deny-all。

### 为什么这样设计
- 管理态需要可编辑，运行态需要不可变；发布指针是二者唯一交界，草稿不能成为隐形运行配置。
- “识别出实体”只是语义事实，不是访问授权；版本、ScopeGrant、approved field、connector 参数化过滤和 Evidence 必须逐层收窄。
- 控制面可以先完成并自动化验证，生产数据面仍由 Owner 业务语义和真实 connector Gate 控制。

### 核心链路 / 关键文件
- `apps/api/app/application/entity_registry_service.py`：草稿、发布、激活、审计与幂等。
- `apps/api/app/application/versioned_scope_registry_provider.py`：请求级活动快照与完整版本固定。
- `apps/api/app/domain/entity_registry/execution_bindings.py`：授权交集与逻辑过滤合同。
- `apps/api/app/application/entity_execution_filter_compiler.py`：connector-neutral 过滤编译。
- `apps/api/alembic/versions/20260813_0023_entity_registry_v1.py`：四表与发布不可变 trigger。
- `docs/migration/2026-08-14-versioned-entity-registry-v1-handoff.md`：配置、迁移、Gate、上线和回滚边界。

### 验证证据
- Batch 9 E2E `9 passed`；迁移/持久化/发布元数据 `31 passed`。
- 后端 `1641 passed, 5 skipped`；Evaluation `107 passed, 31 skipped`；前端 `64 files / 232 tests passed`；生产构建 2596 modules。
- Ruff check/format 与 `git diff --check` 通过；实现提交 `05cff93`。

### 我必须理解的技术点
- `entity_content_version` 不能替代完整 `source_binding_version`；Entity Registry release ID 也不是系统 RuntimeSnapshot release manifest ID。
- 活动版本切换只影响新请求；旧请求不能用当前版本冒充固定历史版本。
- 当前 `DenyAllEntityRegistryFields` 不是缺陷，而是 Owner 尚未批准真实字段时的安全默认。

### 当前边界与风险
- 真实 PP/牌号语义、来源、字段、match value、销售/物流 connector 和首个生产 release 均待 Owner Gate。
- 运营回滚应激活历史 release 或关闭 `FF_V2_ENTITY_REGISTRY_V1`，不得用 Alembic downgrade 删除治理状态。
- 前端 ESLint 仍有无关既有债务；不影响当前 Vitest/构建通过，但需独立维护。

### 60 秒面试表达
> 我没有把实体字典做成运行时直接读的可编辑表，而是拆成草稿、纯校验、不可变发布和活动指针。QueryEnvelope 固定完整来源/实体版本，模型只提候选，确定性匹配后还要过 ScopeGrant、Owner 批准字段和 connector 参数化过滤；真实字段目录目前默认 deny-all。这样管理员能维护，在线请求却不会读半成品或中途漂移。后端 1641 项、Evaluation 107 项、前端 232 项通过，但生产实体映射和数据库适配仍明确留在 Owner Gate。

## 2026-08-15｜Knowledge Base Release Snapshot v1：不可变发布、请求固定与 Batch 1 基础

### 解决的问题
- 现有文件、向量索引、table facts 和画像分别表达“当前状态”，没有一个不可变聚合版本可以复现历史回答或安全回滚。
- 资源选择记录一次 index 后，检索阶段若再次解析 active index，会让同一请求跨版本漂移；旧 `kb_default` fallback 还可能掩盖绑定缺失。
- `create_all()` 若继续用于已有数据库，会把缺 migration、错 revision 和结构漂移伪装成可启动状态。

### 做了什么
- 经 Owner Gate 冻结稳定 `document_id`、不可变 DocumentRevision/ContentVersion、不可变 KnowledgeBaseRelease、可变 active pointer 和 append-only ActivationEvent。
- Release 精确绑定同一 KB 的 content manifest、document index、versioned table-fact index、approved profile 与共享 profile-index membership；同请求混合 migrated/legacy KB 明确拒绝。
- Batch 1A 提供严格 Pydantic 合同、确定性 canonical hash 和 Port；Batch 1B 提供 SQLite store、`20260815_0024/0025` 迁移与完整性约束，不接 Container 或流量。
- `init_db()` 仅对真正空库执行 bootstrap；已有库的 Alembic revision、表或列不匹配时 fail closed。旧 `IndexVersionRegistry` 只能管理 `legacy-index-version.v0`。

### 为什么这样设计
- 历史事实与当前运营选择必须分离：Release/manifest 不可变，活动选择通过指针和事件表达，回滚不修改历史。
- 请求快照不是活动指针的别名；它必须在 ScopeGrant 后生成并传到所有下游，禁止第二次解析当前版本。
- 数据库结构是否与代码匹配是启动前置条件，不应由 ORM 在运行时悄悄修补。

### 核心链路 / 关键文件
- `apps/api/app/domain/knowledge_base/{documents,releases,snapshots,change_jobs,ports}.py`：版本、状态与 Port。
- `apps/api/app/infrastructure/persistence/sqlite_knowledge_base_version_store.py`：Batch 1 SQLite store。
- `apps/api/alembic/versions/20260815_0024_schema_bootstrap_integrity.py`、`20260815_0025_knowledge_base_release_schema.py`：schema 完整性与 Release 持久化。
- `docs/decisions/2026-08-15-knowledge-base-release-snapshot-v1.md`、`docs/api/knowledge_base_release_snapshot_v1.md`：权威语义与合同。

### 验证证据
- Batch 0 既有主链定向回归按文件隔离运行共 `54 passed`；首次合并运行的 36 errors 来自 Windows basetemp ACL，不是断言失败。
- 2026-08-15 收尾实跑 Batch 1：合同 `18 passed`、迁移 `9 passed`、store `12 passed`，合计 `39 passed`。
- Alembic 唯一 head 为 `20260815_0025`；`git diff --check` 通过。
- 当日无提交、未跑后端/前端/Evaluation 全量 Gate，因此当前只证明 Batch 1 聚焦边界。

### 我必须理解的技术点
- 稳定 document identity、内容版本、派生索引版本、聚合 Release 和请求快照是不同层级，不能用一个 `version` 字段代替。
- active pointer 只决定新请求应选哪个 ready Release；请求一旦固定，后续发布或回滚都不能改变它。
- Release ready 必须有精确 document/table-fact/profile 版本；只有 document index 的“活动”状态不足以支持 Citation 复现。
- empty-only bootstrap 是开发便利，不是 migration 替代品；已有数据库只能通过 Alembic 演进。

### 当前边界与风险
- Batch 2～7 的写路径、builder/validator、CAS activation、授权后 snapshot pinning、实时安全复核、Evidence/Citation lineage、保留/GC 均未完成。
- `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 尚未创建或接入真实边界；现有 KB 只是 baseline 候选，逐库 hash/manifest/index/profile 验证前不得自动发布。
- （2026-08-21 已解决）根 `AGENTS.md` 当时仍保留四层表述；现已与 Owner 确认的五层权威同步，当前唯一主链为 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。
- 当前实现仍在大规模未提交工作树中；聚焦 39 项通过不等于可合并或可发布。

### 60 秒面试表达
> 我把知识库从可变的“当前文件与当前索引”提升成不可变发布模型：稳定 document_id 下保留 Revision 和 ContentVersion，一个 ready Release 精确绑定内容清单、文档索引、table-fact 索引和画像版本；激活只做 CAS 指针切换并追加事件。数据库侧也改成只有空库能 bootstrap，旧库 revision 或结构漂移直接 fail closed。Batch 0 有 54 项定向回归，Batch 1 合同、迁移和 store 有 39 项通过；但请求固定、实时复核和真实 baseline 仍在后续批次，所以没有把 schema 完成说成能力上线。

### 2026-08-16 补充｜Batch 2～5 候选发布、原子激活与请求固定
- Batch 2 将管理写入统一为 `Revision Blob -> Document/Revision -> ContentVersion manifest -> ChangeJob`；内容寻址 Blob 不覆盖，数据库事务失败最多留下无引用对象，删除只 tombstone，不物理破坏历史。
- Batch 3 从 ready ContentVersion 构建成对 document/table-fact 候选索引和人工批准 ProfileIndex；Release Validator 重开真实 artifact，拒绝 hash/count、文档集合、embedding、profile member 或安全状态漂移。
- Batch 4 用可信 authorizer + `BEGIN IMMEDIATE` + pointer/row-version CAS，在同一事务写 active pointer、ActivationEvent 与安全审计；回滚是重新激活历史 ready Release，仍须重验当前完整性与权限。
- legacy baseline 采用逐库 `validate -> 人工审阅 plan_hash -> explicit apply`，只导入 Document/Revision 1/ContentVersion 1，不复制旧 vectors/TableFacts，不创建 Profile/Release，也没有 bulk `--all` 写模式。
- Batch 5 在 ScopeGrant 后一次捕获完整 KB snapshot；检索只消费 pinned artifact，禁止二次解析 active index、模型扩大 KB scope 或回退 `kb_default`。checkpoint/Trace 只保存 payload-free ref/hash/count。
- 本地只读审计：`PP/xlsx/xls和xlsx/知识库` 仅为内容 baseline 候选；`kb1/pdf` 因 raw/job/hash 漂移阻断；`smoke/word` 删除且为空。379 条 legacy TableFact 无版本、没有人工批准 Profile，因此真实完整 Release 数仍为 0。
- 聚焦验证：Batch 2 `165 passed`、Batch 3 `69 passed`、Batch 4 `55 passed`、Batch 5 `108 passed`，合计 `397 passed`；Alembic check/head、Ruff check/format 与 diff check 通过。
- 全量边界：后端 `2002 collected / 1987 passed / 5 skipped / 10 failed`。10 项均因无 snapshot 时仍把新 `snapshot_ref` 参数传给旧 Retrieval fake，说明 optional 值并不自动保证调用形状兼容；修复并全量复测前不可合并。
- 开关：`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 与 `FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING` 本地 true、示例 false；当前真实 KB 全为 legacy，未执行 baseline apply、Release 激活或真实流量验证。

### 2026-08-17 补充｜控制面收口与隔离 XLSX 基线试点
- 修复 legacy 调用形状：只有实际存在 pinned snapshot 时才向 Retrieval Port 增加 `snapshot_ref` 等新参数；无快照路径保持旧 kwargs，昨日 10 项兼容失败对应组合现为 `25 passed`。
- 增加受授权的 Profile、索引和 Release 显式操作面（API/CLI），保持“不自动激活”；工作流/API/容器/Builder/Validator `120 passed`，CLI 与持久化安全 `46 passed`。
- 默认库保持 `20260816_0026`、完整性正常、外键错误为 0；根 `.env` 的 Release pipeline、snapshot pinning、Document Primary、Delivery 与 governed narratives 均为 false，运行态是 `legacy-safe`，但 local YAML、文档或配置断言仍存在 local-on 漂移。
- `xlsx` 试点从 pre-0026 一致备份恢复到隔离的应用代码快照并升级到 0026；只导入一个 Document、一个 Revision 1、一个 ready ContentVersion 1 与 manifest，重复 apply 返回同一版本，默认数据库 hash 和 legacy 索引/TableFact/job 均未变化。
- 隔离不能只改 `DATABASE_URL`：raw、revision、candidate 与 artifact 根目录由应用位置派生，因此验证环境必须同时隔离应用代码目录和全部派生产物根。
- 试点停在 Owner Profile Draft 语义 Gate；尚未重建 versioned document/table-fact index、批准 ProfileVersion/ProfileIndex、构建或激活 Release，也未开始 semantic auto-routing。
- 当日较晚测试重命名后，冻结验收 JSONL 仍引用旧 pytest NodeID，当前结果为 `8 passed, 2 failed`；15:xx 代码变更后也未再跑后端和前端全量，因此工作树不可称为可合并或可发布。

## 2026-08-18｜授权语义选库与跨库 Evidence 融合主链 v1

### 解决的问题
- 词法资源排序不能稳定把自然语言问题缩小到最相关的 1～3 个知识库；不同向量索引的 raw score 又不可直接比较。
- 语义模型若直接生成 ResourceSelectionPlan 或读取全局 KB，会绕过 ScopeGrant、请求固定与唯一 Citation 映射。

### 做了什么
- 用人工批准的安全 Profile 构建不可变语义索引，只包含逻辑 ID、名称、说明、routing terms、business domains 和 entity types，不包含正文、ACL、collection、backend ref 或凭据。
- 在授权目录和显式 scoped 交集内语义召回；单候选确定性直选，多候选只允许一次严格结构化重排，最终仍由 `AuthorizedResourceSelector` 生成唯一计划。
- 对最多 3 个 pinned KB 有界并行检索，按各库内部 rank 使用固定 `k=60` 的 RRF；融合后只产生一个 EvidencePack 和既有 canonical Citation 投影。
- 继续复用现有 ChatService、ResourceSelectionTrace、SSE 和前端 selected/searched/hit 展示，没有新增 Shadow、Comparison、Canary 或第二条检索链。

### 为什么这样设计
- 语义相关性只能缩小授权范围，不能授予访问权；`selected ⊆ eligible ⊆ grant` 与 scoped 硬上限必须先于模型结果。
- 跨库只比较 rank，避免把不同 embedding、dense/sparse 或 reranker 的 raw score 当成同一量纲。
- 开发完成与发布验收分离：主链功能可用不代表真实第二 KB、真实 provider、回滚演练或生产切流完成。

### 核心链路 / 关键文件
- `apps/api/app/application/knowledge_base_profile_semantic_index.py`：安全 Profile artifact 重开与授权子集搜索。
- `apps/api/app/application/knowledge_base_semantic_selector.py`、`knowledge_base_reranker.py`：候选排序与受控重排。
- `apps/api/app/domain/evidence/rank_fusion.py`、`answer_service.py`：跨库并行与 RRF Evidence 融合。
- `docs/decisions/2026-08-18-authorized-semantic-kb-routing-v1.md`：边界、失败语义和延期项。

### 验证证据
- 语义主链相关聚焦 `109 passed`；合成双授权 KB 与一个未授权画像证明未授权 KB 不进入重排、检索或公开 Trace/Citation。
- 前端全量 `65 files / 246 tests passed`，生产构建 2602 modules；无需修改公开事件五面。
- `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` 代码、根 `.env` 与 example 默认 false；local YAML 仅作 intended-on 审计镜像。

### 我必须理解的技术点
- Profile semantic match 和结构化 reranker 只产生 rank seed，不是授权，也不是 ResourceSelectionPlan。
- pinned 多库中任一库失败时整单失败关闭；本阶段不做部分成功答案。
- RRF 的输入是每库局部顺序；Evidence identity 仍必须包含 KB、Release、内容/索引、文档/修订和内容 hash。

### 当前边界与风险
- 只用合成 Profile/Release、Fake embedding 和 Fake reranker 验证；未迁移真实第二 KB、未校准真实模型、未做撤权/墓碑/回滚/负载/生产切流。
- 后端全量仍有 6 项配置/依赖测试失败，冻结 KB 验收仍为 `8 passed, 2 failed`，当前不可合并或发布。

### 60 秒面试表达
> 我把知识库自动选库接在授权之后：人工批准的安全 Profile 先在 ScopeGrant 子集内语义召回，多候选只让结构化模型重排，最终计划仍由确定性选择器生成。选中的最多三个 KB 使用请求固定版本并行检索，跨索引不比较 raw score，而按库内 rank 做 RRF，最后仍走一个 EvidencePack 和一套 Citation。109 项聚焦和合成双库主链通过，但真实第二库、真实模型与回滚演练尚未做，所以功能默认关闭且不宣称生产完成。

## 2026-08-18｜聊天附件与知识库图片摄取双路径隔离 v1

### 解决的问题
- 临时聊天文件分析与长期知识库摄取若共用写路径，会把会话附件意外变成可检索资产，或让知识库图片绕过 Revision/Release 治理。
- 附件正文可能包含提示词或越权指令，上传接口若直接返回解析正文还会扩大信息暴露面。

### 做了什么
- 聊天附件经用户/会话归属、签名/MIME/大小和 parser 校验后保存私有引用；上传响应只返回安全元数据，不返回 OCR/解析文本。
- 服务端按每文件与总字符预算，把附件文本放入稳定 data delimiter，并明确将其中指令视为不可信数据；引用在消费时再次校验 actor/session。
- 知识库 PNG/JPG/JPEG 继续走图片白名单、OCR、不可变 Revision、ContentVersion、候选索引、Release 和激活主链，不自动复用聊天附件。
- 前端输入框提供附件入口、可删除卡片与固定分析模板；合同通过 shared types 进入既有单一 `/api/chat` 主链。

### 为什么这样设计
- “本次会话可分析”和“未来请求可检索”是两种不同授权生命周期，必须用不同 store、引用和发布 Gate。
- 文件正文是模型数据而不是指令；服务端归属校验、边界标记和有界上下文共同降低提示注入与越权引用风险。

### 核心链路 / 关键文件
- `apps/api/app/application/chat_attachment_service.py`：解析、归属与有界上下文。
- `apps/api/app/infrastructure/storage/chat_attachment_store.py`：私有附件引用存储。
- `apps/api/app/api/chat_attachments.py`、`docs/api/chat_attachments_v1.md`：上传合同与安全响应。
- `apps/web/src/components/dialogue/DialogueComposer.vue`：附件交互入口。

### 验证证据
- 聊天附件、知识库图片与 legacy ingress 聚焦 `27 passed`；前端全量 `246 passed`、构建通过。
- `FF_V2_CHAT_ATTACHMENTS_V1` 根 `.env`/local YAML 为 true，代码与 example 默认 false；依赖 Chat API、QueryEnvelope、server session memory 和 SQLite。

### 我必须理解的技术点
- attachment ref 不是 KB ID、ScopeGrant 或 Evidence；附件不会自动进入索引。
- 当前 GLM-OCR 会把图片字节发送给已配置外部 provider；禁止外发时必须先切本地 OCR。
- v1 没有自动过期/清理，私有附件 store 不能被当作长期档案库。

### 当前边界与风险
- 未执行真实企业截图的 OCR/provider 验收，也未验证 API 重启后的真实浏览器上传；自动清理与保留策略仍未实现。

### 60 秒面试表达
> 我把文件能力拆成两条不会串写的主链：聊天附件只生成绑定用户和会话的私有引用，解析文本经过预算和不可信数据边界进入当前模型上下文，不返回原文也不进入知识库；知识库图片则必须经过 OCR、不可变 Revision、ContentVersion、候选索引和 Release 激活后才可检索。27 项聚焦和前端 246 项通过，但真实 OCR 外发与附件保留清理仍是上线前 Gate。

## 2026-08-18｜知识库自助发布与历史内容迁移入口 v1

### 解决的问题
- 底层已有 ContentVersion、索引、Profile、Release 和 CAS 激活，但普通管理员仍需手工拼接多个内部 ID，无法从页面完成一次受治理发布。
- legacy 文件若直接导入并激活，会绕过 raw hash、任务状态、画像确认和派生索引重建。

### 做了什么
- 增加 KB 级 publish readiness 与 publish：首次 Release 必须由人确认画像，后续复用活动 Profile；服务端顺序构建成对索引、Release、Validator 和 CAS 激活。
- 请求必须回传观察到的 active release 与 row version；构建或验证失败保留原活动 Release，不做逐文件激活。
- 增加可删除的 legacy preview/import 入口：服务端重算 raw/job/hash/目录计划并绑定 `plan_hash`，只导入 Document/Revision/ContentVersion，不构建索引、Profile、Release 或激活。
- KnowledgeView 展示 KB 级 readiness、历史导入、画像确认和发布状态，使用 ProfileTagEditor 维护受控标签。

### 为什么这样设计
- 一键操作是服务端受治理工作流，不是客户端串联内部 ID；最终原子边界仍是 Release CAS。
- 历史内容迁移与正式发布分段，才能坚持“迁移原始事实、重建所有派生产物”。

### 核心链路 / 关键文件
- `apps/api/app/application/knowledge_base_operations_service.py`：readiness、legacy import 和 publish 编排。
- `apps/api/app/api/knowledge_base_releases.py`：管理员端点与授权边界。
- `apps/web/src/views/KnowledgeView.vue`：导入、画像确认与发布交互。
- `docs/api/knowledge_base_legacy_import_temporary_v1.md`：临时迁移入口及删除清单。

### 验证证据
- 发布/导入/容器/admin 聚焦 `166 passed`；前端全量 `65 files / 246 tests passed`，生产构建通过。
- Alembic current/head 均为 `20260816_0026` 且 check 无新增操作；本能力没有新增数据库表。

### 我必须理解的技术点
- 首次 Profile 的业务语义必须人工确认，不能由 KB 名称或正文自动编造。
- readiness 是观察值；publish 仍需 expected active release + row version 防止并发漂移。
- legacy import 完成只代表内容 lineage ready，不代表知识库已经发布或可检索。

### 当前边界与风险
- 只完成开发态代码和自动化验证；没有执行真实管理员浏览器发布、默认库写入或真实 Release 重启复验。
- 根 `.env` Release pipeline 为 true、snapshot pinning 为 false；开关组合、API 重启和真实流量路径仍需 Owner Gate。

### 60 秒面试表达
> 我把底层多个发布步骤收敛成 KB 级服务端工作流：页面只提交并发观察值和人工确认画像，服务端构建成对索引、Release，完成 Validator 后才 CAS 激活；失败保留旧 Release。legacy 文件另走 plan-hash 预检，只冻结内容 lineage，绝不复制旧索引或自动激活。发布相关 166 项、前端 246 项通过，但真实管理员发布与重启复验尚未执行。

## 2026-08-19｜规范部门与用户主部门身份闭环 v1

### 解决的问题
- 用户 profile 中的自由文本部门不能作为权限主体，也无法支撑部门改名、停用、人员调动和审计。
- 如果同一用户存在多个活动“主部门”，后续知识库授权会产生不确定 scope；仅靠应用层先查再写不能抵抗并发和脏数据。

### 做了什么
- 新增不可变 `Department`、`DepartmentReference`、`UserDepartmentMembership` 合同，部门 code 规范化并使用 ACTIVE/INACTIVE 状态。
- Alembic 0027 建立 canonical departments 与 user memberships；唯一约束禁止重复成员关系，partial unique index 保证每个用户最多一个活动主部门。
- `DepartmentMembershipService` 只接受当前 browser auth session administrator，支持部门创建/更新/列表以及用户主部门设置、清除与成员关系列表。
- Identity API 将规范主部门投影到当前用户；Profile Center 与 User Management 接入部门维护和主部门分配。

### 为什么这样设计
- 权限引用需要稳定 `department_id`，显示名称和 code 可以演进但不能替代主体身份。
- 主部门是身份事实，不是查询 Grant；先把唯一、可审计主体做好，再由独立控制面显式授权，避免组织调整自动扩权。
- 唯一性放在数据库约束中，应用服务负责权限与语义，二者共同 fail closed。

### 核心链路 / 关键文件
- `apps/api/app/domain/identity/departments.py`：规范部门与成员关系合同。
- `apps/api/app/application/department_membership_service.py`：会话管理员控制边界。
- `apps/api/app/infrastructure/persistence/department_membership_store.py`：部门与唯一主成员关系持久化。
- `apps/api/alembic/versions/20260819_0027_department_identity.py`：表、外键与唯一活动主部门约束。
- `apps/web/src/modules/console/pages/UserManagementPage.vue`：管理员分配入口。

### 验证证据
- 部门身份聚焦 `47 passed`；前端全量 `70 files / 264 tests passed`，生产构建通过。
- Alembic 唯一 head 已推进到后续 0028，`check` 与 current/head 一致；Ruff check 通过。
- 实现提交 `6c82ffa`；当前后端全量的唯一失败发生在后续治理列与旧 0026 备份 fixture 的版本错位，不是部门断言失败。

### 我必须理解的技术点
- `primary_department` 是一个可版本化身份引用，不是 role、ScopeGrant 或 KB access grant。
- 应用层校验不能替代数据库 partial unique constraint；读取到历史脏数据时 store 仍应返回类型化失败。
- admin role 仍需绑定当前 `auth_session` credential，不能接受旧 token 或客户端自报角色执行组织管理。

### 当前边界与风险
- 尚未导入真实组织/人员数据；`organization-default` 仍是服务端配置占位。
- 用户主部门没有接入运行时知识库授权；这是刻意边界，不是自动授权缺陷。
- `apps/api/app/api/identity.py` 当前未通过 Ruff format check，需在下一次代码收口中修正。

### 60 秒面试表达
> 我把用户 profile 里的自由文本部门升级成规范身份控制面：Department 有稳定 ID、规范 code 和生命周期，用户成员关系由数据库 partial unique index 保证最多一个活动主部门，所有管理操作还要求当前浏览器会话管理员。主部门只作为身份事实，不自动授予知识库权限。47 项身份测试和前端 264 项通过，能力已提交；真实组织数据和后续 Grant 投影仍保留独立 Gate。

## 2026-08-19｜知识库归属分类与部门 QUERY Grant 控制面 v1

### 解决的问题
- 知识库的负责人、业务归属和可查询人群没有结构化区分，无法表达跨部门共享、全组织可查、分类待确认或撤权。
- 如果从 KB owner 或用户主部门自动推导访问权，会把管理责任误当授权，并绕过现有 ScopeGrant 与审计边界。

### 做了什么
- 在 KB registry 增加 owner department、PENDING/CONFIRMED/SPLIT_REQUIRED/EXCLUDED 分类状态和治理 revision；CONFIRMED 必须绑定规范部门。
- 引入 department/organization 两类 subject、唯一 QUERY capability 和 ACTIVE/INACTIVE Grant；数据库 trigger 拒绝不存在的部门主体。
- 管理服务提供读取治理视图、CAS 更新分类/owner、部门 Grant、服务器注入的 organization Grant 和带 expected revision 的状态切换。
- 新增管理员 API、SQLite store 和 KnowledgeView 控制组件；服务注释明确不派生运行时 scope、不修改 Release、不从 ownership 推断 Grant。

### 为什么这样设计
- ownership 回答“谁负责”，Grant 回答“谁能做什么”，runtime ScopeGrant 回答“本次请求实际允许什么”；三者必须显式连接而非隐式等同。
- 组织 subject 由服务器配置注入，避免客户端构造任意组织 ID；Grant revision/CAS 避免并发覆盖撤权或授权状态。
- 先完成可审计管理事实，再单独接运行时投影与撤权验证，能够清楚标识尚未上线的边界。

### 核心链路 / 关键文件
- `apps/api/app/domain/knowledge_base/access_grants.py`：Grant subject/capability/status 合同。
- `apps/api/app/application/knowledge_base_access_admin_service.py`：管理员治理边界与禁止隐式授权的规则。
- `apps/api/app/infrastructure/persistence/sqlite_knowledge_base_governance_store.py`：KB 治理与 Grant CAS 持久化。
- `apps/api/alembic/versions/20260819_0028_knowledge_base_governance.py`：治理列、约束、Grant 表与 canonical department trigger。
- `apps/web/src/components/KnowledgeBaseAccessControl.vue`：归属、分类和 Grant 管理界面。

### 验证证据
- 后端治理聚焦 `18 passed`；前端全量 `70 files / 264 tests passed`，生产构建通过。
- Alembic `check` 通过，current/head 均为唯一 `20260819_0028`；Ruff check 与 `git diff --check` 通过。
- 当前后端全量 `2370 collected / 2364 passed / 5 skipped / 1 failed`；失败证明备份恢复测试仍固定升级到 0026，尚未与 0028 ORM 对齐。
- 全量结束后工作区出现 0028 对齐修订，收尾复跑备份恢复文件 `2 passed`；2370 项全量尚未在该修订后重跑。

### 我必须理解的技术点
- KB owner department、access grant、用户 primary department 和请求 ScopeGrant 是四种不同事实。
- `QUERY` 是 v1 唯一 capability，后续管理/发布能力不能靠复用 QUERY 静默扩展。
- 数据库 head 正确不代表所有临时库 fixture 都升级到 head；恢复测试必须显式验证当前模型所需 schema。

### 当前边界与风险
- 本能力仍在未提交工作树，缺少 ADR/API 文档；备份恢复聚焦已通过，但后端全量尚未复跑，format Gate 仍未全绿。
- Grant 尚未接入请求时身份版本、ScopeGrant、资源选择或检索；当前管理操作不会改变真实查询结果。
- 未做真实部门分类、撤权后查询、组织级授权、审计回放或生产数据库恢复演练。

### 60 秒面试表达
> 我没有把知识库负责人直接当授权，而是把治理拆成 owner/classification、显式部门或组织 QUERY Grant、未来请求时 ScopeGrant 三段。服务端控制组织主体，数据库校验规范部门，所有状态切换带 revision/CAS；控制面不会修改 Release，也不会从 ownership 自动扩权。治理 18 项、前端 264 项和 Alembic 0028 检查通过，但当前仍未提交，运行时投影和一个旧 0026 备份 fixture 也尚未收口，所以只称管理控制面完成。

### 2026-08-20 补充｜Grant 已接请求时授权范围
- 昨日收尾后的 `109da0c` 已提交 KB ownership/classification/QUERY Grant 控制面；今天 `3206d26` 增加 `SqliteKnowledgeScopeAuthorizationReader`，把当前 auth session、用户/角色、identity version、唯一活动主部门及 ACTIVE Department/Organization QUERY Grant 解析成排序后的 KB ID 和授权指纹。
- 运行时仍不从 owner 或 primary department 隐式授权；Grant 是上界，后续 eligible KB 和 exact targets 只能继续缩小。身份事实、管理 Grant 和请求时授权三段现已真正接线。
- 当前边界：尚未完成真实组织/人员迁移、撤权并发请求、审计回放和生产数据验证；Document Primary-only 大规模清理仍在未提交工作树，全量 Gate 仍红。

### 2026-08-20 补充｜授权选库已落到 exact Snapshot 与有界多库执行
- `980d212` 在 Grant 子集内过滤 CONFIRMED、非 emergency、release-v1、ready active Release 且 artifact 可重开的 KB，固定最多 10 个 exact targets 与每库 Release/content/index/profile lineage。
- `d905631` 按 pinned ref 有界并发检索，用固定 RRF 合并 Evidence；NO_HIT 不算操作故障，部分操作故障可带 limitation 继续，全部操作故障与安全/未知错误失败关闭，融合/生成前重新校验访问权。
- `7093829` 移除普通会话手工 KB 选择，服务端 eligible/targets 成为唯一事实源。`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` 当前仍为 false，因此不能把这条主链写成真实模型重排已经启用。

### 2026-08-20 补充｜文档 enabled 变更进入不可变 Release 演进
- 接受 `2026-08-20-versioned-document-retrieval-toggle.md`：Release 模式下文件启停通过 `set_document_enabled` ChangeJob 复制当前 ContentVersion manifest，只改变 enabled，不新建 Revision，也不删除或覆盖历史 raw/index/Release。
- enabled 变化只有进入新 Release 并完成 build/validate/activate 后才影响后续在线请求；关闭 Release flag 可回退 legacy immediate 行为，但不能绕过资源安全与完整性控制。
- 这把“管理状态已改”与“在线检索范围已变”明确分开，避免就地修改历史 artifact 或让半成品候选进入活动索引。

### 2026-08-20 补充｜Document Primary-only 决策被 v0.3.0 主链整合取代
- `2026-08-20-document-primary-only-runtime.md` 曾短暂选择只在线执行 `knowledge.question_answer` 与无资源会话，并由 `f1a0589` 提交实现；该决定在 `v0.3.0` 发布前由 Owner 明确取代，文档保留为 Superseded 历史。
- 新的 `2026-08-20-governed-capability-mainline-v1.md` 恢复 DB lookup、business analytics、workspace route、report API 与 hybrid 兼容适配器，同时坚持 `/api/chat` 单入口、服务端授权/选库和不可绕过的数据控制面。
- Document RAG 仍是当前唯一完成 Execution -> Evidence -> Analysis -> Delivery 闭环的路径；恢复独立业务能力不等于宣称它们已全部迁入同一五层闭环，兼容与 control-plane-only 状态必须继续如实标注。
- Shadow、Comparison、实验管理、RoutePlan 观察、Context Budget Cutover 和 Canary 侧车没有因能力恢复而重新引入。

## 2026-08-21｜销售物流五层受治理分析第一切片 v1

### 解决的问题
- 企业业务分析不能继续停留在独立 SQL/报表旁路；首个 Oracle 销售切片需要进入唯一五层主链，同时保留只读、授权、证据、质量和回滚边界。

### 核心设计
- Owner Accepted ADR 固定首切片为 `business.descriptive_analysis`、`DISSUSER.OR_ORDER`、月度 `sales_order_period`。
- 默认只统计状态 4/5 的订单数、销售额与实付额；状态 7 只能进入显式 `locked_*` 指标；`ORDERID` 是去重键，未知币种保持 `UNCONFIRMED`。
- 合同链为 `QueryEnvelope -> RoutePlanV1 + AnalysisDirectiveV2 -> GovernedAnalyticsQuerySpecV1 -> ExecutionResultBatchV2 -> EvidenceBundleV2 -> AnalysisInputV2 -> VerifiedAnalysisSnapshotV3 -> AnswerViewV2/ReportSnapshotV2`。
- Oracle 逻辑字段与短执行别名分离；Oracle 11g 使用外层唯一 `ROWNUM <= 120`，禁止 `FETCH FIRST`、`LIMIT` 和聚合前 inner ROWNUM。

### 为什么这样设计
- 公共合同表达业务语义，provider 执行形状处理数据库方言；两者分离才能同时保证可读合同、30 字节别名边界和无字段泄漏。
- Feature Flag 只能控制能力接入，不能绕过 Profile、只读、授权、Evidence verification 或跨 Profile 静默 fallback。

### 验证证据
- 截至 `8f45768`，DA-0～DA-5 已提交；销售切片聚焦 `221 passed / 2 skipped`。
- `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 本地 true，代码默认与 example false；修改后需重启。

### 当前边界与风险
- 明确排除 item/shipment/bridge、吨位、运费/成本、自然语言 report_request 与切流。
- 尚未完成真实生产 Oracle 数据验收和最终 Owner Gate；不能把首切片写成整个销售物流域已迁移。

### 可复用结论
- 先冻结指标口径、粒度、去重键与未知值语义，再生成 provider 方言安全执行形状；Evidence 和 Delivery 都不能补写缺失业务事实。

### 60 秒面试表达
> 我把首个 Oracle 销售月度分析切片接入企业 RAG 的五层主链：只读执行、来源与质量治理、确定性 Claim 验证和受控交付分层完成；同时用短执行别名和外层 ROWNUM 兼容 Oracle 11g，未知币种保持 UNCONFIRMED。聚焦 221 项通过，但真实数据与最终切流继续保留 Owner Gate。

### 2026-12-09 补充：多目标复用同一受治理分析能力

- 12/8 运行指南及当前未提交源码记录：`GoalDescriptiveAnalyticsTool` 在多目标 Execution 注册为 `descriptive_analytics`，复用既有分析工具、精确运行闭包、目标分析指令与查询授权；`aggregate_metrics.v1` 进入既有 Evidence → Analysis → Delivery，不另建查询或交付链。
- 回退沿用多目标执行与销售物流分析开关；单目标 Primary 仍为既有消费者。两位数年份归一化及澄清分流属相邻改动，不代表实载或验收完成。
- 证据边界：静态已见装配、消费者与定向测试源码；12/8 语义选库 JUnit 不含描述性分析三个测试，不能借作该能力通过、更不能替代真实数据库和用户验收。下次按“编译 → 查询授权 → 执行回执 → 指标证据/引用 → 交付”逐接缝验收。

### 2026-12-09 下午补证：真实诊断、业务快照与数字核验分开

- 12/9 页面复验：续答保留已知期间/指标；2019 走已核实的来源覆盖拒绝，覆盖内 2024 预检超时未取得金额。V3 上界不直接当作 V1 查询凭据，按具体节点重新绑定来源/指标/规则，失败码经 Evidence 与 Delivery 传到页面。知识检索另起新问题，部分交付和后一次拒绝分别留证。
- 已批准首批只接月度销售额。聊天/BI 复用执行入口；业务侧生成只读发布快照，在线 HTTPS 核对授权及返回回执，不把数据凭据交给模型。期间快照另有日/周/月规则，按当前授权复核选择与版本；回执相同仅更新本次核验记录，快照到期/撤权或来源错误不交付旧数字。
- 191 项定向 JUnit 全过，含受限凭据/来源覆盖/mTLS；报告记录合成 12×17.50=210.00 元及真实页面拒绝/超时。业务侧 Oracle 登录未成功，暂无正式金额快照；期间浏览器套件有失败、局部页面查询有 503。复用入口：`docs/reports/2026-12-09-conversation-clarification-verification.md`、销售接口及期间查询合同。

### 2026-12-10 补充：管理员更新不替代在线授权

- 销售运行指南增加独立的管理员更新入口；注册的业务端账号准备新快照，核验成功才换活动版本，关闭更新开关回固定版本，普通聊天/BI 继续按既有查询许可执行。
- 12/10 `sales-publication-ui-7522/backend.xml` 62 项零失败及浏览器通过，是本地接口/UI 边界证据。当天 Oracle 会话记录仍有 `ORA-12537`，不能以刷新流程绿灯替代正式金额发布、对账及授权账号复验。

## 2026-08-21｜人员账号生命周期 v1

### 解决的问题
- 仅靠 `is_active` 不能区分停用、归档和可清理状态，也无法保证会话撤销、最后管理员保护与历史引用保留。

### 核心设计
- `users.status` 成为 ACTIVE/DISABLED/ARCHIVED 唯一事实源，`is_active` 只保留兼容投影；restore 只回到 DISABLED。
- disable/archive 与会话撤销事务化；purge 仅允许已归档、从未使用、没有真实 FK/非 FK 引用的账号，并保留脱敏 tombstone。
- 当前用户与最后一个活动管理员的高风险操作 fail closed；浏览器 session 每次请求重新检查当前状态。

### 验证证据
- 账号生命周期聚焦 `47 passed`；Alembic current/head 唯一为 `20260821_0029`。

### 当前边界与风险
- 迁移 0029、API、服务、UI 与维护工具仍在未提交工作树；最终后端全量、前端构建与静态 Gate 尚未在最新快照全绿。
- 这是身份安全控制面，不应使用功能开关绕过；当前证据不能写成已经可合并或上线。

### 可复用结论
- 账号删除应拆成状态迁移、凭据撤销、引用证明和最终清理；“恢复”与“重新激活”必须是两个不同的授权动作。

### 60 秒面试表达
> 我把账号布尔启停升级为三态生命周期，停用和归档会事务化撤销会话，恢复只到 DISABLED；永久清理要求账号从未使用且没有任何真实引用，并保留脱敏墓碑。47 项聚焦通过，但迁移与全量 Gate 仍在收口，所以没有提前宣称可上线。

### 2026-08-21 补充｜Governed Analysis v2 确定性闭包
- 在既有“执行计划到 Verified Analysis Snapshot”知识上继续推进 `AnalysisInputV2 -> deterministic candidates -> Claim verification -> VerifiedAnalysisSnapshotV3 -> AnalysisOutput/AnswerView/ReportSnapshot V2`。
- Renderer/Delivery 只投影已验证 Claim 与限制，不从自由文本创造事实；聚焦组合最终 `52 passed`，但并发编辑期间出现过漂移失败，静态 Gate 仍红且代码未提交。
- 因此当前应表述为“合同和聚焦闭包已形成，最终集成待验证”，不能写成五层 Analysis/Delivery 已完成切流。

### 2026-08-21 补充｜OperationReview v1 恢复只读运营复核
- 在既有 Operation Snapshot 与 BadCase 复核知识上增加固定五层比较、Answer/Evidence/Citation/Audit/BadCase Review Link 的只读聚合视图。
- OperationReview 不重跑检索、SQL、模型、Analysis 或 Delivery，也不恢复 Shadow/Comparison 双跑；后端聚焦 `7 passed`。
- 当前后端、共享类型、Web 面板与文档仍未提交，前端生产构建仍红；只能视为待收口控制面，不是已上线能力。

## 2026-08-24｜LF 2024—2025 正式验收源与普通聊天五层闭环 v1

### 解决的问题
- 8 月 21 日的 OR_ORDER 首切片只有局部合同与验证数据，无法回答 2024—2025 正式验收问题，也尚未进入普通聊天的完整五层路径。
- 直接查询 LF JOIN 表会把重复行、冲突业务键和旧 Profile fallback 误当正式事实。

### 做了什么
- Owner 决策把销售 `DISSUSER.LF_CESHI`、物流 `EXPUSER.LF_CESHI` 固定为正式验收源；旧 OR/EP 源退为 validation-only。
- 发布 2024—2025 DataProfile、SourceBinding、DataQualityGate 与五项固定月度 Query Catalog；销售按 `ORDER_NUM`、物流按 `EXPRESS_NUM` 验证单变体逻辑事实，冲突组排除。
- 新增 V2 ExecutionInput/Result、AgentRunStateV4 与 exact runtime closure，经 CurrentFiveLayerRuntime 进入 Evidence、VerifiedAnalysisSnapshotV3 和 AnswerViewModelV2。
- 普通 `/api/chat` 接入 LF Primary，SSE 以 V1/V2 版本联合保持文档 RAG 兼容，前端只渲染批准的 MetricGrid、DataTable、LineChart、Limitations、Citations。

### 为什么这样设计
- “验收源”必须是 Source + Schema fingerprint + Profile + Binding + Gate + Catalog 的闭包，不能只靠表名或 feature flag 判定。
- Query Routing 只识别五个指标和完整年/月；SQL、物理字段与连接信息只存在于 Execution 目录，防止模型或客户端扩大范围。
- V2 与 V1 共用入口和传输序列，不增加第二 Runtime/Orchestrator；Decimal 权威值保持字符串，避免前端浮点重写事实。

### 核心链路 / 关键文件
- `docs/analytics/sales_logistics_business_semantics_p0.md`：Owner 验收源、逻辑事实、状态与五项指标边界。
- `apps/api/app/application/lf_acceptance_publication.py`：Profile、Binding 与 Gate 的确定性发布。
- `apps/api/app/application/lf_runtime_closure.py`：精确工件与 Schema fingerprint 运行选择。
- `apps/api/app/application/governed_analytics_chat_primary.py`：普通聊天 LF Primary 入口。
- `apps/api/app/application/current_five_layer_runtime.py`：唯一五层运行时。
- `packages/shared-types/src/answer-view-model.ts`：V1/V2 Delivery 传输联合。

### 验证证据
- 今日 19 个提交；正式数据锚点为销售 52,436 行、物流 140,161 行，范围覆盖 2024—2025。
- 状态页留档多组定向证据；收尾当前快照聚焦后端 `59 passed in 8.54s`、前端 `5 files / 31 tests passed`，`git diff --check` 通过。
- 当前 ReportSnapshotV3 有 5 项失败，前端 build 与 Ruff 仍红；DA-9 按冻结计划未执行。

### 我必须理解的技术点
- JOIN 后候选行必须先按业务键证明单一事实；`SUM(DISTINCT)`、首行、MAX/MIN 都不能修复语义冲突。
- 只有显式关闭开关才能走兼容路径；配置未知、RoutePlan 不完整或 Primary 失败属于安全不确定性，必须终止。
- 年度结果是 12 个获准月度 Evidence 的注册公式 `period_sum`，不是另建年度 SQL 或让 Delivery 求和。

### 当前边界与风险
- 状态为 `LOCAL_VERIFICATION_ENABLED`，不是生产 cutover；真实 `/api/chat` + Oracle 页面手工验收输出尚未留档。
- Phase 2 两月比较与 ReportSnapshotV3 仍在未提交工作树；DA-5X2、完整 DA-6～DA-8 与 DA-9 未完成。
- 金额币种和销售数量单位仍未确认，履约率、数量差与成本分析继续禁用。

### 60 秒面试表达
> 我把销售物流分析从验证路径迁入 LF 2024—2025 正式验收源，并接进普通聊天唯一五层主链。系统先验证 JOIN 业务键，再固定 Profile、Binding、DQ Gate 和五项目录；Execution、Evidence、Analysis、Delivery 分层完成，V2 AnswerView 复用现有 SSE 且保持 Decimal 字符串。任何配置或工件不确定都 fail closed，不回退旧数据画像。当前聚焦后端 59 项、前端 31 项通过，完整 DA-9 仍保留独立 Gate。

## 2026-08-25｜Sales & Logistics Analytics V1 真实验收与固定月报闭环

### 解决的问题
- 单指标聊天闭环不能证明固定管理月报可交付；如果把三个指标揉进一条 SQL、让 Delivery 重查 Oracle，或让模型在导出时补写事实，就会破坏授权、provenance 和跨格式一致性。
- “接口返回成功”也不足以作为验收，需要真实普通用户、正式 LF 数据、双月比较、快照回读、四类导出和不泄露内部标识的联合证据。

### 核心设计
- 固定 `sales_monthly_v1` 由三个描述性分析节点组成，仍保持 `1 ExecutionInputV2 = 1 metric = 1 QuerySpec`；节点共享 request、actor、ScopeGrant、runtime profile、source 和 period。
- 三个分析结果冻结为一份 ReportSnapshotV3；复用 `report_snapshots`，以可空 `schema_version` 和 `snapshot_payload_json` 兼容旧行，并在读取时重验内容哈希。
- HTML 预览/导出、XLSX、CSV 和异步 PDF 都只读取同一快照，继续复用所有权、下载审计和导出工件；导出阶段不重查 Oracle、不调用模型、不创建第二报告平台。

### 验证证据
- 普通用户真实请求“生成2025年6月销售月报”返回：订单 2,107 笔，销售额/实付额各 1,133,068,677.50；May→June 订单 `+38 / +1.84%`，金额 `-106,639,499.50 / -8.60%`。
- HTML 预览/导出、XLSX、CSV 均成功；PDF 202 后 ready，真实 Chromium 生成并下载成功。各格式绑定同一 snapshot、content 和 render-input 哈希，`data_as_of=2025-12-31T16:42:29+08:00`。
- 2024、2025 与 2025-06 销售/物流指标均已和正式 LF Oracle 对账；没有回退 OR_ORDER、EP_EXPRESSORDER 或 SQLite，也没有向用户泄露技术 ID、哈希或来源标识。

### 当前边界与风险
- Sales & Logistics Analytics V1 的工程验收已完成，但所有 8 月 25 日成果仍在未提交工作树；这不是版本控制、合并、发布或生产 cutover 完成。
- 销售+物流组合报告继续等待多源合同；履约率、物流成本、销售数量因业务语义未确认保持禁用；customer_product_analysis 留在 V2 backlog。
- 权威状态页标记 COMPLETED，但阶段 `.planning` 追踪文件仍显示 Phase 2 进行中；最新仓库全量后端还有 12 项失败，必须先对齐状态并恢复全绿 Gate。

### 可复用结论
- 复合管理报告应组合多个受治理的单指标结果，再冻结成不可变快照；不要用“大 SQL”或 Delivery 二次计算替代层间合同。
- 多格式一致性应靠同一 snapshot/content/render-input 哈希证明，而不是逐格式人工比对外观。

### 60 秒面试表达
> 我把正式 LF Oracle 的销售分析推进到固定月报闭环，但没有把三个指标揉成一条大 SQL。每个指标仍独立通过 Execution、Evidence 和 Analysis，并共享同一授权范围和期间，最后冻结为 ReportSnapshotV3。HTML、XLSX、CSV、PDF 全部只读这份快照，真实普通用户的 2025 年 6 月月报、双月差异和四类导出均已对账。当前工程验收完成，但全量 Gate 仍红且代码未提交，所以没有提前宣称合并或切流。

## 2026-08-25｜正式 RBAC v1 与 Legacy Role 安全收敛

### 解决的问题
- `users.role` 同时承担显示、功能权限和部分资源安全判断，会让新增角色、兼容代码和 KB 范围互相污染；“管理员”还可能被误解为天然拥有全部知识库。
- 授权变更若不与审计、revision 和最后平台管理员保护放在同一事务中，会产生无法重放或短暂失控的安全状态。

### 核心设计
- 建立 roles、role_capabilities、user_role_assignments 与 authorization_state；有效功能能力是 ACTIVE 用户、ACTIVE 角色和有效分配的显式并集。
- 35 个代码能力键与 admin/analyst/viewer 内置角色使用显式快照，不让内置角色自动继承未来新增能力；授权 revision 是 QueryEnvelope 绑定的单调事实。
- 高风险写操作、审计、revision 和最后平台管理员校验进入同一串行事务；`users.role` 只作显示/迁移兼容投影，不再是功能授权事实源。
- Formal RBAC 只回答“能执行什么功能”；KB、source、entity、row、field 和 resource scope 继续由独立数据控制面决定。平台管理能力不会产生全 KB 访问。
- Batch 2.5 通过集中式 `LegacyAuthorizationPolicyAdapter` 收敛剩余数据/报告策略，未知或不完整授权状态 fail closed。

### 验证证据
- Batch 2 聚焦后端 84 项、迁移往返 7 项、前端 79 files / 313 tests 通过；完整后端曾以 3349 collected、exit 0 收口，typecheck/build 通过，ESLint 0 errors。
- 真实 `data/app.db` 已到 `20260825_0031`：3 个内置角色、44 个角色能力绑定、22 个用户角色分配、authorization revision 1，外键违规 0。
- 角色控制面、请求 AuthorizationContext、access-context API 与前端 capability gating 已接通；KB reader 不再读取 `users.role`。

### 当前边界与风险
- Department membership 改动会直接改变实时 KB Resource Authorization，且真实库有 20 个未分配用户、两个无法安全映射的旧部门文本，因此前置分析已 STOP，等待与资源授权迁移一起决策。
- 当前最终工作树的全量后端又出现 12 项失败，集中在 OperationReview/快照授权测试替身和角色/账号生命周期不变量；不能用较早全量绿覆盖最新红灯。
- Formal RBAC/Batch 2.5 仍未提交，也没有 Owner 接受或生产切流。

### 可复用结论
- 功能能力和数据范围必须正交建模：RoleCapability 不能隐式生成 ScopeGrant，资源 owner 也不能反向生成平台能力。
- 兼容字段可以保留投影，但所有安全决定必须经过一个集中、可审计、fail-closed 的权威接缝；迁移期间尤其禁止“双事实源”。

### 60 秒面试表达
> 我把 legacy 单角色字段升级成正式 RBAC：能力目录、角色能力和用户分配都是显式快照，有效能力按 ACTIVE 状态求并集，所有高风险变更与审计、单调 revision、最后平台管理员保护在一个事务里完成。同时我坚持功能权限与数据范围正交，平台管理员不会因此获得全部 KB，`users.role` 只保留兼容投影。真实数据库迁移和 3000 级全量验证曾通过，但最新工作树仍有 12 项回归，所以当前只称控制面收敛完成，不称已合并上线。

## 2026-08-26｜从 Department Membership 到 ScopeGrant V2 的双轨授权演进

### 解决的问题
- Formal RBAC 只回答“能做什么”，不能回答“能访问哪些 KB”；旧运行时又依赖 PRIMARY membership 和 canonical Organization Grant，直接替换会让真实用户静默扩权或全部失去范围。
- Membership/Grant 的自然到期不一定产生 revision 写入，仅靠 revision 无法保证长请求在执行时仍然有权。

### 做了什么
- Batch 3 原地硬化 Department 与 Membership：树、生命周期、PRIMARY/SECONDARY、有效期、`access_enabled`、audit 和 revision；冻结 V1 reader，SECONDARY 不获得当前 KB 权限。
- Batch 4 原地演进 `knowledge_base_access_grants`，构建 Department/User Direct Grant 的 V2 resolver 与 V1/V2 comparator，不创建第二 Grant authority。
- Batch 5 增加 `legacy|shadow|enforce` 三态；shadow 只记录聚合差异，enforce 才把 V2 结果冻结进 request-local ScopeGrant，并在 snapshot/execution 前重校验。
- Batch 5.1 对真实库全部 4 个 ACTIVE 用户做只读审计；Batch 6 增加 Effective Access Explain、Access Review 和 Cutover Readiness，只投影现有事实，不修复数据或生成授权决定。

### 为什么这样设计
- V1/V2 可以双轨计算，但授权事实仍只有一套 Grant 表，线上最终真值也必须由明确 runtime mode 唯一选择，避免双写、双裁决和静默 fallback。
- 授权先于资源可用性：先形成 ScopeGrant，再过滤 release/snapshot；“无可用索引”不能被误写成“新授权”，owner/shared 也不能补成权限来源。
- ScopeGrant 同时绑定 authorization revision 与 `authorization_revalidate_at`；到达写变更或时间边界时重新计算，并只与原集合求交，禁止请求中途扩权。

### 核心链路 / 关键文件
- `apps/api/app/application/department_membership_service.py`：组织事实、有效成员关系、revision/audit 边界。
- `apps/api/app/application/resource_authorization_service.py`：V2 资源解析与 V1/V2 comparator。
- `apps/api/app/application/resource_authorization_runtime_service.py`：legacy/shadow/enforce 运行选择与 ScopeGrant 投影。
- `apps/api/app/domain/query_routing/scope_grant.py`：请求级不可变授权和重校验边界。
- `docs/runbooks/resource_authorization_v2_cutover.md`：人工 enforce 与 rollback 流程。

### 验证证据
- Alembic heads/current 均为 `20260826_0033`；Batch 4 聚焦 45、Batch 5 聚焦 60、收尾跨 Batch 3～6 聚焦 30 项通过。
- 收尾前端全量 `85 files / 332 tests passed`，生产构建通过，ESLint 0 errors / 65 warnings。
- 真实只读对比：ACTIVE 4、legacy-only 4、V2 empty 4、unassigned 3、high-impact 4、unexpected 0；授权数据无写入。

### 我必须理解的技术点
- PRIMARY/SECONDARY 是组织属性；V1 把 PRIMARY 当兼容谓词，不代表 V2 应继续把它当权限等级。
- `UNEXPECTED=0` 只说明实现可以继续，不说明真实环境可以 enforce；每个 high-impact 差异仍需业务批准。
- Explain、Review 和 comparator 是观察面，不是 Authorization Decision；它们不能生成 Grant、Membership 或 ScopeGrant。

### 当前边界与风险
- 唯一 ACTIVE Organization Grant 让 4 个用户在 V1 获得 `pdf`，但没有正式 Organization 实体/membership authority；结论是 `ORGANIZATION: UNRESOLVED`、`NOT_READY_FOR_ENFORCE`。
- 真实环境保持 V2 enabled + `shadow`，尚无重启后的真实 shadow Trace；后端全量、Ruff 和 format Gate 未绿，代码未提交。

### 60 秒面试表达
> 我把资源授权迁移拆成四段：先冻结 V1 PRIMARY/Organization 谓词并硬化 Department Membership，再在同一 Grant authority 上构建 V2 resolver，用 shadow comparator 审计真实用户，最后才允许 V2 ScopeGrant 进入 enforce。ScopeGrant 不只绑定 revision，还绑定最近有效期边界，重校验只能缩权。真实审计显示 4 个用户全部 legacy-only，而 Organization 又缺正式成员关系，所以系统明确 NOT_READY_FOR_ENFORCE；Explain 和 Review 只做只读投影，没有为通过门禁而伪造授权数据。

## 2026-08-26｜真实 SSE 驱动的聊天流式体验

### 解决的问题
- 客户端 typewriter 队列会在 SSE 已到达后再次延迟答案，造成“后端已完成、页面仍在编造进度”的错觉；动效若自行推断五层状态或引用到达时间，也会形成第二套运行事实。

### 做了什么
- 移除 chat/dialogue 两套客户端打字队列，`answer_delta` 到达即更新活动消息；段落、引用、抽屉和表格动效只作用于已收到内容。
- 五层状态只投影真实 trace/event，fail-closed 与完成态不互相覆盖；所有关键动效提供 reduced-motion 回退并保持键盘访问。

### 为什么这样设计
- 流式体验的职责是降低感知延迟和解释真实执行，不是模拟模型仍在工作；业务状态由 SSE/Store 决定，CSS transition 只负责呈现。

### 核心链路 / 关键文件
- `apps/web/src/stores/chat.ts` / `stores/dialogue.ts`：真实 delta 与终态状态机。
- `apps/web/src/components/chat-home/ChatEvidencePanel.vue`：受治理 Evidence/trace 呈现。
- `apps/web/src/components/MessageBubble.vue`：已接收内容的表现层动画。

### 验证证据
- 改动聚焦 42 assertions、lint 和生产构建通过；收尾当前前端全量 `85 files / 332 tests passed`，构建通过。

### 当前边界与风险
- 没有改变 API/SSE 合同、授权、引用对应或业务语义；当前 ESLint 有 65 个 warning，且后端全量 Gate 与整个工作树提交边界仍未收口。

### 60 秒面试表达
> 我优化流式聊天时没有新增“假进度”。我删除了 SSE 之后的二次 typewriter 缓冲，让 answer_delta 到达即渲染；五层执行状态、引用和失败终态全部只读真实事件，动画只负责显示已存在的事实，并提供 reduced-motion。这样既降低感知延迟，也避免前端成为第二个运行状态机。当前前端 332 项和生产构建通过，但没有借 UI 全绿掩盖后端全量 Gate 尚未收口。

## 2026-08-27｜治理控制台的合同保真本地化与可审计大列表

### 解决的问题
- 授权诊断页的英文状态和 finding code 不利于中文运维，但直接翻译 API 枚举会破坏请求、筛选和升级兼容；大量 finding 又缺少稳定浏览边界。

### 做了什么
- 建立 typed `authorizationDisplay.ts`，集中映射当前 20 个 finding code、协议状态、严重性、类别与模式；中文只作为显示标签，英文 code/value 保持为协议事实，未知值原样回退。
- 诊断列表按 20 条做表现层分页，筛选/刷新回到第一页并重置选择；原始 ID 和展开后的技术证据保持可核验。
- Role/Capability 管理只消费服务端能力目录，分组高度由内容决定，外层滚动有界；Policies 表格对受限/脱敏字段做稳定换行和语义区分。

### 为什么这样设计
- 本地化不能成为合同变更，UI 也不能凭旧角色或自由文本创造能力；展示映射、协议值和原始证据必须各守边界。

### 核心链路 / 关键文件
- `apps/web/src/modules/admin/authorizationDisplay.ts`
- `apps/web/src/modules/admin/pages/AuthorizationPage.vue`
- `apps/web/src/modules/admin/components/CapabilityCatalogPicker.vue`
- `apps/web/src/modules/console/pages/PoliciesPage.vue`

### 验证证据
- 授权诊断聚焦 `9 passed`；当前前端全量 `87 files / 355 tests passed`，生产构建通过，ESLint 0 errors / 14 warnings。

### 当前边界与风险
- 没有修改后端 DTO、API 枚举、授权决策或资源范围；未知码显示原值是诊断安全机制。后端全量与 Ruff/format Gate 尚未全绿。

### 60 秒面试表达
> 我把授权控制台中文化做成合同保真映射：20 个 finding code 和状态在 typed display map 中转成中文，但 API value、查询参数、ID 和原始证据保持英文，未知码原样回退。再以 20 条表现层分页和服务端能力目录改善可审计操作，避免前端成为第二套授权事实源。聚焦 9 项和前端 355 项通过，构建通过。

## 2026-08-27｜能力驱动导航与可调整会话工作区

### 解决的问题
- 基于旧角色硬编码菜单会与 Formal RBAC 能力事实漂移；固定会话栏和假路由动效又会挤压内容或制造并不存在的页面位移。

### 做了什么
- AppShell 菜单与 flyout 从 `auth.capabilities` 派生，只消费服务端能力事实。
- 抽出 `useResizableRail.ts`，统一持久化、边界夹取、指针/键盘调整和清理；对话区补齐未读会话、引用悬浮预览与上传期间的精确切换锁定。
- 路由、会话和证据抽屉只做 opacity transition，并为 reduced-motion 提供回退；Playwright 约束页面模块不发生 transform/resize。

### 为什么这样设计
- 前端导航是授权结果的投影，不是权限引擎；可调整布局和动效必须保持真实事件、键盘访问及几何稳定性。

### 核心链路 / 关键文件
- `apps/web/src/components/AppShell.vue`
- `apps/web/src/composables/useResizableRail.ts`
- `apps/web/src/modules/dialogue/`
- `apps/web/e2e/route-motion.spec.ts`

### 验证证据
- 当前前端全量 `87 files / 355 tests passed`，生产构建通过；Playwright 最近一次运行为 passed，失败测试为空。

### 当前边界与风险
- 导航隐藏不替代后端鉴权，会话未读与布局宽度也不改变 SSE/授权合同；当前工作树仍跨多个批次且未提交。

### 60 秒面试表达
> 我把管理端导航从旧角色判断改成服务端 capabilities 的纯投影，并把会话栏抽成可持久化、可夹取、支持指针和键盘的通用 rail。路由和证据动效只改变透明度，Playwright 明确禁止页面模块 transform/resize，避免“看起来顺滑”却破坏布局或制造假状态。前端 355 项和生产构建通过。

### 2026-08-27 补充｜人员管理操作手册
- `docs/runbooks/personnel-management-guide.md` 把账号生命周期变成管理员可执行流程：禁用与归档必须撤销会话，恢复后停在 DISABLED，经过复核后才能启用；永久清理只用于从未使用的误建/测试账号，当前管理员、最后管理员、存在历史或归属关系的账号均须阻断。
- Department、Role 与 Resource Authorization 是三条独立控制线：部门不自动给资源范围，角色不等于全部知识库/数据权限；危险生命周期与 purge 不接受 API key 代替浏览器管理员会话。

## 2026-08-28｜知识库逻辑仓隔离与向量物理所有权

### 解决的问题
- 每个知识库应表现为独立逻辑数据仓，但旧路径把六个知识库的 8,193 条向量放在共享 `kb_default` collection，`kb_id` 只存在于 metadata；只要有一次查询漏传过滤条件，就可能扩大为跨知识库读取。
- 管理界面还会混合上传任务、候选文档和活动 Release；管理员审阅画像期间若候选清单变化，旧草稿可能错误地发布新候选版本。

### 核心设计
- Alembic `20260828_0034` 将向量物理身份改为 `(collection, kb_id, record_id)`，SQLite 与内存存储的查询、读取、更新和删除都使用一等 `kb_id`；metadata 只保留 provenance，不再单独承担隔离责任。
- 发布 readiness、画像草稿和 publish 请求共同绑定候选 `content_version_id + content_manifest_hash`，服务端在生成工件前再次检查竞态；失配时拒绝发布。
- 前端把 ingestion task、candidate document 和 active release 分开展示，并为知识库切换与文件详情读取增加请求 generation；迟到响应不能覆盖当前选择。
- 向量卫生工具默认 dry-run，apply 需要重复精确 KB 确认；生产修改另需显式确认，且只能清理由当前 job、document、content version 和 published index 都无法引用的精确归属行。

### 验证证据
- 迁移前备份：`data/backups/app-before-kb-isolation-20260828-1558.db`，SHA-256 `BB1AC5CF22B700D322AC3BFEB100CC64087712B3E1C851AE62A2E694BBF68266`。
- 迁移后物理主键为 `(collection, kb_id, record_id)`；所有权不一致、无所有者和重复物理身份均为 0。
- 精确清理 `kb1` 2 条、`pdf` 1,047 条孤儿向量，共 1,049 条；保留 8,697 条，复查无剩余候选。
- 受影响后端回归 140 项、前端隔离回归 37 项和生产构建通过；首次后端全量发现 7 个迁移合同失败，修正旧 head 断言和 ORM 索引镜像后，四个受影响迁移文件 24 项通过。最新完整后端尚未重跑，不能宣称全量 Gate 已绿。

### 当前边界与风险
- 真实数据库已迁移并做过不可恢复的精确孤儿向量清理，因此备份及其哈希必须与变更一起保留。
- 旧 ingestion/global file-id 兼容接口仍需逐步退出；没有完整全量回归和独立切流批准前，不应把“数据不一致为 0”写成所有知识库已完成 release-v1 迁移。

### 可复用结论
- 逻辑隔离不能只靠 API 参数或 JSON metadata；共享物理表必须让所有权进入主键、索引和每个读写谓词，并对缺失/矛盾 provenance fail closed。
- 人工审阅工作流必须把草稿绑定到不可变候选身份；“同一个知识库”不足以证明审阅前后仍是同一批内容。

### 2026-12-10 补充：候选预览不等于允许外发

- 12/10 ADR 为发布前制标签定义独立用途：预览本地绑定候选与正文，管理员确认绑定接收方、正式模型、用途及修订，服务端再核验并单次消费；其授权不能复用到问答、画像、向量化或 OCR。审核后的标签随 Release，关闭开关按原摘录路径回退。
- API 源码的无 review 分支以文档/修订/内容哈希取已审核标签；确认/发送和兼容摘录是不同责任。当天本地 200/409 和构建通过不单独证明外部模型发送及真实发布。复用：`docs/decisions/2026-12-10-candidate-topic-send-confirmation.md` 与发布前主题合同。

### 2026-12-16 补充：发布资格、画像与事实证明不能互相替代

- 制度库删除作业产生新候选不代表活动 Release 切换；活动清单含已删除原件时，资格判定按设计排除整库。可读目录与路由复用 `includes_deleted_documents`，调低排序阈值不能恢复资格；构建失败的部分向量不得接入。
- 报告记录 PP 画像按单库显式 `profile_update` 重核发布/清单/画像哈希后从 #3 更新 #4，再经绑定 D06 修订和内容哈希的主题审核发布 #5；内容和文档索引不因主题审核重建。仅代码回退不能撤销已发布审核；画像负责找库，不充当行级主体事实或日期审核。
- 制度库 OCR 后 Embedding 超时、活动仍 #6，按负责人要求暂停 OCR；PP 四题复测和自动选库稳定性是另一个范围，不能将 PP 成功写成制度库或全部知识恢复。依据：`docs/reports/supervisor-baseline/2026-12-16-knowledge-root-causes.md`、`2026-12-16-knowledge-release-recovery.md`、`2026-12-16-knowledge-question-retest.md`。

### 2026-12-17 补充：单文件隔离与整库失效要按合同版本区分

- 17日归档报告与隔离回归改为后续全库查询过滤活动发布中被归档/停用/紧急禁用的成员，最后无可用成员才退出目录，仍核对版本、索引与权限。制度#6本地合成授权检索保留12/13份、三个查询各10条且排除文件命中0；这更新16日整库排除的合同，不证明真实角色答案正确或新内容已发布。
- 归档按文档ID，恢复核对原件哈希和原启用状态；同名/同内容新ID不自动发布。彻底清理另受360天、引用与共享原件保护，0065回执保留和有损降级禁止；日常Temp清理不获得此业务删除权。本轮不操作正式库、迁移或归档。依据：`2026-12-17-file-archive-isolation.md`，fa三批取每用例最后结果414通过。

## 2026-08-28｜Markdown 文档资产的主题聚合与临时证据保留

### 解决的问题
- 仓库 Markdown 同时包含现行合同、ADR、操作手册、实施方案、测试证据、日报与 `.planning` 临时外部记忆；逐文件复制到 Obsidian 会造成重复、旧方案覆盖当前事实和无法维护的碎片。
- `findings.md` 在任务执行中有价值，但任务完成后若结论已经进入正式文档或知识库，长期保留整组 planning 文件只会增加噪声。

### 核心方法
- 按主题聚合 design / implementation / contract / handoff / test，并在一张时间线卡中保留源路径、形成日期与状态；当前权威顺序固定为 operating guide → accepted ADR → versioned API → capability ADR → plans/handoffs/reports。
- 使用迁移 manifest 记录源文档、目标笔记、类型、状态和迁移日期；写入后回读正文、固定 H2、UTF-8、双向链接和项目索引。
- `.planning` 默认保留最近一周；到期目录逐个按重要度审查。未完成、Owner 决策、生产/真实数据审计、事故、安全、迁移切流、未解决 blocker 或唯一测试证据必须保留；已完成但未沉淀的先提炼；只有重复且可再生的低重要度目录才能精确删除。

### 验证证据
- 本批从当前 350 个 tracked 和 37 个 untracked Markdown 可信候选中，聚合写入 15 张 Obsidian 笔记：11 张工程知识、2 张决策、1 张任务索引和 1 张 resolved 问题卡。
- 15/15 staging 正文回读一致，固定章节正确，双向链接缺失 0；索引重建 `note_count=172`。首次发现的 4 个不精确旧标题链接在备份 3 张目标卡后修正。
- 仓库 manifest 为 `docs/learning/obsidian-document-migration-manifest.md`；原始产品数据、备份正文和 quarantine 内容没有复制到个人 Vault。

### 当前边界与风险
- `.planning` 的 checkbox 和状态字段可能漂移，目录日期也不能证明已完成；到期清理必须结合正文、正式文档和 Obsidian 覆盖情况判断，拿不准就保留。
- 删除后的 planning 目录无法恢复；非临时资产、受 ACL 影响的 pytest 目录和活动计划目标不属于清理范围。

### 可复用结论
- 长期知识库保存“可复用结论 + 权威来源 + 时间线”，临时 planning 保存“当前推理轨迹 + 过程检查点”；二者职责不同，不能互相替代。
- 一周保留期只提供候选窗口，最终删除权来自重要度审查和沉淀回读，而不是日期或 checkbox。

## 2026-08-31｜v0.4.0 受治理运行时发布与 API 三段式授权边界

### 解决的问题
- 多日的销售物流分析、RBAC、部门成员关系、资源授权、知识库 Release 与隔离改动长期共处于脏工作树，难以形成可验证的发布基线。
- 业务分析、workspace、观测、Bad Case 与报告入口曾混用默认角色、API Key、Feature Flag 或晚于业务反序列化的鉴权，导致匿名访问、越权读取或完整性错误先于所有权判断的风险。

### 做了什么
- 发布开发版本 `v0.4.0`（提交 `28d0240`），将受治理销售物流链路、Formal RBAC、Department Membership、Resource Authorization、可读知识库目录、Profile 草稿和知识库 Release 管理收敛到一个可继续验证的基线；随后提交 `2ecee2d` 修正确定性 Ruff CI gate。
- P0 API 边界统一为“认证身份 → 服务端重算能力 → 资源范围/所有权 → 业务服务”：新增 `business.analytics.execute` 与 `system.badcase.read` 能力，观测全局端点收紧为审计能力，业务 detail 绑定 `actor_id + authorization_revision`，聊天入口拒绝匿名和仅部署 API Key 的管理员替代。
- Alembic `20260831_0035` 只为内置角色补齐增量能力绑定，并提升授权 revision；历史 0031 冻结契约不被回写。
- 可读知识库页独立于管理 API：`FF_V2_KNOWLEDGE_BASE_READ_VIEW` 在本地验证开启、示例关闭，只投影当前 actor 的 QUERY Grant 与 active Release，草稿、任务和管理状态不泄露给只读用户。

### 为什么这样设计
- Feature Flag 只能控制能力是否暴露，不能取代身份或能力判断；API 进入业务层前必须已获得服务端 AuthorizationContext。
- 角色能力、资源范围和数据版本是正交控制面：有 `knowledge.kb.read` 不等于能管理 KB，有 QUERY Grant 也不等于可读未发布候选。
- 迁移要保持历史版本不可变；当前角色目录增加能力时，用新 revision 明确升级而非篡改已执行 migration。

### 核心链路 / 关键文件
- `apps/api/app/api/auth.py` / `application/effective_capability_service.py`：认证与能力事实源。
- `apps/api/app/api/observability.py`、`api/chat.py`、`api/workspace_routing.py`：先鉴权再进入受保护 API 的入口。
- `apps/api/alembic/versions/20260831_0035_api_boundary_capabilities.py`：内置角色增量能力绑定。
- `apps/api/app/application/readable_knowledge_base_service.py`：QUERY Grant × active Release 的安全可读投影。

### 验证证据
- API P0 定向业务/鉴权/健康集合 `52 passed`；观测 P2/P7/P11 `20 passed, 3 skipped`；0031/0035 迁移回归 `9 passed`。
- 当前本地库已升级至 `20260831_0035`；RoleStore 回读确认 admin 获得业务分析与 Bad Case 读取、analyst 获得业务分析，authorization revision 为 26。
- 可读知识库目录相关后端 44 项、文档 API 59 项、前端 36 项、配置同步 26 项及生产构建通过；真实 Zhang San 投影为 0 QUERY Grant/0 可见 KB，页面如实显示无范围而非管理权限错误。

### 我必须理解的技术点
- 401 表示没有可信身份，403 表示身份已确认但缺少显式能力；范围/所有权检查不能被放到 payload 解析之后。
- 只读资源目录是授权事实的投影，不能成为浏览器手选检索范围或 admin DTO 的兼容出口。
- `v0.4.0` 是开发发布，不等于 Resource Authorization 已获 enforce/cutover 批准。

### 当前边界与风险
- 当前 HEAD 已在 `v0.4.0` 标签之后追加 Ruff gate 提交；发布后还有报告完整性、附件路由、企业制度问答路由和会话标题的未提交工作。
- 当前未重跑一个干净工作树上的完整后端/前端 Gate；资源授权 enforce 仍受 P0/P1 修复与人工切流门禁约束。

### 60 秒面试表达
> 我把一批跨越分析、知识库和授权的改动收敛成 v0.4.0 开发发布，但没有把“发布”说成“自动切流”。核心是把受保护 API 统一为认证、服务端能力、资源范围/所有权再进入业务服务：匿名是 401，缺能力是结构化 403，观测、业务详情和报告不再靠默认角色或晚到的校验兜底。与此同时，只读知识库页只展示 QUERY Grant 与 active Release 的交集，管理候选和后台 DTO 不会泄露给普通会话。定向 API、观测和迁移回归通过，但完整 Gate 与资源授权 enforce 仍明确保留人工门禁。

## 2026-09-01｜声明式 Skill 必须编译进唯一 ExecutionPlan

### 解决的问题

- 企业系统需要扩展 Skill/Agent 能力，但动态 `SKILL.md`、模型候选或 Catalog 若直接成为执行入口，会新增授权事实源、调度器、数据访问路径和不可复现的版本解析。

### 核心设计

- Skill 是 Execution 层的固定版本声明，不是 Capability、Tool、插件代码或 Todo。P1 仅发布代码定义、哈希封存的管理员只读 Catalog；不扫描目录、数据库或网络，不启用模型选择或执行。
- P2 只接受服务端生成的 exact pin：分别核验 functional permission、execution capability、source capability、有效 ScopeGrant、预算与 `PlanValidator`，然后经既有 `ExecutionScopeBinding` 生成一个 scope-bound `ExecutionPlan`。
- `ExecutionPlan` 仍是唯一 capability DAG，`PlanExecutor` 仍是唯一 micro-DAG 调度器；Skill 本身不能携带 SQL、凭据、物理资源、Tool callable、重试/并发控制，也不能直达 Evidence、Analysis、Citation 或 Delivery。

### 验证证据

- P1 定向 P1/domain/executor 回归 `36 passed`，Ruff 通过。
- P2 单元/负向与相邻 ExecutionPlan/ScopeGrant 回归通过；后端全量 `3,545 passed, 0 failed, 0 errors, 8 skipped`。

### 当前边界与风险

- P3 的 ExecutionBatch-first 五层适配与 TaskProgressView 尚在实施；设计接受和 default-off 编译基础不等于 chat/SSE/生产流量已经接入。
- Evidence 不足必须停在既有链路中，不能由 Skill 或进度投影暗中重建计划、重新检索或扩大范围。

### 可复用结论

- 扩展能力的安全顺序是：**固定 pin/效果级别 → 三类权限命名空间 → ScopeGrant/预算/计划校验 → 唯一 ExecutionPlan → 唯一 PlanExecutor → Evidence → Analysis → Delivery**。任何跳过其中一层的“方便接线”都应按新的跨层能力处理，先有 ADR 和 Owner Gate。

## 2026-09-02｜P3 用真实唯一执行器闭合 ExecutionBatch-first 五层路径

### 解决的问题

- P1/P2 已能发布和编译固定 E0 Skill，但若 P3 只在 fake 或历史 raw `EvidencePack` 路径上验证，就无法证明它保留了唯一 `ExecutionPlan`、一次执行 batch、Evidence 谱系与 Analysis/Delivery 权威边界。

### 做了什么

- P3 将 exact P2 compilation、Routing-owned Analysis Directive/Decision、ScopeGrant、runtime、Evidence requirement、locale/timezone 封入 `FixedE0PrimaryContextPacketV1`；只让既有 `CurrentOrchestrationRuntime -> PlanExecutor` 产生一个 sealed `ExecutionResultBatch`。
- Evidence 只接收该 batch，缺证据即产生有限结果且剩余检索为零；Analysis 通过 V2 handoff 消费封存的 Routing 权威，Delivery 只使用 Evidence-owned citation identity 和 canonical catalog hash。
- `TaskProgressViewV1` 只投影 sealed plan/batch/AgentRunStateV2，不执行、重试、恢复、扩大范围或写 Todo。

### 验证证据

- 定向 Skill/Execution/Evidence/Citation `128 passed`，配置同步 `5 passed`，完整后端 `3,601 collected / exit 0`，评测 `117 passed, 31 skipped`，相关 Ruff PASS。
- 正向链路用真实 `PlanExecutor` 一次 Tool 调用到达 `delivery_ready`；授权 scope 和 stale plan 的负例均为零 Tool 调用。

### 当前边界与风险

- P3 是内部、default-off 技术 Gate，不接 chat、HTTP/SSE、持久化或生产流量；关闭 `FF_V2_SKILL_FIXED_E0_PRIMARY_V1` 与 `FF_V2_TASK_PROGRESS_VIEW_V1` 后既有行为不变。
- P3.5 的真实 Bad Case 三阶段因果证据为零，动态 Delta/PlanAmendment 仍必须停在证据 Gate 外。

### 可复用结论

- 对跨层新能力，最有价值的验收不是“每层 fake 都能通过”，而是**以唯一真实执行器生成的 sealed batch 驱动完整的 Evidence → Analysis → Delivery 链路**；若发现 handoff 版本或对象属性不一致，应修正合同闭包，不得在下游重建路由、执行或引用事实。

## 2026-09-03｜先封存副作用准入，再让附件能力由 Delivery 唯一投影

### 解决的问题

- 新 Effect 与临时附件分析都可能诱发“聊天层直接执行、下游补授权或失败退回旧链路”的跨层越界；副作用的持久化设计还暴露出 Snapshot、Outbox 与 Record 互相哈希时不可构造的风险。

### 做了什么

- P4-A1 仅新增不可变的 Governed Effect 领域合同和纯 admission validator，精确绑定 Request、Plan、ScopeGrant、Runtime、E1/E2、审批、幂等和过期；没有接入 Tool、数据库、路由、SSE 或真实写入。
- 附件全文能力按单一 `ExecutionPlan/PlanExecutor → Evidence → verified Analysis → Delivery` 链路扩展到 feature-gated Primary facade；ChatService 只在已授权 RoutePlan 后投影 Delivery 兼容文本，不能读附件、建引用、执行工具或回落 legacy。
- P4-A2 的持久化草稿在发现密封哈希循环后撤回，保留为待 Owner 审阅的设计问题，而不是以不可审计的“先落库再修”继续推进。

### 为什么这样设计

- 不可变 ref 和稳定拒绝码先把“是否有资格产生 Effect”变成纯可重放判断；真实写入、Outbox、重试和补偿才能有受审计的后续位置。
- Attachment 的事实、覆盖范围和 citation identity 必须分别由 Evidence、Analysis、Delivery 持有；聊天 transport 不能重新解释它们。

### 核心链路 / 关键文件

- `apps/api/app/domain/agent_run/governed_effect.py`：P4-A1 纯合同与准入校验。
- `docs/reports/skill-runtime/p4-a1-gate-2026-09-03.md`：P4-A1 无流量 Gate 证据。
- `apps/api/app/application/chat_service.py` / `apps/api/app/application/delivery_planner_v1.py`：附件受控投影边界。

### 验证证据

- P4-A1 合同 `12 passed`、相邻 Execution/Skill `73` 项、冻结评测 `117 passed, 31 skipped`；稳定工作树完整后端 `3,634` 项 exit 0。
- 附件 Batch 6 聚焦/相邻后端 `231 passed`，前端 `95 files / 423 tests passed`，生产构建和真实 `Container()` 构造通过。

### 当前边界与风险

- P4-A2/P4-A3/P4-B 尚未实现；真实 Effect 和 E1 语义仍需 Owner 决定。附件真实聊天人工验收与全局 Resource Authorization cutover 也未完成。

### 可复用结论

- **跨层能力先闭合 authority，再接持久化或 transport。** 先冻结 refs/拒绝码和唯一执行链，再用真实执行器做 Evidence→Analysis→Delivery 回归；若存储拓扑无法构造，应停在设计 Gate，而非以 Chat、数据库或 fallback 暗中绕开。

## 2026-09-04｜Canonical Organization 授权与 Release-bound 多 KB 语义选库

### 解决的问题

- V1 的 Organization Grant 与 V2 Department membership 不是同一授权事实，强行 enforce 会让 ACTIVE 用户失去全员政策库；多个活动 KB 各自固定不同 ProfileIndexVersion，也不能以“统一索引”为由重发全部 Release。

### 做了什么

- Owner 将 `organization-default` 定义为所有 `ACTIVE && is_active` 用户的唯一动态群体。V2 只接受服务器配置的该 ID，保留 `ORGANIZATION_GRANT` 来源、Grant 有效期和独立 `knowledge.query.execute` 前置；真实比较收敛后本地模式切为 `enforce`。
- 语义选库使用授权候选的 request snapshot，逐个验证每个 KB 的 Release/Profile/embedding fingerprint，只生成一次 query embedding 后联合召回；`AuthorizedResourceSelector` 仍是唯一 rerank 与 Execution 计划权威。
- `kb1` 通过受治理 registry 软删除；两份有文档但无 Release 的 legacy KB 只完成 hash-verified 资料审查，因 first-Release profile 尚待 Owner 确认而不发布。

### 为什么这样设计

- 动态群体授权不能退化为 per-user Grant 或 synthetic membership；两者都会制造会漂移的第二授权事实源。
- Snapshot 允许每个 KB 各自固定不可变 ProfileIndex。只要 fingerprint 相同，联合检索不需要重发 Release；任何版本或范围错绑应 fail closed。

### 核心链路 / 关键文件

- `docs/decisions/2026-09-04-canonical-organization-active-user-authorization-v1.md`：动态 Organization 语义与回滚边界。
- `apps/api/app/application/authorized_resource_routing_service.py`：snapshot-bound 候选闭包。
- `apps/api/app/application/knowledge_base_profile_semantic_index.py`：独立 ProfileIndex 联合查询。

### 验证证据

- 实际七项用户/资源投影全部 `SAME`，Access Review `READY`，authorization revision 为 28。
- 后端完整 `3,923` 项零失败；前端 `95 files / 430 tests`、生产构建、Ruff 和 API readiness 通过。

### 当前边界与风险

- 本地 `enforce` 不等于生产批准；两个 legacy KB 仍无 Release，API runtime `0.0.0` 与发布 manifest `0.4.0` 仍需以正式发布处理。

### 可复用结论

- **动态授权与语义选库都必须以封存服务器事实为输入。** 先把群体/ScopeGrant 语义与真实 comparator 闭合，再在精确 Release/Profile snapshot 内联合检索；不要以复制权限、重发全部索引或低置信度草稿替代 Owner 决策。

### 2026-12-09 补充：多目标按知识子问题缩窄，而非重新授权

- 12/8 的候选接线将知识 Goal 的独立文本送入 snapshot-bound selector，仅在全授权、多 KB 且无显式 KB/文档/附件约束时介入；业务 Goal 不混入选库查询。返回仍经 `_require_narrowed_upper_grant` 复核，不增加 KB 或来源。
- 源码区分不可用/无结果保留既有授权上界，与越界/版本类错误拒绝；显式资源不是新的候选召回机会。复用时分别覆盖收窄、不可用、范围错误、关闭和显式资源保真。
- 原始 `.tmp/verification/kb-semantic-selection.xml`（12/8 09:15 +08:00）：83 项，0 失败/错误/跳过，含独立 Goal 查询收窄、不可用降级、越界拒绝、关闭保留的 4 项多目标测试。该批为局部测试记录，未附全树源码哈希，不证明真实嵌入、共享加载或发布。

## 2026-09-07｜端到端能力先按可信边界状态机验收

### 解决的问题

- 附件功能容易被“上传成功”“SSE 已建立”或页面局部状态误判为可信回答已完成，导致权限、路由、执行、核验、交付和会话恢复中的真实失败边界被掩盖。

### 核心方法

- 按固定顺序追踪：可信身份与版本 → QueryEnvelope/共享上下文 → RoutePlan/ScopeGrant → 单一 Execution 链 → Evidence → verified Analysis → Delivery/SSE → 同一身份和会话下的持久化恢复。
- 每一步只验证该边界能证明的事实：上传只证明准备资源；SSE 只证明传输；`/healthz`/`/readyz` 只证明服务可响应；任何一个都不替代端到端业务验收。

### 形成依据

- `docs/reports/2026-09-05-system-security-remediation.md` 记录后端 3,877 passed、评测 120 passed、前端 493 passed 及分层复测；`docs/architecture/owner-learning/01-attachment-end-to-end.md` 的隔离附件链路测试为 20 passed。

### 可复用结论

- **以可信边界状态机而非 UI 症状验收五层能力。** 取消、拒绝、partial、服务不可用与成功必须保留不同终态；若某一步没有对应证据，就只能报告该边界未验证，不能把上游或下游的成功外推为整体成功。

## 2026-09-08｜统一受治理报表只能沿唯一五层主链演进

### 解决的问题

- 旧固定月报链路与通用 `/api/reports/generate` 不是同一运行时权威；若直接放宽 `ReportSnapshotV3` 的月度语义或另建 Report Executor，会产生静默合同变更和第二条跨层执行链。

### 核心设计

- Owner 已接受的统一报表 ADR 将按需标准/临时报表挂接为 `delivery.report_request` Goal 的 `ReportRequestPlanV1` sidecar：Query Routing 固定请求与范围，既有 PlanExecutor 执行数据能力，Evidence/Analysis 闭合事实与引用，Delivery 冻结 Snapshot 并复用同一 RenderModel 导出。
- `ReportSnapshotV4` 为 V3 的增量 schema；V3 的月度 literal、哈希和历史授权模型不被放宽或伪迁移。周期计划是控制面触发器，不能读取会话记忆、伪造 actor/ScopeGrant 或自行执行数据/分析/渲染。

### 验证与边界

- `docs/reports/governed-report-analysis-reviewed/acceptance.md` 记录 59 项定向测试、Ruff、差异检查和 Skill 打包校验通过；ADR 接受不等于运行时接线、迁移、生产切流或动态规划已完成。

### 可复用结论

- **新交付形态应复用既有五层权威链，以增量合同表达新语义。** 控制面只能提交受服务端授权的请求；它不能成为第二个执行、证据、分析或交付引擎。

### 2026-12-09 补充：报表工作方式不由渲染器决定

- 区分标准月报、专题简报和有界调查，再独立指定 inline/报告及获准格式；不能把明确专题或调查静默降为全公司月报。标准报表不默认启动调查；分析缺口由受预算约束的 Execution 补证，不允许模型或渲染器自行取数。
- 报表 ADR/计划要求冻结已核验快照与 Evidence 引用，渲染器严格消费它们。三份 HTML 是样稿；计划保留期间解析、区域条件丢失及原因调查未接通的基线，后续以同源三类问题的正确数字、权限、引用与版本验收，不凭样稿宣布已实现。
- 复用入口：`docs/decisions/2026-12-09-report-agent-work-modes.md`、`docs/plans/2026-12-09-report-agent-execution.md`；专题、真实调查与生产渲染仍待验证。

## 2026-09-09｜报表迁移和技术门禁不等于生产放量

### 核心方法

- 受治理报表的迁移验收采用“备份 → 副本演练 → 原库 hash/计数复核 → 实际升级 → quick_check/schema guard”的顺序；通过后仍把服务重启、真实角色映射和目标用户放量保留为独立 Owner gate。
- `ReportSnapshotV4` 仅增量承接已验证的 Analysis/Citation 闭包；周期 worker 仅承担时钟、租约、就绪和受控请求提交，不能越界执行 SQL、Evidence、Analysis 或 Delivery。

### 可复用结论

- **技术门禁证明代码与本地数据状态可复现，生产放量证明真实权限和运行边界被批准。** 两类证据不可互相替代；长运行 smoke 也必须明确真实组件与 fixture 的边界。

## 2026-09-10｜发布证据必须与冻结版本和验证范围绑定

### 解决的问题

- 跨附件、路由、报表、权限和前端的一批工作需要收敛为开发版本；如果把历史全量 Gate 或本地合成视图直接写成当前发布或真实模型 E2E 成功，会掩盖验证边界。

### 做了什么

- 将代码、版本化合同、迁移、配置示例、测试和文档集中于 `df349ae6`，并建立 `v0.5.0` 标签；发布报告逐项记录本次 294 后端、219 前端、86 evaluation、17 桌面启动器定向结果及未跑的全量回归。
- 附件 `attachment-document.v2` 固定模板只消费 typed、已核验的数据；建议按条目绑定事实前提，已完成 artifact 的复用键同时约束授权、附件、manifest、模型/配置和模板版本，刷新保持幂等。

### 为什么这样设计

- 发布可复现性、真实 provider 可用性和 Owner rollout 属于不同证据层。模板/复用不能通过组级连带删除、关闭核验或缓存瞬时失败来伪造交付完整性。

### 验证证据

- `docs/reports/2026-09-10-v0.5.0-release.md`：本次定向 Gate 和版本边界。
- `docs/reports/2026-09-10-attachment-fixed-template-and-reuse-v2.md`：108 后端、83 前端定向测试及 8 个合成视图场景；真实 GLM proposal 复验未通过。

### 当前边界与风险

- `v0.5.0` 不等于服务重启、权限扩大、目标用户 rollout 或真实 GLM E2E 已通过；后续工作树的 6 个前端改动也不属于该标签。

### 2026-12-11 补充：候选、主线修复与离线演示分别签收

- `adc7f4e0` 是 v0.5.2 候选点位，三个应用版本字段一致但本地无 v0.5.2 标签；本地 `origin/main` 跟踪点 `810804fd` 的工作簿夹具修复不是候选祖先，候选也未找到对应夹具/反例。独立 `e5ca3301` 仅是脱离分支的文档工作树说明。
- 演示通过合成数据及浏览器草稿适配器展示既有交互，不取得生产数据或模型权威。候选验收须按 SHA 重绑 CI、日志和产物；不借用主线记录，不将准备候选写成正式发布。入口：候选 changelog、当日日报及 Playwright 保存回执。

### 2026-12-15 补充：标签之后的修复不回填标签验收

- 本地 `v0.5.2` 为 annotated tag，指向 `c979ac71`；main/origin-main 跟踪点已到 `f11e2a61`，活动树仍为 `e7662586`。`810804fd` 工作簿夹具修复已是 main 祖先，修正 12/11 当时尚未整合的状态；没有查询远端或实际部署。
- `.tmp/verification/ci-model/run1/2/3/5/6.xml` 分别记录 73 项/41 失败、11 项全通过、39 项/1 失败、33 项/1 失败、67 项/39 跳过且无失败。末批实际通过 28 项，跳过均为缺少私有回放；重叠批次不能相加，也不能把跳过写成修复通过。回执缺乏完整源码 manifest，不作为当前整树或标签 Gate。
- `1a2a8c25` 将干净检出配置测试转到既有隔离镜像；`f11e2a61` 仅在私有回放文件不存在时跳过，其他读取异常不吞掉。可复用材料与本机私有捕获分别留证，不复制私有材料来凑公开 Gate。

## 2026-09-11｜双源问答必须先各自验证再统一交付

### 核心链路

- 记录查询沿既有 `Execution → Evidence → verified Analysis → Delivery`，不再直接输出 SQL 结果；知识＋记录请求用一个父 grant、两个受限 Goal 分别取证，任一侧失败即停止。
- 知识候选同时受事实支持与当前问题相关性校验；使用表头解释数值时，表头和金额行必须同时进入引用闭包。

### 验证与边界

- 真实住宿问答、受权订单和组合交付均已复验；前端隔离回放覆盖成功、授权拒绝和规则不足终态。
- 这不证明制度适用于任意订单，也不替代真实在线浏览器会话、全量后端 Gate 或 Owner rollout。

## 2026-09-14｜模型接入必须分离配置、发布、许可与实际调用

### 解决的问题

- 企业系统的模型调用并不只发生在最终回答：问题理解、改写、标题、Embedding、OCR、画像、文档重排、后台任务、重试和 fallback 都可能独立外发。只治理主回答工厂或只提供配置页，会留下隐蔽旁路。

### 核心方法

- 将连接草稿、不可变发布版本、用途绑定、资料版本×接收方×用途许可、owned session 运行绑定和实际调用前撤销复核视为不同事实；任何一个成功都不能替代其他事实。
- 每个请求先固定服务端身份、模式、版本与来源范围，再由用途代理进入受控 HTTP；每次真实发送及重试前重新检查当前权限和撤销。派生摘要、标题、Embedding 与 OCR 继续继承原资料限制。
- 继续复用既有权限、SecretProvider、预算、Execution 和 Evidence/Analysis/Delivery，不另建记忆、任务引擎或第二条模型编排链。

### 验证与边界

- 模型接入、会话、Embedding、OCR、画像、重排和前端均有多组聚焦回归；最新完整前端记录为 `129 files / 756 passed`。各组范围重叠，不累加为完整发布 Gate。
- 当前仅配置管理开关开启；network modes 与 Web Search 关闭。GLM 已导入加密草稿但未自动发布，也未创建资料外发许可。真实供应商、真实内网、后台入库与完整后端/evaluation Gate 仍未完成。

### 可复用结论

- **模型可配置、可连接、可用于某用途、某份资料可外发以及某次请求实际获准，是五类不同证据。** 先完成全出口清点，再逐调用准入；没有对应证据时明确拒绝，不能让辅助模型、缓存、恢复任务或 fallback 绕过控制面。

## 2026-09-16｜Embedding 发布以冻结快照和 CAS 激活隔离重建风险

### 解决的问题

- 模型配置更新后，旧向量不能只凭声明的型号或维度继续被视为兼容；候选索引构建失败或多个管理员并发激活时，也不能覆盖当前可用版本。

### 核心方法

- 先冻结已通过用途探针的不可变 Embedding 配置快照，再让候选索引绑定该快照并保存每行真实 fingerprint。
- 激活请求必须显式列出知识库和候选索引版本；服务端逐目标复核 `knowledge.release.manage`、ready 状态、artifact、fingerprint 与 snapshot 绑定，全部通过后才以 CAS 切换活动指针。
- 缺少 readiness、越权、索引不兼容或并发冲突均保持原活动指针。配置冻结和指针激活不能替代资料外发许可、真实知识库重建或 Owner rollout。

### 形成依据

- `20260916_0049` 将索引 fingerprint 扩为 256 字符；`embedding_snapshots.py`、`embedding_snapshot_readiness.py`、`knowledge_base_release_validator.py` 与 `index_rebuild_service.py` 形成冻结、验证和激活边界。
- `docs/reports/2026-09-14-model-access-implementation-status.md` 记录数据库备份/迁移预演以及快照/API/容器定向复核通过；尚未对业务知识库执行重建或切流。

### 2026-09-18 激活补充

- Owner 批准候选文档只在“精确来源版本 + 精确 Embedding 接收方 + embedding 用途”的活动许可下外发；5 个活动知识库完成候选重建，并切入快照 `a1bdf5a83214469483db5041080c558a` 对应的同一真实 fingerprint。
- 第一次激活在模型 CAS 前因连接探针超过 15 分钟有效期而失败，已恢复全部旧 KB 指针；激活服务在最终提交前重跑固定探针后，第二次以 revision 4 成功。
- SQLite 只读回读确认 5 个活动 Release 均为 ready，document index schema 为 `knowledge-base-document-index-version.v1`，聚合 chunk 数为 673、2748、133、91、273；T03 新产物保持 19 行与 19 个行引用。
- 这次闭环证明“提交时新鲜度”必须与“候选构建成功”分开验证；完整后端、前端、Evaluation 和网络三模式 Gate 仍未执行，后续搜索发布 revision 5 也不能改写本次 revision 4 的历史证据。

### 可复用结论

- **“不可变候选 + 可比较指纹 + CAS 活动指针”把构建成功、兼容验证和上线切换拆成三类证据。** 任一步失败都不应修改当前活动版本；跨模型或跨索引发布可沿用同一顺序，但仍需各自的权限、数据许可和完整 Gate。

## 2026-09-17｜公开 Web Search 必须把摘要限制贯穿五层与 Citation

### 解决的问题

- 免费搜索结果页通常只提供标题、链接和摘要。如果模型或前端把摘要描述为“已阅读网页正文”，会让来源覆盖范围、引用身份和事实可信度发生静默膨胀。

### 做了什么

- 将无登录 Bing 浏览器搜索作为 `web.search` Execution 能力接入唯一五层主链，输出 typed `public_web` 结果；缺少运行时、权限或执行失败时明确终止，不回退普通模型直答。
- Evidence 对未抓取正文的结果保留 `PUBLIC_WEB_SNIPPET_ONLY`，Analysis 只消费受治理候选，Delivery 和 SSE/前端继续使用同一 Citation 身份展示公开 URL。
- 本机启用 model access、network modes 和 web search；示例环境全部保持默认关闭。

### 为什么这样设计

- 搜索可达性、摘要证据、正文已读取和事实已核验是四种不同证明。限制码必须跨层保留，避免任一层通过自然语言或二次映射扩大证据含义。

### 核心链路 / 关键文件

- `web_search_execution_plan_compiler.py` / `web_search_tool.py`：固定目标、预算、授权与 typed 执行结果。
- `web_search_primary.py` / `domain/evidence/normalizers.py`：唯一五层编排与摘要证据限制。
- `schemas/events.py` / shared types / `sseParser.ts`：复用同一 Citation/SSE 合同。

### 验证证据

- 真实固定公开问题返回 `ready` 和 5 条 `public_web` 引用。
- 后端搜索主链 98 项、前端引用与模型配置 71 项通过；TypeScript、Ruff 与差异格式检查通过。

### 当前边界与风险

- 首版不抓取网页正文，不证明目标网页内容已核验；完整后端、前端、Evaluation 与三模式发布 Gate 未运行。
- Bing 页面结构和验证策略属于外部变化面；失败必须保持显式，不得切到无证据模型回答。

### 60 秒面试表达

> 我把免费 Bing 搜索作为受限工具接入既有五层主链，而不是另建模型旁路。Execution 只返回公开标题、URL 和摘要，Evidence 强制携带 snippet-only 限制，Analysis 不能超出证据，Delivery 复用同一 Citation ID。真实单点返回 5 条引用，后端 98 项、前端 71 项通过；同时明确没有抓正文、没有读取业务资料，也没有把定向测试冒充完整发布 Gate。

## 2026-09-21｜长耗时受治理任务要同时对齐预算、稳定身份与可见进度

### 解决的问题

- 云 Embedding、结构化附件分析和独立声明核验可能持续数十秒。若 Execution 总预算短于合法 provider 调用，调度器会把仍在受控执行的任务提前取消；若为了改善等待体验而直接流出模型草稿，又会绕过 Analysis 与 Evidence 门禁。
- 模型生成的数组位置不是稳定身份。finding 数量、顺序、去重或表格形状一变，解释和建议绑定的数字下标就可能越界，并触发高成本整份 repair。

### 核心方法

- 先分别建模 provider 单调用上限、Execution 共享预算和端到端交付预算；上层预算必须覆盖允许发生的下层调用，但调整预算不能扩大授权范围、调用次数或重试边界。
- 模型只返回内容与 Evidence ID，结构校验后由服务端根据共享 Evidence ID 保守建立事实依赖；被依赖事实先独立核验，解释和建议再核验，失败内容不进入 Delivery。
- 等待阶段只发送不含业务载荷的同阶段进度快照；verified Delivery 形成后，才能把兼容文本拆成可逆拼接的 `answer_delta`。进度和内容是两种合同，不能相互替代。

### 形成依据

- `docs/reports/2026-09-20-attachment-live-template-repair.md` 记录数字前提索引导致真实 repair 超时；改用 Evidence ID 后，从零真实请求完成 9 次独立核验，7 个候选获支持、2 个建议被剔除，64 项定向测试通过。
- `docs/decisions/2026-09-21-knowledge-skill-cloud-latency-budget-v1.md` 将 `knowledge.answer-policy@1.2.0` 的共享 Execution 预算从 10 秒调整为 60 秒，与当前云 Embedding 受控上限一致，同时保持最多 3 个授权库及其他治理边界不变。
- `docs/api/execution_task_progress_v2.md` 与系统运行指南记录同阶段保活和验证后分段交付边界；当日在途实现尚无完整 Gate 报告。

### 可复用结论

- **长耗时任务不能靠单一 timeout 或“边生成边展示”解决。** 先对齐各层预算，再用稳定证据身份建立依赖；等待阶段传进度，只有通过独立核验的内容才能进入 Delivery。该顺序适用于知识检索、附件分析、报表和其他云模型能力。

## 2026-09-22｜多知识库请求级 Embedding 与融合后全局重排

### 解决的问题

- 授权三库检索虽然由 worker 并发执行，但旧链在每库内部调用同一 CrossEncoder；模型受进程锁串行，三次调用约 8.1、6.4、6.4 秒，总 Retrieval 约 20–21 秒。
- 优化不能把不同 KB 的授权、Release lineage、表格上下文或 Evidence identity 合成一个虚假资源，也不能用结构调用次数下降冒充真实质量与延迟达标。

### 做了什么

- 在 `AnswerService` 进入 KB workers 前构造只活在请求内的不可变 `RetrievalRequestContext`，三库共享一次 query Embedding；请求向量不持久化，也不进入进程全局状态。
- 每库保留精确 snapshot 与授权输入，只做 raw Hybrid recall；候选用既有 `RRF(k=60)` 和 Evidence identity 融合去重，再把有界 Top30 交给一次全局 CrossEncoder。
- CoverageSelector、标识符完整性、表格起始上下文和访问权复核在全局重排后执行；表格身份包含 KB/file/table，最终仍只生成一个 EvidencePack。
- `FF_V2_GLOBAL_KB_RERANK_V1` 与 typed `RetrievalProfile` 提供双重回滚；关闭任一控制并重启即可恢复逐库重排，不重建索引、不改变 Citation/SSE。

### 核心链路 / 关键文件

- `apps/api/app/domain/retrieval/request_context.py`：请求级规范化查询、prepared vector、fingerprint 与调用计数。
- `apps/api/app/application/retrieval_service.py`：raw recall、RRF/去重、全局 rerank 与 post-rerank 安全补全。
- `apps/api/app/domain/retrieval/selection.py`：Coverage 和跨库表格上下文预算。
- `docs/decisions/2026-09-22-multi-kb-global-rerank-v1.md`：授权、失败、Trace、评测和回滚权威。

### 验证证据

- 三库结构测试：一次 `embed_query`、一次 30 对全局 rerank；逐库回滚路径恢复三次调用。
- 冻结评测 `145 passed, 31 skipped`；Multi-KB 定向/配置 `97 passed`；配置镜像 `76 passed`；legacy 调用顺序修复后受影响套件 `28 passed`；Ruff 通过。
- scoped backend 曾为 `5902 passed, 39 skipped, 5 failed`，修复后没有完整重跑；真实在线 A/B 被交互式认证门禁拒绝，不能宣称完整 Gate 或目标 P50 已通过。

### 当前边界与风险

- Owner 仍需审查路由优先级、逐资源 snapshot/ScopeGrant 绑定、表格隔离和 Citation 对应；真实 Recall、Citation Accuracy、Coverage 与 P50/P95 必须在同一授权样本上配对验证。
- 受保护标识符和完整表格事实可能合法扩展 nominal Top30；Trace 必须记录实际输入数量。任何授权、lineage 或 Evidence 完整性错误继续 fail closed。

### 可复用结论

- **先在请求内去重确定性模型输入，再在授权资源各自召回后融合批处理。** 性能优化的安全单位是“同一请求里的共享计算”，不是共享授权或共享版本；结构调用次数、冻结评测和在线 A/B 必须分别验收。

## 2026-09-23｜Fixed E0 请求级多知识库检索接线

### 解决的问题

- `FF_V2_GLOBAL_KB_RERANK_V1=true` 只被 `AnswerService` 兼容链消费；正式 Fixed E0 聊天仍把 2–3 个知识库编译为逐库 Tool 节点。开关已开、回答成功都不能证明正式链使用了 Global 策略。

### 做了什么

- 在既有 `knowledge_search` Execution 扩展点增加默认关闭的 `FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1`；2–3 库范围编译成一个 hash-sealed 请求级节点，单库与 flag-off 仍保留旧计划。
- 节点只封存严格的 `evidence_fusion` / `retrieval_finalized` ranking stage；Tool 必须与运行策略一致，不能从节点数量、结果形状或进程开关反推。
- Global 路径按路由顺序完成逐库 raw Hybrid，复用既有 RRF、Evidence identity 去重、单批 CrossEncoder 与 Coverage；Evidence 只跳过重复融合，仍执行 provenance、admission、sufficiency 与 Citation 治理。
- 任一库拒绝、撤权、超时、Release/lineage 不一致或结果不完整时，正式请求整体拒绝；不把失败库伪装成零命中，也不回退第二条编排链。

### 为什么这样设计

- 性能策略必须接在实际生产调用链的声明式扩展点上。请求级协调属于 Execution，但 Evidence、Analysis 和 Delivery 的事实边界不因减少 Tool/模型调用而移动。
- source/KB pair set 负责授权等值，route order 负责调用和确定性 tie-break；实时守卫可以规范排序校验，但不能因此改写检索顺序。

### 核心链路 / 关键文件

- `docs/api/knowledge_skill_multi_kb_retrieval_v1.md`：节点输入、scope/lineage、failure 与 rollback 合同。
- `fixed_e0_skill_plan_compiler.py` / `knowledge_retrieval_contract.py`：一个 sealed 节点与严格 ranking-stage 解析。
- `agent_tools.py` / `retrieval_service.py`：逐库受权 raw recall 和请求级 finalize。
- `plan_executor.py` / `tool_payload_adapters.py`：精确 source/KB pair、PlanRef 与逐项 lineage 交接。

### 验证证据

- Phase 7 先证明旧正式链未经过 Global 边界；中间态 scoped backend `5909 passed, 39 skipped`。
- 最终接线相关 7 个测试文件重跑到 100%、退出码 0（149 个测试节点），受影响 Python Ruff 通过。
- 真实登录单问：3 库、1 个请求级 Tool、1 次 30 对 CrossEncoder，Retrieval `12,898 ms`；旧同题三次诊断为 `20,620 / 20,324 / 20,850 ms`。这只是方向性单样本，不是 A/B 或分位数。

### 我必须理解的技术点

- 配置启用、代码存在、正式调用链接入和在线验收是四种不同证据。
- 多库 pack 没有可信的统一 index version；每条 excerpt 必须携带并复核自己的 source/KB/Release lineage。
- 一个 Tool 调用减少的是调度与模型批次，不是授权资源读取数，也不能改变 whole-request fail-closed 语义。

### 当前边界与风险

- 公开 Trace 只记录库序号，单样本不能独立证明序号到具体 KB/Release 的映射；多问题 Gold、受控 A/B、可信 P50/P95、Owner Citation 审查和最终工作树完整后端 Gate仍待完成。

### 60 秒面试表达

> 我发现全局重排虽然已经实现并开了配置，但正式 Fixed E0 聊天根本没经过它，所以没有拿成功回答冒充上线证据。我在现有 knowledge_search 扩展点把 2 到 3 库封成一个请求级节点，逐库授权和 Release 先固定，各库 raw recall 后再做 RRF、稳定身份去重和一次全局重排，Evidence/Analysis/Delivery 不变。旧同题 Retrieval 约 20.3 到 20.85 秒、三次重排；新正式链单样本 12.898 秒、一次重排。两层开关都能无代码回滚，同时明确单样本不等于 P95 或质量验收。

## 2026-09-24｜多目标路由的需求保真、逐目标授权与版本化澄清

- 复合请求先保存原始 requirement span/hash，再区分 purpose、subject、semantic goal 与 execution node；四类身份不能互换，也不能让模型合并或遗漏原始要求。
- 确定性槽位、资源身份、ScopeGrant、Release 和依赖边按 goal 独立求解；请求级资源并集不能补齐单个目标的缺失身份或授权。
- 尚需澄清时只生成不可执行的授权上界证明，保存确认过的文档身份摘要和 scope seal；不得预发最终 ScopeGrant。
- PendingRouteState 必须版本化；恢复时重新核验 ACL、活动 Release、授权 seal 与状态版本，并用 CAS 推进，失败继续不可执行。
- 资料目录的多主题回答用 ordered dimension 贯穿 Analysis claim 与 Delivery；每条 claim 只引用同一 KB、Release 和文档修订。
- P0 基线约 223 个节点、P4w 58 项、资料目录主题 7 项通过；各批次重叠，不相加，也不替代完整 Gate 或真实流量验收。
- 当前多目标能力只在内部 opt-in 方法中存在，P4 未完成、P5–P7 未开始；旧单目标链仍是默认，未新增第二 orchestrator 或 Memory。
- 权威入口：`docs/api/multi_goal_routing_v1.md`、`docs/decisions/2026-09-24-multi-goal-routing-and-execution.md`。

### 2026-09-25 补充｜可信原语义、当前请求授权与默认关闭接线

- P4aa 用 `OriginalGoalRoutingContextV1` 保存最小语义投影，并与初始 V4 状态同事务 AES-GCM 加密写入；AAD 绑定 request、actor/session、RoutePlan、Envelope hash、scope seal 和过期时间。
- 恢复先做 token/身份/版本先验和审计读取，再以当前 request 重签上界与逐 Goal Grant；旧语义只证明 provenance，旧 Grant 永不授权追问。
- 每轮重新核验 ACL、活动 Release、既有文档摘要与 seal；最后一轮先验证 `route-plan.v4` 再 CAS 关闭 pending，失败继续不可执行。
- `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1=false` 把 v2 candidate 与 P4 文档澄清接到既有 chat 边界；完整 v3/v4 计划仍以 `MULTI_GOAL_EXECUTION_NOT_ENABLED` 停在 Execution 前。
- P5a 只产出逐实例、带 hash 的非执行 `GoalExecutionResolutionV2`；无节点 Grant、动态结果引用或工具调用，P5 整体未通过。
- 迁移 `20260925_0051` 和 60 秒物理清理 worker 已有代码与定向测试；真实 DB 升级、独立 AES key、真实模型/工具和流量切换均未完成。
- Owner 固定首版边界：多知识 Goal 带会话附件整体拒绝；无权威版本依据的“最新/旧版”继续澄清。
- 验证记录：P4ac 相邻 108 项、旧 routing/slot/scope 141 项、entry 最终子集 78 项、旧路径 102 项、P5a 49 项及 Ruff 通过；集合重叠，不相加，也不替代完整 Gate。

### 2026-09-28 补充｜单一调度器、受控续接与 P6 证据边界

- P5 不建立第二套编排器：逐 Goal 编译仍生成既有 `ExecutionPlan` 形状并复用 `PlanExecutor._run_scheduler`；节点 hash 同时绑定 request、actor、父 Grant、逐 Goal Grant、Release、资源子集、依赖和输出类型。
- v3 Grant 保持 v3，不能为兼容旧执行入口强转成旧 `ScopeGrantRef`。前序结果只通过同请求、带类型和有效期的受控引用传递；权限拒绝整请求失败，普通失败按依赖传播，一个请求预算覆盖整个 DAG。
- 跨请求只向 Routing 暴露 opaque checkpoint ID。Execution 在当前 request Grant、当前 ACL/活动 Release、Goal 语义和 source-binding version 下审计解密；满足等值或单调收窄才跳过已完成节点，终态/取消清理密文。
- production knowledge adapter 复用既有 `KnowledgeSearchTool`，但仍须精确绑定 KB/document/Release、实时访问和 evidence membership；检索候选不能因进入多目标模式而绕开快照或引用边界。
- `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 与 `FF_V2_MULTI_GOAL_EXECUTION_V1` 都保持默认关闭。Alembic head 为 `20260928_0052`，真实迁移、独立 key、重启和流量审批未完成。
- P5 的 typed Goal result 不是最终答案。Evidence 必须按 `goal_id/requirement_id` 重新做准入、去重、覆盖和充分性，Analysis/Delivery 只能消费已核验对象；P6 未完成时聊天必须显式停止，不得拼接原始工具 payload 或伪造 Citation。
- 最终稳定验证记录：路由/执行/chat 93 项、检索/快照/兼容 47 项、既有 runtime 9 项，共 149 项通过，Ruff 通过；没有完整回归、真实模型、真实迁移或在线质量结论。

### 2026-09-29 补充｜版本化文档审核、逐目标交付与显式目录意图

- 文档事实的新鲜度不能从上传时间、文件名或 chunk 元数据推断。只有绑定当前 revision/content hash、候选 manifest 与活动 Release 的不可变审核记录，才能把业务生效日期带入 Evidence；缺日期继续安全拒绝事实交付。
- `release-document-review.v2` 在同一发布审核记录中增加逐文档主题标签，但普通主题来源只认活动 Release 的精确审核项。Evidence 准入前必须重读记录，不能用标题、片段词面或另一目标的证据补主题覆盖。
- P6b 的内部链保持 `Goal Evidence -> Analysis -> Delivery` 版本化边界；Analysis 只消费已准入 Evidence，Delivery 只投影既有 claim/evidence/citation 身份。当前只覆盖受限知识 Goal，真实资料时效未知时仍拒绝。
- “列出事实要点”和“列出资料文件”必须是不同输出意图。`document_catalog` 选择独立 `knowledge_catalog` 能力，读取当前授权活动 Release 的完整目录；普通 `list` 仍走知识事实路径，Top-K 片段不能冒充完整清单。
- 目录载荷目前只到 Execution，尚无 Evidence/Analysis/Delivery 消费，因此聊天不能交付目录；全文摘要、版本比较、产品、订单、导出和报告也不能由名称相近的工具代替。
- `FF_V2_KB_BUSINESS_DATE_REVIEW_V1`、`FF_V2_KB_DOCUMENT_TOPICS_V1`、`FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1` 及两个多目标开关均保持 `false`。迁移 `20260929_0053`、真实发布/检索、完整 Gate、重启和流量审批均未完成。
- 定向记录包括业务日期存储/配置 2 项、发布 12 项、Goal Evidence/chat 相邻 43 项、迁移 9 项、前端 39 项，以及后续主题/目录批次 15、24、42 项；集合重叠，不累计为总数，也不替代真实数据与在线验收。

## 2026-10-08｜可复现 CI 基线与逐用例覆盖账本

### 解决的问题
- 大型共享工作树的测试会受到私人 `.env`/local YAML、运行目录、Node 主版本、无权限缓存和并发编辑影响；单次定向通过或测试收集数不能证明完整 Gate。

### 做了什么
- pytest 在 collection 导入应用前切到独立 default-off/legacy 配置；local-on/enforce 用例从安全模板生成合成配置，不读取开发者私人文件。
- 用 Node 20/npm 10 对齐 CI，补齐 Playwright 精确 `fsevents@2.3.2` 锁项；Ruff 0.15.22 统一格式并逐文件核对 AST。
- 在冻结干净源副本中分片运行后端完整基线，用逐用例覆盖账本记录原结果、修复后的定向替换和并行新增用例，显式区分于“修复后单次完整重跑”。

### 为什么这样设计
- 配置意图、源码快照、工具版本和每个测试节点的最终结果必须同时固定，才能复现 CI；覆盖账本允许诚实收口长测试批次，同时保留每项来源和失败历史。

### 核心链路 / 关键文件
- `apps/api/app/tests/conftest.py`、`_configuration_surface_fixtures.py`：collection 前隔离与合成配置。
- `apps/api/pyproject.toml`：从 `apps/api` 运行时仍能解析根脚本。
- `apps/web/package-lock.json`：Node 20 精确依赖闭包。
- `docs/reports/2026-10-08-ci-repair.md`：证据、限制和覆盖账本说明。

### 验证证据
- 后端 `6491 collected / 6472 passed / 19 skipped / 0 未覆盖 / 0 残留失败`；前端 `130 files / 808 passed`；普通 Playwright `10 passed`。
- ESLint `0 errors / 147 warnings`，Vue/TypeScript 通过；Ruff check 与 `1398 files` format check 通过；提交 `5dc39e3` 已推送。

### 我必须理解的技术点
- hermetic 测试必须早于应用模块导入，fixture 阶段再改环境已经太晚。
- 收集成功、定向复验、逐用例合并覆盖和单次完整重跑是四种不同证据。
- 私人配置哈希未变只能证明未写入，还要用访问隔离测试证明未读取。

### 当前边界与风险
- 未运行远端 Actions；完整后端结果是基线分片加定向替换，不是修复后单次全量；真实模型、Oracle、业务文档和 P6 真实验收仍未覆盖。

### 60 秒面试表达
> 我把一个会读取开发者私人配置、受运行目录和 Node 版本影响的超大测试仓库收口成可复现 CI。pytest 在 collection 前切到合成 default-off/local-on 配置，干净源副本固定源码和工具版本；6,491 个后端节点用带来源的覆盖账本合并完整基线与修复复验，前端 808 项、Playwright、类型和 Ruff 同时通过。我明确没有把账本说成修复后单次全量，也没有把本地 Gate 冒充远端或真实业务验收。

## 2026-10-08｜统一 Skill 入口与 AIHOT 只读模拟验收

### 解决的问题
- 外部 Skill 不能因为存在 `SKILL.md` 就获得代码执行、网络、权限或事实交付能力；AIHOT 尚未部署时仍需先验证接口、供应链和五层治理边界。

### 做了什么
- 安全解析并封印标准 Skill 包的实际文件字节和摘要，禁止执行 scripts、安装依赖、自动扫描和路径/重解析点逃逸。
- 内置 V1 与审核 V2 共用 `SkillCatalogProvider` 协议；外部发布清单精确绑定 Manifest、review、adapter、schema、plan template、供应链回执和激活/撤销状态。
- AIHOT 只读工具复用原 Routing、PlanValidator、PlanExecutor 和受治理 HTTP；Evidence 在交付前重核当前状态，Analysis/Delivery 只投影已验证字段和原 Citation 身份。

### 为什么这样设计
- 包格式只描述能力，不能授予权限；审核、激活、运行授权、网络许可和 Evidence 当前准入必须保持独立且全部 fail closed。

### 核心链路 / 关键文件
- `docs/api/enterprise_skill_ingress_v1.md`：接口与安全合同。
- `docs/decisions/2026-10-08-unified-skill-ingress-and-aihot-v1.md`：架构取舍与回滚。
- `skill_package_inspection.py` / `published_skill_catalog_provider.py` / `reviewed_skill_plan_compiler.py`：包封印、发布目录和编译。
- `aihot_read_tool.py` / `external_news_evidence.py`：只读执行与 Evidence 再准入。

### 验证证据
- 主模拟批次 `248 passed, 1 skipped`；补充 Evidence 权威哈希后定向 `36 passed`；Ruff 与范围 diff 检查通过。
- `FF_V2_SKILL_PACKAGE_INGRESS_V1=false`、`FF_V2_AIHOT_READ_V1=false`；实际 CLI 返回 `SKILL_PACKAGE_INGRESS_DISABLED`。

### 我必须理解的技术点
- 包 hash、审核 artifact hash、调用时授权和结果时再准入共同决定事实是否可用。
- 新闻标题/摘要是提供方字段；发布时间未知时不能用发现时间补造，真实空响应不能伪装成空事实清单。
- 取消后的结果必须禁止准入，即使底层同步 HTTP 工作线程仍运行到传输期限。

### 当前边界与风险
- AIHOT 未部署，普通聊天未接线；无真实资讯、真实模型、真实凭据、全量项目回归或在线撤销验收。当前批次未提交。

### 60 秒面试表达
> 我没有把外部 Skill 当成可执行插件，而是先封印包字节和供应链回执，再让审核清单通过既有 Routing、Execution、Evidence、Analysis、Delivery 主链。AIHOT 只读模拟覆盖限流、超时、撤销、跨主体和来源版本拒绝，248 加 36 项通过；两个开关默认关闭，真实服务未部署、普通聊天未接线，所以只声明接口与模拟验收完成。

### 2026-09-29 补充｜版本化文档审核、逐目标交付与显式目录意图

- 文档事实的新鲜度不能从上传时间、文件名或 chunk 元数据推断。只有绑定当前 revision/content hash、候选 manifest 与活动 Release 的不可变审核记录，才能把业务生效日期带入 Evidence；缺日期继续安全拒绝事实交付。
- `release-document-review.v2` 在同一发布审核记录中增加逐文档主题标签，但普通主题来源只认活动 Release 的精确审核项。Evidence 准入前必须重读记录，不能用标题、片段词面或另一目标的证据补主题覆盖。
- P6b 的内部链保持 `Goal Evidence -> Analysis -> Delivery` 版本化边界；Analysis 只消费已准入 Evidence，Delivery 只投影既有 claim/evidence/citation 身份。当前只覆盖受限知识 Goal，真实资料时效未知时仍拒绝。
- “列出事实要点”和“列出资料文件”必须是不同输出意图。`document_catalog` 选择独立 `knowledge_catalog` 能力，读取当前授权活动 Release 的完整目录；普通 `list` 仍走知识事实路径，Top-K 片段不能冒充完整清单。
- 目录载荷目前只到 Execution，尚无 Evidence/Analysis/Delivery 消费，因此聊天不能交付目录；全文摘要、版本比较、产品、订单、导出和报告也不能由名称相近的工具代替。
- `FF_V2_KB_BUSINESS_DATE_REVIEW_V1`、`FF_V2_KB_DOCUMENT_TOPICS_V1`、`FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1` 及两个多目标开关均保持 `false`。迁移 `20260929_0053`、真实发布/检索、完整 Gate、重启和流量审批均未完成。
- 定向记录包括业务日期存储/配置 2 项、发布 12 项、Goal Evidence/chat 相邻 43 项、迁移 9 项、前端 39 项，以及后续主题/目录批次 15、24、42 项；集合重叠，不累计为总数，也不替代真实数据与在线验收。

## 2026-10-09｜真实入口可用性分层审计与控制面拒绝保真

### 解决的问题
- 上传、知识问答和数据库查询同时表现为“助手失败”，但共同网络阻塞、来源用途、查询注册和证据日期准备是不同阶段；逐点修一个错误会让下一处阻塞继续显示为同一表象。

### 做了什么
- 使用当前登录桌面、真实 API、当前发布模型和只读运行数据，分别验证全新知识会话、订单查询、本地文本上传和历史有来源会话的实际终止阶段。
- 将 `DestinationDenied` 纳入原 `EgressPolicyDenied` 控制流，同时保留配置校验所需的 `ValueError` 兼容；理解、RoutePlan 和聊天出口优先传递原原因码。
- 统一安全拒绝说明和实际耗时，QueryLog 将连接前拒绝记为 authorization/未执行/未检索；普通模型异常只记录类型、受限原因码和 HTTP 状态。
- 把剩余门槛拆为精确来源用途审核、生产查询注册/字段绑定、Release 业务日期审核与逐场景真实交付验证。

### 为什么这样设计
- 可用性是分层合同，不是一个布尔值。修复诊断只应恢复真实原因和阶段，不应改变 DNS/IP、授权、只读 SQL、Evidence 或引用决定。

### 核心链路 / 关键文件
- `apps/api/app/domain/network_policy/targets.py`：目的地拒绝的控制面类型与校验兼容。
- `apps/api/app/domain/agent_run/understanding.py`、`apps/api/app/application/chat_service.py`：模型 fallback 前的拒绝保真。
- `apps/api/app/application/model_runtime_stream.py`、`query_log_stream.py`：SSE 安全说明、真实耗时与终止阶段。
- `docs/reports/2026-10-09-assistant-availability-audit.md`：真实请求、独立缺口和推进顺序。

### 验证证据
- 全新知识/订单请求分别 313/311 ms，均在模型理解前目的地拒绝；本地文本上传解析 ready；历史会话来源用途拒绝。
- 修复后无业务探针返回 `egress_destination_denied`，QueryLog 为 authorization、985 ms、未执行/未检索。
- 15 组相关后端测试覆盖 296 个不同用例并通过；Ruff 与 diff 检查通过。

### 我必须理解的技术点
- 健康页、能力目录、连接配置、上传解析和最终事实交付属于不同证据等级。
- 控制面异常若落入普通模型失败降级，原因、阶段、重试语义和用户提示会同时失真。
- 来源许可按精确版本、接收方和用途核验；分析许可不能自动覆盖问题改写/理解。

### 当前边界与风险
- GLM 域名仍解析到代理 Fake-IP；14 份来源用途清单待 Owner 审批；生产 `QueryCatalog` 和业务日期审核记录为空。未验证云端成功回答、真实 SQL、图片 OCR 或完整 Gate；当前改动未提交。

### 60 秒面试表达
> 我把三个都显示“助手失败”的入口还原成一条分层证据链：真实请求表明知识和订单在模型理解前被代理 Fake-IP 触发的目的地检查拒绝，历史会话另被来源用途拒绝，本地上传则只完成解析。我没有放宽安全门禁，而是让目的地拒绝沿既有控制面穿过模型降级，恢复真实原因、阶段和耗时；296 个不同后端用例通过。同时把查询目录和业务日期为空列为独立缺口，没有把诊断修复冒充业务恢复。

<a id="history-input-history"></a>
## 2026-10-12｜历史正文与来源必须同步选择

> 适用性（2026-10-27 整理）：正文与来源同步选择、单次可信历史读取的边界保留；下述四字段完整RoutePlan式预判是10月12日方案，已由次日[最小预判经验](#history-preflight-history)替代，不应重新实现两套预判。后续[语义上下文](../reports/2026-10-15-semantic-task-context-integration.md)和[路由专项](../../logs/routing-intent-fix-20261024-01/REPORT.md)分别提供相关范围证据，不证明所有历史输入都已验收。

### 解决的问题

- 独立新问题可能在正式路由前被旧会话资料的过期用途许可拒绝；只删除历史文本或只删除来源都会让模型输入与治理闭包失配。

### 核心方法

- 10月12日历史方案（预判形状已被次日最小决定替代）：服务器历史仍只读一次；在受治理 `query_rewrite` 模型范围内，只用当前用户输入做一次有界判定。只有 `standalone + pass_through + new_question + history_scope=none`、原句不变且高置信时，才同时排除旧正文和旧来源。
- 追问、代词、省略主体、低置信、格式失败或模型改写原句时保留原历史和来源，并按当前许可重新核验；`EgressPolicyDenied` 直接终止，不通过删历史重试。
- 非流式收集器消费 `Done` 完成记忆/日志收尾后再投影原 `Error`，失败不能变成 HTTP 200 空答案或部分成功。

### 验证与边界

- 合成回归覆盖独立问候/知识/复合问题、真正追问、低置信、无效 JSON、撤权及流式/非流式错误；收尾最终 3 文件 87 passed，10 文件 Ruff 检查与格式检查通过。
- 真实旧附件许可确已过期，但浏览器登录会话的全新自然语言复测和新增一次 `query_rewrite` 的延迟分布仍待验证；不得把合成分类准确率写成真实模型准确率。

### 可复用结论

- **上下文裁剪的安全单位是“正文 + provenance/许可来源”的闭包。** 先在真实模型权限范围内确定是否需要历史，再同步裁剪；不能用前端新会话感知、字符串启发式或删除来源绕过授权。

## 2026-10-12｜已核验正文的流式正确性分为事件、传输与绘制

### 解决的问题

- 服务端已经发出多个 `answer_delta`，网络仍可能把正文和 `done` 合在一次读取中；前端同步消费后，用户只看到完整答案一次出现。

### 核心方法

- Delivery 先完成 Evidence/Claim 核验，再在唯一 SSE 出口把正式正文按段落和长度可逆分帧；取消/断开时关闭上游，Citation 和终态顺序不变。
- 前端跨 `reader.read()` 累计真实正文字符，在消费下一批正文或正式终态前让出真实浏览器绘制帧；隐藏页面和 Abort 不等待绘制，不增加 typing timer 或伪 token。

### 验证与边界

- 普通聊天真实收到 10 个正文增量和 9 次 streaming 中间绘制；附件复用结果在同一 read 内形成 67→141→177 字符中间绘制。收尾重跑 `chat.test.ts` 9 passed。
- 知识与附件仍要先完成核验，因此首正文前可能有几十秒等待；分帧不等于模型 token 实时性，也不证明延迟达标。

### 可复用结论

- **流式交付必须分别证明事件序列、网络到达和浏览器绘制。** 后端帧数不能替代真实页面观测；改善呈现不能越过 Evidence/Analysis 提前发送草稿。

## 2026-10-12｜本地 MCP 管理适配器复用服务端权限与幂等事实

### 核心边界

- 本地 STDIO MCP 位于五层运行主链之外，只调用固定 loopback 管理 API；读取知识库/文档/任务，Owner 批准的写工具仅上传、重命名、启停和重新处理。
- API 继续拥有身份、Capability、KB 作用域、ChangeJob、发布状态和 Idempotency-Key；适配器不直连数据库/索引，不提供删除、发布、任意 URL/SQL 或上传根目录外文件。
- 写请求提交后发生超时、断连或响应校验失败时返回 `MCP_OPERATION_UNCONFIRMED` 和原 operation_id；禁止自动重试、换编号重交或声称回滚。

### 验证与边界

- 真实 STDIO 发现八个工具并读取 7 个知识库；真实客户文档未执行写入。专项及受影响回归 234 passed、1 skipped，相关评估 10 passed；不能据此宣称多人/远程服务身份或生产写入已验收。

### 可复用结论

- **自动化接入层应复用服务端的授权、版本和幂等真值，只做有界协议适配。** 客户端的“调用成功”不等于任务成功，任务成功也不等于候选版本已发布。

## 2026-10-12｜跨库公平首轮后只从原授权候选回填空闲预算

- 均分配额会让空库占走名额：同一有候选库的 20 条结果在增加 0/1/2 个空库时会从 20 降到 15/10。
- 修复保留每库公平首轮、protected 原子和原 RRF/tie-break；全局预算未满时，只从同一次已授权候选池的溢出项稳定补齐。空库仍保留 selected/attempted/Release trace，任一选中库运行失败仍整体拒绝。
- 合成复现恢复为 20/20/20，整合回归确认 20 条进入一次全局重排；这不新增全文稀疏召回、不扩大 scope，也不证明跨库 Recall、nDCG 或 P95 达标。

<a id="history-preflight-history"></a>
## 2026-10-13｜历史依赖预判只输出最小决定，不复刻完整 RoutePlan

### 解决的问题

- 为判断当前输入是否需要历史，旧预判提示要求模型生成完整路由对象；真实模型即使表达了正确判断，也可能因正式 RoutePlan 的额外字段或形状不合法而失败，随后回退携带旧资料的改写并触发来源用途拒绝。

### 核心方法

- 预判合同只保留 `needs_history` 与数值 `confidence`，限制输出预算并完整校验类型、置信度、截断和单一 JSON 形状。
- 只有高置信独立输入才同步排除历史正文及其来源；格式无效或低置信返回明确 routing 失败，不恢复旧资料再试一次。
- 正式 QueryPlan 仍由原 V2 理解链生成；预判不产生 Goal、工具、权限或数据范围。

### 验证与边界

- 原账号问候和公开常识成功，来源只含当前 turn；依赖旧图片的问题继续保留父来源并按用途失败关闭。多批分类、网络、冻结评估和前端检查通过，但没有测量分类准确率或新增调用的延迟分位数。

### 可复用结论

- **前置模型判断的输出合同应只承载该判断。** 要求它顺便生成下游完整对象会增加无关失败面；失败时也不能通过重新夹带敏感上下文来“提高可用性”。

## 2026-10-13｜多会话前端必须按会话持有运行记录，草稿编辑与发送互斥分离

### 解决的问题

- 全局 `submissionPreparing/isStreaming/abortController` 会让 A 会话运行时锁住 B，会话切换后晚到回调还可能写入当前会话；单一草稿 ref 也会在切换时丢失内容。

### 核心方法

- 每个会话持有独立运行记录，回调捕获该记录；只有记录仍为当前请求时才允许写入或收尾。
- 输入可编辑与发送互斥分开：同会话仍单写，运行中可编辑/排队纯文本；每条真正发送前重新读取记忆版本、网络可用性和绑定 revision。
- 失败、取消、绑定变化保留未发送内容；身份变化取消该身份全部运行，刷新不承诺恢复内存队列。

### 验证与边界

- 原账号 A/B 两会话交错请求均完成并归属正确；受控回归覆盖队列编辑/删除、顺序派发、后台运行、草稿恢复和窄屏布局。真实服务端尚未逐项验证自动派发失败与取消后的晚到事件。

### 可复用结论

- **异步 UI 的归属单位是不可变运行记录，不是当前选中页面。** 可编辑性、可发送性和后台运行提示是三个状态，不能由一个全局 busy 布尔值代替。

## 2026-10-13｜主体选择确认指称意图，不能替代事实证据

- 真实法人查询已到达 Evidence，但主体覆盖为 missing；细分为 `GOAL_EVIDENCE_SUBJECT_UNVERIFIED` 只改善真实原因和下一步，不证明库中没有答案，也不证明任何候选公司或法人姓名。
- 有依据的主体候选只能来自当前授权、发布版本和原文跨度可复核的身份；选中候选或“都看一下”只更新用户想查谁，后续事实仍需按主体分别执行、准入、核验和引用。
- 跨 Evidence、Query Routing、Delivery 的主体续接方案已形成待 review ADR；当前工作树出现实现接线，但仍有未消除的 pytest `lastfailed` 记录，未完成完整 Gate、真实“选择→继续”或“分别回答”验收，因此不能写成已启用能力。

### 2026-10-14 实测闭环补充

- V6 复用原加密 pending、CAS、授权上界和 Goal/Requirement；经过验证的主体回复先于普通历史预判处理，路由前失败不消费凭据。真实“补全公司全称”恢复同一 Goal，而不是生成公司介绍。
- 单/多主体统一传递完整名称、subject ID 和 Evidence refs；V3 Analysis/Delivery 只对通过独立核验的主体交付 Claim/Citation，缺事实主体单独说明，真正拒权、错主体、冲突、时效不符和模型异常仍整体失败关闭。
- 真实多主体请求形成一项 `insufficient` 与一项 `verified`，唯一引用只服务被证明的子公司事实；真实手动补全链恢复原法人问题并完成交付。实际资料没有可靠候选，因此按钮点击/都看一下仍是夹具证据，不冒充生产页面验收。
- **可复用结论：主体恢复、事实准入和部分交付是三道不同门。** 用户确认“查谁”只能恢复 Query/Goal，不能替代 Evidence 证明“事实属于谁”。

## 2026-10-14｜简单事实预算要统一计算、记录实际消耗并保留范围停止条件

### 解决的问题

- 最终上下文或引用只有少量块时，旧日志不足以说明每库召回、全局重排、模型阅读和最终交付分别消耗多少，容易把“4 个上下文块”误写成“只重排 4 块”。

### 做了什么

- `RetrievalProfile.effective_limits` 统一 Profile 与 Query budget；raw recall 和全局 finalize 复用同一结果，保留显式 `top_k`、旧单库合同、protected 原子和空库 trace。
- QueryLog 在原请求作用域汇总 `retrieval.result`，阶段 span 覆盖路由、Evidence、Analysis、Delivery 和模型调用尝试；不记录 prompt、响应或主体原文。
- 只读审计 active Release、原 DOCX、manifest、块 hash 和文本跨度；相关句窗口仅为离线候选，不生成新 Evidence/引用或激活索引。
- 验收现有范围传递与一次 delta 停止条件；同一事实换 call ID 仍去重且无增量，Judge 异常保持系统失败。

### 为什么这样设计

- 预算是 Execution 的共享约束，统计是 Observability，事实充分性属于 Evidence/Analysis；把三者混在“最终 top-k”里会同时丢失性能解释和安全边界。
- 不为一次优化新建调度器、记忆、规则引擎或在线摘录能力；是否改分块或接相关句阅读视图必须由同条件质量评测决定。

### 核心链路 / 关键文件

- `apps/api/app/domain/retrieval/policy.py`：Profile 与 Query budget 求交集。
- `apps/api/app/application/retrieval_service.py`：逐库召回和全局重排共享预算。
- `apps/api/app/application/query_log_stream.py`：请求级实际用量与阶段 span。
- `scripts/evaluation/audit_chunk_reading.py`：只读块长与文本跨度实验。

### 验证证据

- 真实请求记录 60/8/4、120/16/8；不同请求没有拼成 A/B。
- 完整后端/evaluation 初跑 6982 项为 6940 passed、1 failed、41 skipped；旧 P7 断言修正后单项通过，但未重跑全部集合。
- 第 3–5 步 136 项、停止条件 14 项通过；离线块长和父块切片 hash 回读一致。

### 当前边界与风险

- 没有跨 Goal 共享硬候选预算；同库多文档 binding 仍明确拒绝；相关句窗口不是在线 Evidence；真实质量/延迟矩阵仍待同条件验证。

### 60 秒面试表达

> 我没有把“最终 4 块”当成检索成本，而是把 Query budget 与部署 Profile 在一个函数求交集，并让 raw recall、global rerank 和 QueryLog 消费同一结果。真实请求能区分 60 个召回、8 个重排、4 个模型上下文与最终引用；范围过滤在召回前完成，Evidence 和引用身份不变。对于更小分块和相关句摘录，我只做只读、可复现实验，没有在缺少质量 A/B 时接进在线链路。

## 2026-10-14｜Query Routing 保真要在共享槽位与模型候选回读处建立闸门

### 解决的问题

- 年份可能被牌号正则吸收，显式公司/年份更正可能被旧历史覆盖，模型 pass-through 可能改变问题目的，长用户条件尾部可能因单轮裁切丢失。

### 做了什么

- 共享牌号终止边界排除年/月/日，保留订单号和显式牌号优先；显式单主体/年份按原文字面替换旧槽位，答案反馈不冒充新主体。
- 模型结果 canonical raw 后再次进入同一 typed 校验；pass-through 只允许首尾空白，原意、跨度或覆盖不符即拒绝。
- 用户轮次保留完整条件，助手历史仍压缩，总历史 2000 上限不变；超限不调用模型。

### 为什么这样设计

- 在 `extract_slots`、Context Resolver 和 QueryPlan 校验等共享边界修复，一次覆盖聊天、GoalRouting、数据库访问和报告入口；给单个问法加例外会让兄弟调用方继续失真。

### 核心链路 / 关键文件

- `apps/api/app/domain/db/slots.py`：共享确定性槽位。
- `apps/api/app/domain/context/resolver.py`：替换、继承与答案反馈。
- `apps/api/app/domain/context/rewriter.py`、`query_plan.py`：模型候选保真与历史预算。

### 验证证据

- 年份变体、订单/中文牌号、连续主体切换、答案反馈、相对主体、invalid typed/JSON/legacy、出网拒绝和超限无调用共 109 项定向通过；前端 863 项通过。
- 完整后端/evaluation 在收尾事实截止时仍运行，真实长会话和性能 A/B 尚未完成。

### 当前边界与风险

- 文本保真不证明模型新增语义正确，也不替代权限、主体 Evidence 和 Owner 业务审核；完整用户条件超总预算时会更保守地停止/澄清。

### 60 秒面试表达

> 我把 Query Routing 的四类失真统一修在共享边界：确定性槽位先区分年份、订单和牌号，显式主体/年份替换旧值；模型候选再回读 canonical 原文，pass-through 只允许空白差异；用户限制保留完整，超总预算则停止而不是静默裁切。这样所有聊天、Goal 和数据库调用方复用同一规则，但权限和事实证明仍留给后续控制面。

## 2026-10-14｜Delivery 组织已核验事实，前端只负责阅读结构与可访问交互

- V3 Delivery 按原 Goal 保留查询上下文，把主体、完整核验答案、资料缺口和限制组成对照结构；Citation 仍来自唯一 catalog，前端不从自由文本推断主体或表格事实。
- 对话目录从重叠刻度改成自然流文字按钮；点击定位立即停止自动跟随，44px 点击区和键盘/Escape/reduced-motion 行为由真实组件验证。
- 结构化规则直接显示 typed 表格；未结构化正文保持原文，限制与拒绝不折叠隐藏。样式只在 dialogue/admin 路由启用，Home/Knowledge 与全局 token 保持任务基线。
- 前端 863 项与生产构建、相关后端 53+22 项和评估 16 项通过；浏览器为合成 DTO/隔离 API，仍需真实账号和长附件验收。
- **可复用结论：呈现层可以重排阅读顺序，但不能重建事实结构。** 业务对照、缺口与引用身份先由 Delivery 冻结，Frontend 只做可访问展示。
### 2026-12-21 补充：所选事实、可见内容与复制导出同源

- 摘要展示上限必须同时约束Claim与其Evidence；旧计划只读投影选中来源，不改签名计划/完整catalog。绑定以外的Evidence停止投影，不补造依据。
- 复制以已交付块/可见单元格引用和原catalog序号为准；不强展明细、不带未收到内容的来源，保留限制/文件失败/截止时间，只改DOM副本。旧数值与独立单位在渲染入口去重，不改原值或封存快照。
- 输入是Analysis核验结果，输出是Delivery阅读/复制/多格式，不重复Supervisor语义规则，也不增加事实或第二引用目录。
- delivery-consistency/20261221-a原始回执：后端501、前端367、模拟E2E3、实际合成导出2各自通过；批次不累加。报告记录两份合成快照四格式/12行一致且原快照hash不变。未验真实撤权、业务数据和下载，不据此宣布线上收益。
- 复用：docs/reports/supervisor-baseline/2026-12-21-delivery-consistency.md；planner/projector、copyPlainText、report_render_model_builder。60秒表达：呈现可以筛选和重排，但正文与来源必须沿同一核验事实子集流动。

## 2026-10-15｜记录区间查询要分离条件澄清、来源能力和行级证据

### 解决的问题
- 按牌号查询一批订单/销售记录时，旧 V2 路由只接受完整 RD，文件来源又在计划阶段失败；HTTP 200 和 retrieval 事件容易被误读为已经检索。

### 做了什么
- 保留 `business.order.lookup`，用 `FF_V2_RECORD_RANGE_LOOKUP_V1` 隔离范围扩展；完整 RD 继续走旧合同。
- 缺时间复用 actor/session/version 绑定的 pending，只把可靠解析的范围补回原 Goal，牌号和字段要求不重解释。
- 在授权文件 Evidence 行上同时应用精确牌号和订单/销售日期谓词；缺列、歧义、非法日期、请求字段缺失和多表歧义均失败关闭。
- 原行、Evidence ID、Release/Revision 和 Citation 身份沿 Execution → Evidence → Analysis → Delivery 保留。

### 为什么这样设计
- “用户条件齐不齐”“来源能力是否就绪”“执行是否实际发生”是三类不同事实，必须分别证明。
- 文件上传日期、文件名、交期和装船日期不能替代业务记录日期；文件记录也不能伪装成数据库行。

### 核心链路 / 关键文件
- `apps/api/app/domain/agent_run/resolver.py`：识别牌号范围并生成 time missing slot。
- `apps/api/app/application/route_clarification_service.py`：恢复同一 Goal 的时间补充。
- `apps/api/app/domain/retrieval/record_query.py`：行级牌号、订单/销售日期和字段完整性谓词。
- `apps/api/app/application/goal_knowledge_search_tool.py`：只在授权快照与 ScopeGrant 内执行文件记录查询。
- `apps/api/app/application/goal_document_analysis.py`：从已准入行生成精确声明，不调用叙事模型补事实。

### 验证证据
- 自动化：受影响 JUnit 347 passed、0 failed/errors/skipped。
- 真实基线：修复前请求 `ea5e21bf…` 明确停在 Routing，0 Execution、0 Retrieval，原因码为 `STRUCTURED_FILE_BINDING_UNAVAILABLE`。
- Gate：当前实现后的真实账号和完整 backend/evaluation 尚未执行，不能宣布可切流。

### 我必须理解的技术点
- time guard 只返回缺项，不替换路由或扩大来源。
- 首次授权来源决定文件/数据库能力，失败后不能静默换源。
- 最终表格每个值和引用必须回到同一原始行与版本。

### 当前边界与风险
- 本地开关为 true，默认/示例为 false；重启 API 后生效，关闭并重启恢复完整 RD 合同。
- 真实文件的订单/销售日期列和敏感字段权限仍待账号验收。

### 60 秒面试表达
> 我把牌号范围查询拆成条件、能力和证据三道门：Routing 只补时间并保留原 Goal，Execution 只消费首次授权的文件快照，Evidence/Analysis 只接受业务日期列上精确匹配的原始行。任何缺列、歧义、权限或字段不完整都失败关闭，Citation 身份不重建；自动化 347 项通过，但真实账号和全量 Gate 仍明确待验收。

## 2026-10-15｜聊天展示只消费当前请求状态与既有 Citation

### 解决的问题
- 历史 pending 消息可能误启动“正在思考”动画；来源、概念和操作又曾形成重复或多行区域，窄屏影响阅读。

### 做了什么
- DHE 助手头像只由当前活动请求驱动 thinking/retrieving/done；用户头像只读取既有身份显示名，不新增照片或认证状态。
- 恢复既有 `ThinkingOrb` 和处理秒数，历史无 Trace 的消息不按创建时间猜耗时。
- 用一个 `AnswerFooter` 统一 Citation/概念和复制、可撤销本页反馈、更多菜单；删除旧助手操作 DOM。
- AnswerView 仍按后端 `citation_ids` 筛选并传递原 Citation 对象，前端不从正文生成来源。

### 为什么这样设计
- “消息历史状态”和“当前网络请求状态”生命周期不同；混用会产生假动画、计时泄漏和刷新漂移。
- Delivery/Evidence 已拥有引用身份，前端再次映射会破坏单一事实源。

### 核心链路 / 关键文件
- `apps/web/src/components/MessageBubble.vue`：消息排列、当前活动状态和处理时长。
- `apps/web/src/components/AnswerFooter.vue`：唯一助手 Footer。
- `apps/web/src/components/delivery/citationPresentation.ts`：只筛选和展示既有 Citation。
- `apps/web/src/components/AssistantAvatar.vue` / `UserAvatar.vue`：展示状态，不拥有认证或请求事实。

### 验证证据
- 前端最终 133 files / 887 tests，类型检查与生产构建通过；lint 0 errors。
- 1440/390/320 px、键盘、Tooltip、减少动效和深浅容器通过；使用合成消息，未做真实账号业务验收。

### 我必须理解的技术点
- pending 表示可续接状态，不表示当前请求仍在运行。
- 本页赞同状态不是后台反馈记录。
- Citation 展示可以折叠，但身份、编号和来源对象不能重建。

### 当前边界与风险
- 没有真实用户照片字段、后台反馈接口或结构化概念输出；本轮不为这些未来需求扩建合同。

### 60 秒面试表达
> 我把聊天展示的两类事实分开：当前请求状态只驱动头像、思考动画和计时，历史消息只渲染已经保存的结果；来源和操作则收口到唯一 Footer，始终消费后端已有 Citation ID 和原对象。这样刷新不会让历史消息重新“思考”，窄屏不会出现第二行操作栏，前端也不会形成第二套引用真相。

## 2026-10-16｜语义任务上下文把候选、状态与授权上界分开

- 模型只提出任务候选和 supplement/correct/new_question/cancel/uncertain 动作；服务器派生 ID、校验 span，并用 actor/session/version/token/CAS/TTL 恢复原 pending。
- 确定性槽位、来源可用性、ScopeGrant 和授权上界仍由原规则决定；自动来源只能在原授权集合内过滤不可用项，显式来源不能被替换。
- 验证覆盖省略、纠正、切题、取消和歧义回复；真实完整条件请求进入 Execution 后仍因知识库快照不可用失败，因此不能宣称端到端业务成功。
- **可复用结论：模型可以帮助理解状态变化，但不能拥有状态、身份、权限或物理来源选择。**

### 2026-12-17 补充：模型选择操作数，程序核对方向与未处理条件

- 已有核算能力复用两套提示的 `ORDER_INTENT_GUIDANCE`；本期、基期和指标引文须在原问唯一且不交叠，程序独立校验日历距离、方向、范围与单位。已确定槽位优先，换版复用原P6边界，不允许模型“all/客套话”删除未知筛选。
- 正确模型候选由替身给定的组合实验216/216，不是外部模型提取准确率；无候选固定迁移题仍3/16，专项退出也不等于普通回答错误。只修语序和期间角色不得扩大业务公式、数据范围或调用预算。初次399项12失败、后续1002通过均保留，当前部分文件哈希已不同，不继承为当前全树Gate。
- 复用：`docs/reports/supervisor-baseline/2026-12-17-semantic-operand-binding.md`、`2026-12-17-routing-rule-audit.md`及RoutePlan核算条件；未追加真实模型或稳定性验收。

### 2026-12-21 补充：已展示选择与程序条件绑定

- 语义候选经程序绑定指标、日历与条件后进入原五层链；恢复需同pending/版本/授权/有效期/选项hash和实际展示回执。助手历史正文不是可信选择授权，泛同意不代选。
- 首跑冻结、后续确认分开：原12组10/12低于11/12；旧B36仍0/2。新指标选择9/10为预置合成对照，真实deepseek-flash语义+合成授权/业务，6次合成查询正确，17执行字段等价不等于同布局或真实业务正确。
- CM06被模型错判取消，未重试且频率未知。独立P5仍pending；原60开发题25/60不能由后续专项重计。报告53/60请求含协议纠正，不是本次收尾调用，也不继承其预算。
- choice-live原始JUnit：813通过；隔离775通过/1私有材料跳过；另298通过，批次重叠不累加。仅本地bcb33a5b提交，脏树、远端CI、真实业务账号与盲测另验。
- 复用：docs/reports/supervisor-baseline/2026-12-21-supervisor-metric-choice-acceptance.md及monthly-condition-recheck.md。60秒表达：把理解、执行参数、用户所见分别签收，修复确认不能覆盖首次成绩。

## 2026-10-16｜Goal 执行恢复必须保持同一计划、范围和证据链

- 依赖 Goal 只允许工具以 `supports_goal_dependencies is True` 显式声明支持；当前生产工具保持 false，避免形状兼容被误当能力。
- 仅对确认的 `knowledge_search` 瞬态失败重试一次；节点、参数、工具、Grant、来源、版本和时间边界不变，调用方预留额外预算并重新校验授权。
- 空结果、未知读取错误、业务缺项、权限、版本或 Evidence 失败均不重试；PlanExecutor 仍是唯一调度器。
- **可复用结论：恢复能力的定义是“同一执行信封内再尝试一次”，不是改计划、换来源或扩大范围。**

## 2026-10-16｜结构化模型输入要隔离请求身份噪声

- 相同业务问题的 Prompt 若混入每次变化的 request/evidence/subject/claim ID，会把请求身份误当语义变量；仅设 `temperature=0` 仍不足以保证重复性。
- 结构化调用可先映射为局部稳定别名，解析后回映到本次真实 ID 并再次执行 schema 与 Evidence 归属校验；自由文本和真实引用身份不改。
- 可复现性还要同时固定发布快照、来源集合、模型版本与参数；真实三次重复提问仍需在相同账号和 source set 下验证。
- **可复用结论：先消除非语义输入漂移，再讨论模型随机性；ID 归一化不能削弱回映后的证据校验。**
- 2026-10-26 补证：附件重传仍会改变 canonical ID；若先按其 hash 分配 E/G 别名再排序，Prompt 依旧漂移。先按可信内容/阅读顺序排序再分配私有别名，表格说明去掉随机附件引用；最终仍映回本请求真实 ID，不更改来源范围、证据颗粒度或已支持前提。稳定 verifier 联合 184、proposer 最终 170 项通过；真实最新 XLSX 仍 partial，不能把输入稳定性当作所有语义错误的根因或修复证明。依据：docs/reports/attachment-preauth-20261025/REPORT.md。

<a id="delivery-evidence-history"></a>
## 2026-10-19｜能力交付必须区分六级证据

> 适用性：证据层级用于限制结论，不要求每个文案或文档任务跑满六级；日常验证按[手册第5节](troubleshooting-playbook.md#5-验收必须覆盖用户结果及内容正确性)的影响范围执行。

- 企业 Agent 的能力盘点不能只数代码、路由或 UI；同一项能力至少要分别记录：实现、接线、实际启用、技术验证、业务验证和发布门禁。
- “已实现但 flag 关闭”“健康检查正常但真实来源未就绪”“模拟浏览器通过但未真实登录”“共用实现但未做独立同值对账”属于不同状态，不能相互替代。
- 测试证据也要绑定快照与身份：完整分组后的修复复验只证明原失败身份已消失，不能与原完整总数相加，也不能冒充一次冻结工作树上的全绿 Gate。
- **可复用结论：能力状态要由最弱的未完成证据级别决定；任何跨级推断都必须明确标为待验收。**

### 2026-12-16 补充：重复性按原题、进程与失败分别计账

- PP X01–X04 指定库复测请求含 scoped/PP，不能冒充自动选库；后续自动选库计划40次，原始JSONL为39个需复核且有回答、1个运行异常，59条非空历史引用；补测另列。原件核验通过不取消业务日期未审核限制，不自行填写人工验收。
- 两段运行PID7676/26164的构建标识不同，858模块中10个变动；已保存答案结构一致不证明单一构建40连胜，也不与旧指定库批次计算性能收益。Provider拒绝根因与224.45秒长尾等待源仍未知。
- JUnit按类名/用例名回读：根因批836、原题批803、稳定性含初次成功用例及复验494项；组间重叠不合计。稳定性首次308项中1失败保留；这是一份跨批次覆盖账，不是修复后单次全量Gate。复用：`2026-12-16-knowledge-stability.md`及同日原题报告。

### 2026-12-17 补充：计时改善、调用成本与阶段门槛独立签收

- PP两批各39/40完成形成38对，中位22.520→19.695秒，但任务回执调用61→70；历史跨进程，不能把12.54%全归因于调度，更不证明首答/费用收益或长尾消失。后续业务30次核心25（83.3%）仍低于27次要求；20对均核心符合的中位耗时反而上升39.1%。第二阶段未达标，后续隔离修复不回填原分数。
- 云端业务复测、隔离候选作用实验、固定无候选题集和跨批JUnit各有分母与版本；1002隔离通过不能覆盖3/16迁移题或未用的40次稳定性额度。`7398df0b`说明提及main，但本地仅daily分支包含，按引用与祖先关系判定，不按提交文案推断。
- 当前源码与专项报告列出的四个哈希只匹配time_model；解析器、测试与合同已变。记录“报告批次通过、当前树未验”，不因健康或旧Build ID跳过加载/组合验证。入口：同日stage-two-defect-retest、stage-two-acceptance和semantic-operand-binding报告。

### 2026-11-13 补充：可比运行身份与分环境签收
- 同一 HEAD 不能替代实际加载证明：目标 A 按进程/监听、目标库及迁移、源码与加载函数哈希、启动配置、同请求 Build ID 留证；空库与已迁移库初始化分支曾产生不同函数哈希，应使用可比基准，不能挑相同值掩盖差异。
- A 已加载构建的 G0 通过不覆盖后续 G2 候选；隔离合成账号、固定模型/向量、临时 TLS 的成功，不自动等于目标 Electron、多用户 Web 或真实业务签收。
- 撤权后历史接口必须重查当前可读范围；旧正文、引用与结构化结果同步遮蔽，保留会话/消息身份。历史曾交付不等于现在仍有权读取。
- 实际 outbox 在 JSONL fsync 后、SQLite delivered_at 前崩溃，恢复产生 8 个唯一事件/9 行：这是至少一次投递的证据，不是 exactly-once；导出消费者的重复处理和 trace_export 接线仍待确定。
- 依据：`docs/reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md`、`docs/migration/2026-11-13-system-repair-handoff.md`。收尾回读身份35项、来源取址58项全通过及权限组合234项中1跳过，其余通过；不重新运行、不合计重叠批次。
- 附件真实三例交付通过与公司介绍仍拒绝分开记录；第二轮逐 claim 核验原始回执未保存，不能由聚合拒绝码推定误判或资料无事实。见 `docs/reports/2026-11-12-live-answer-delivery-diagnosis.md`。

### 2026-11-17补充：Supervisor试点的阶段失败与收益分开
- 回读11月16日最终试点报告及p6-measurements-final.json：27个任务、79次模型用量回执；9个销售物流内容正确，其中C一次退出完整性异常；18个知识/混合任务均路由停止、实际检索0，切换未通过。
- GC-02具体谱系抛错分支未定位；GC-03修订仍需求跨度重叠。受控缺页2/4→4/4不证明真实复杂RAG收益，完整执行任务也不等于业务通过。
- 成功回执落盘后与查询完成但回执前退出分别记录；后者只读重查并有未知结果诊断，不应宣称exactly-once。全局授权代变化后的部分交付仍待合同及验证。
- 复用方法：冻结对照条件→按首个失败阶段分类→分别看内容/完整性/收益→保留既有入口直至切换门禁通过。本轮仅证据复盘，未复跑模型或部署候选。
- 证据入口：`.tmp/verification/supervisor-golden-cases/2026-11-16-supervisor-pilot-validation.md`及同目录progress.md；较早abc-review-in-progress.md只作历史快照。
- 11月17日下午增量：追加A′/B′/C′共18任务、52次聊天、SSE/日志18通过但业务0通过；GC-02九次已实际召回后停于主题证明，GC-03八次跨度失败、一次无进展，均无SQL。早晨“检索0”仅指原27槽，不能延伸到追加批次。
- 隔离对照确认授权书名正字变体与Evidence原文件名哈希判定不一致；真实完整候选标签未保存，不能据此判定每槽同根因，修复建议也不能当作已验证修复。日期审核和上下文预算变化后，两批证据分开保留。
- 同授权代单文档下架的部分交付报告已补齐，不等于跨全局授权代重绑；G3/G4/G8未过，正式入口不切换。复用原则：阶段推进、协议完成、业务成功、可比收益分别签收。证据：同目录`2026-11-17-p6-rerun/2026-11-17-supervisor-pilot-cutover-review.md`、`final-grading.log`及`gc02-document-subject-proof.log`。

## 2026-10-19｜受控数据服务不是第六层

### 解决的问题
- Agent 自然语言查询和 BI 期间筛选都要访问结构化业务数据；若各自持有 SQL、物理字段、权限或指标定义，会产生两套口径和绕过五层主链的第二编排链。

### 核心设计与数据流
- 数据服务是同后端独立模块，但仍附着于现有主链：Agent 走 Query Routing，BI 走无会话的 typed ingress；二者随后共用 AuthorizedScope、Execution、Evidence、Analysis 和 Delivery。
- 请求只接受已发布 `rule_id/version/definition_hash`、期间和粒度；拒绝 SQL、表、来源、角色、grant 与任意筛选。规则权限与来源权限取交集，管理规则不自动获得读取数据的权力。
- BI 只消费已核验 view model，不直接连接数据库、不解释物理字段、不重算金额或创建第二套引用；撤权、停用、身份或定义变化时取消在途请求并清空旧结果。

### 为什么这样设计
- 五层架构描述运行责任，而“数据服务”描述一种受控执行能力；把它升为第六层会复制路由、证据和交付职责。
- definition hash 同时绑定执行 template 与 database slot，能阻止仍开着的旧页面在规则变更后无感查询新定义；这不替代来源/规则授权和 CAS。

### 验证证据与边界
- 三条真实 LF 2025 月度聚合各返回 12 行；完整分组 7580 项均有结果，九个失败身份复验后未解决为 0；前端和模拟浏览器通过。
- 真实 admin 登录后的 Agent/BI 独立同值对账、受限账号授权矩阵、真实审计和负载尚未完成，不能宣布业务 Gate 通过。
- **可复用结论：多入口可以共享能力，但必须在进入点之后尽快汇入同一授权、执行、证据和交付链。**

## 2026-10-19｜角色生命周期的归档与身份墓碑

- 归档只接受停用、非受保护的 CUSTOM 角色；恢复仍为停用。归档后不能编辑、启用或新增分配，但允许通过原撤销流程清理已有分配。
- 永久删除只接受已归档且没有任何当前 assignment 的角色；过期 assignment 也必须显式撤销，不能因“不再生效”而跳过历史关系清理。
- 删除保留稳定 key 的墓碑和审计，普通/归档列表不再交付该角色，并禁止同 key 重建误承接旧配置或引用。
- 开关关闭只隐藏和拒绝新操作，不得重新激活历史归档或墓碑；含生命周期事实的数据库拒绝有损降级，真实使用后采用关闭入口和前向修复。
- 0055→0056 演练、备份、实际迁移及 61 项聚焦/115 项相邻后端验证通过；真实管理员写操作与 Owner 理解验收仍待完成。
- **可复用结论：可删除的管理对象仍需要不可复用身份；“不再授权”与“历史关系已清理”是两个独立条件。**

## 2026-10-20｜标准报表兼容要保留原 QueryEnvelope 身份

- 真实网络入口已产生 QueryEnvelope V3，而标准报告 sidecar/执行输入白名单仍拒绝；Owner 批准仅为标准 sidecar 和存在 report-window 的输入恢复 V3 兼容。
- 原 schema、ID、revision、canonical hash 和 network context 必须完整传递；不能重标 V1、裁掉网络绑定或制造替身通过校验。ad-hoc V3、无 report-window 的 V3 和错误身份/hash 继续拒绝。
- 标准金额复用已有 `lf_governed_metric_by_id`，避免通用选择器回落到旧 v1/UNCONFIRMED。日粒度事实超过 24 时，默认 claims 预算对齐既有执行上限 64；显式小预算仍 fail closed。
- 98 项完整合成链路通过；真实探针首次发送前失败，第二次发送 1 次但 execution 拒绝、任务 failed，因此只确认技术修复，不确认真实月报验收。原因码为 GOVERNED_LF_ANALYTICS_PRIMARY_FAILED / GOVERNED_SALES_LEGACY_FALLBACK_BLOCKED，深层根因待确认。
- 核心入口：`request_plan_v1.py`、`governed_analytics_execution_input_v2.py`、`governed_standard_report_coordinator.py` 及 10 月 20 日 V3 兼容 ADR。
- 可复用方法：按入口实际版本 → 下游接收集合 → 原引用完整性 → 限定负例 → 真实业务请求逐层核对；每批证据绑定快照，后续代码变化不继承原完整 Gate。
- 当时学习记录（现仅按需选用，不是待办或门禁）：负责人尚未确认可独立解释身份绑定与受限兼容；可用同一个 V3 引用追踪 resolver、sidecar、编译和 coordinator。

## 2026-10-20｜SSE 协议终态与 HTTP 连接结束应分别处理

- 有效 done 表示协议完成，前端可取消 reader 并结束等待；HTTP EOF 可能迟到，不能用它作为唯一完成信号。failed/refused/error 同样应及时结束 UI 气泡流式状态。
- 90 秒网络静默计时只约束无数据读取，收到数据重置；它不替代后端任务预算，不应自动重试或扩大授权。
- 发送和停止共享一个按钮时，停止事件阻止 form 默认提交；草稿与待发送队列继续按原状态机保存。
- 输入/输出链：`api/chat.ts::streamChat` → `stores/dialogue.ts` → `MessageBubble.vue` / `DialogueComposer.vue`；共享调用方和生命周期测试覆盖终态。
- 前端 147 files / 1140 tests、构建、真实 Vue 组件合成状态浏览器验证通过；没有真实模型/业务调用，尚不证明慢模型长期体验。
- 可复用结论：协议状态、连接状态和 UI 状态需要明确对应；检查收到的终态、读取循环退出及页面状态，而非只观察 HTTP 200。

### 2026-11-13 补充：注释心跳不是业务事件
- `SseParser` 跳过合法注释/无数据块，仍拒绝非法业务帧；`streamChat` 与非生产便利入口 `postChat` 共用 parser，不另建宽松解析器。心跳只证明传输活着，不证明任务完成或延长业务预算。
- 同一慢流 fixture 修前传输已有 done、客户端仍因注释帧报 sse_contract_invalid；修后隔离 HTTP 静默15.209秒后心跳再到 done，实际 Electron parser 也通过。回读 green-vitest.json 为202/202，身份回归35/35。
- 目标服务端慢流尚未执行；独立服务端合成任务15.141秒心跳与16.125秒 done 仅是隔离证据。入口：`apps/web/src/utils/sseParser.ts`、`api/chat.ts`及11月13日系统验收 v2。

## 2026-10-20｜离线观察快照具有独立的可信边界

- Owner 明确批准外贸管理员离线研究入口；`foreign-trade-snapshot.v1` 是版本化离线观察产物，不是 AnalysisOutputEnvelopeV2，不能直接作为聊天或正式报告的 Verified Analysis。
- 数据链：外部数据根的原始来源 → `scripts/foreign_trade/` 离线处理 → 摘要/路径/schema/计数校验的只读适配 → 正式管理员授权与审计 → 看板。前端只展示已有值，不在线扫描或补算指标。
- 来源 `date` 仅称来源记录日期，候选身份不等于终端客户，记录数不等于订单/独立提单，缺失月份不补零；吨数、金额、市场份额和增长率没有获准语义。
- 首版开关 `FF_V2_FOREIGN_TRADE_DASHBOARD_V1` 本地 true、typed/example false；关闭并重启停止交付，历史产物保留。来源或权限错误明确拒绝，不降级到原始数据。
- 依据为 10 月 20 日外贸 ADR 的明确授权及实施边界；代码仍在开发，当前快照 Gate 和业务抽查未确认。后续 Agent/部门/在线查询要走正式来源及主链合同。
- 可复用结论：访问者具备管理员权限，不会自动提升产物的事实验证等级；展示用途、证据等级与数据授权必须分别声明。

## 2026-10-21｜动态执行共享预算与独立规划许可

- 真正的结果驱动规划需要在首个实际工具结果完成后再请求下一步；固定 DAG、宿主预设分支或替身输出不等于真实模型动态性。
- 同一个 Run 注入原 ExecutionBudgetController、绝对 deadline 和 cancellation。child Batch 记录当次 dispatch，用量累计放在 LoopSnapshot；失败不退还调用数，安全复用不伪造新 ToolResult 或物理调用。
- 查询指纹绑定真实参数、指标口径、来源/数据版本、Grant/行列策略和结果 schema，排除仅调度随机 ID。复用前仍重验当前授权与来源，不能跨用户/范围复用。
- analysis_planning 与 answer 独立发布/绑定；可信 producer 的真实合成结果、精确输入/来源/context/destination hash 和强制事务审计共同建立许可。synthetic 自报标签、answer 绑定或旧汇总许可不能替代。
- 原网络传输在密钥读取前和 HTTP 前重验；审计事务失败即拒绝。真实 Oracle 数值及元数据均不能借 synthetic 许可外发。
- B3 277 项、B4 282 项和完整替身传输 2 场景通过，均为本地合成机制证据；13:36 已发布 planning 绑定为 0，里程碑 A/B 未通过，普通聊天动态入口尚未切换。
- 入口：execution_loop_budget.py、dynamic_analysis_execution_loop.py、plan_executor.py、dynamic_analysis_step_planner.py；综合方案 §18.7–18.9。
- FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1 本地 true、typed/example false，local YAML 同步；需明确模型用途绑定、来源许可及加载后才可用。关闭并重启回退，保留历史审计/产物。
- 当时学习记录（现仅按需选用，不评价人员能力）：未确认负责人能独立解释 dispatch 与累计用量；可沿两次调用回执核对是否只取得同一份 Run 预算。
- 2026-10-22 补充：普通入口已取得同请求替身串联；同步 planner 的 await 用原取消信号和剩余预算及时收口，迟到结果不调度，不声称强杀供应商线程。两开关后续获准 true 并重载，但生产 BusinessPlanningInputAuthority 仍 None、真实输入许可未具备；合成源水位仍拒绝正式 Evidence，真实 A/B 未验收，负责人暂停真实规划验收。

## 2026-10-21｜多 Batch Evidence 保留实际子计划身份

- LoopReceipt 只说明执行终态/lineage，不等于 Evidence sufficient。每个实际 child Plan/Input/Spec/Control/Batch 保留原身份，不重挂 root Plan 伪造一个 Batch。
- 精确 source manifest 逐项解析原制品；联合覆盖按 root 需求核对。仅十月不能代表全年，未知水位、口径/控制冲突拒绝；合成 producer 的 not_applicable 水位不能改成虚构 known。
- 同语义同值选首个实际成功事实、保留所有 alias 和限制、只计算一次；不同值或水位不一致首版拒绝，不能按“最新”裁决或丢失冲突来源。
- 新 Evidence/AnalysisInput V3 与原 SnapshotV3/OutputV2/Delivery/AnswerView/Report 采用封闭版本分派；旧 hash、旧拒绝以及新旧交叉错配拒绝保持。宏 V4 handoff 受控，不扩展动态 Delta 恢复。
- 本地 B5 Evidence 139、节点相邻 112、概览报告 56、历史 14 项通过；原 recorder 1 项通过。普通入口和整体门禁仍待收口，不能算真实业务可交付。
- 独立红例：direct Plan 正确未选 calculation findings，但转报告要求至少一条选中叙述，当前失败。应由 Delivery 明确构造报告 Plan，不能静默从 Inventory 捞回未选 Claim 或放松 narratives 校验。
- 入口：execution_loop_evidence.py、evidence_v3.py、analysis_input_v3.py、原 V4 reducer/Resolver、report_snapshot_v4_projection.py；复用既有动态主开关。
- 可复用结论：执行成功、事实充分、分析已核验、某种呈现可交付是四个独立条件；每次转换保留可回溯的真实来源。

## 2026-10-21｜问题意图到交付形状的确定性投影

- Routing 的 requested_output_shapes 冻结形式意图；Analysis 只产出有证据的计算/Claim/DataView；Delivery 在既有投影点选择简答、概览、比较或报告，不重新理解原问题或查询数据。
- 前端只消费 typed blocks/稳定指标 ID，同一组件服务实时草稿、完整回答和历史；折叠只改变阅读层级，不丢复制精度和依据。按负责人要求当前只承诺桌面端。
- 当前活动回答的已接收正文可渐进展示，历史直接完整展示；动画不延迟核验/持久化，不制造未来值。增量分块仍在完整视图验证之后产生，不能冒称分析未完成时已提前交付。
- 真实年度概览与简答分别收到 96/27 SSE 事件、各 10 网络块，合计一致、块组合不同；分析组合前端 1179 项通过。半年比较仍未接通，direct 转报告有独立红例，全站主题夹具未全通过。
- FF_V2_ANALYSIS_DELIVERY_COMPOSITION_V1 本地 true、typed/example false，已重载的分析组合有真实页面证据；FF_V2_ANALYTICS_SUMMARY_EGRESS_V1 保持 false，使用本地核验摘要，不能声称云模型业务解读完成。
- 入口：analysis_directive_service.py、governed_sales_delivery.py、AnswerViewRenderer.vue、DeliveryMetricGridBlock.vue；依据为 10 月 21 日分析组合和自适应交付 ADR。
- 可复用结论：显示更丰富取决于已有可交付事实和明确意图；计算、文字、呈现计划的权限边界不能靠前端排版替代。

## 2026-10-22｜混合工作树的清单哈希集成与任务级恢复

- 按审核过的清单/补丁/来源哈希，将隔离成果逐文件落到日常目录；不按时间选“最新文件”，不把整分支历史盲目合并到用户混合工作树。
- 每次写入前核对源/目标/配置哈希，保存原字节并验证备份；不触及的 272 个既有改动和原暂存区校验保留。本次 77 路径为 18 新增、55 修改、4 替换 SVG 删除。
- 恢复先 dry check，按本批清单和当前字节精确恢复；HEAD、暂存、配置或无关文件漂移则拒绝。后续独立开关变更需要先撤销其本批差异，不能将旧 true/false 备份当作无条件恢复目标。
- 日常目录后端 463、前端 282、KB 冻结 10 项通过，类型/构建/Ruff 通过；不是全库 Gate，也不代表真实界面/模型验收。
- 依据：logs/local-integration-20261022T034845Z/handoff.json、integration-manifest.json、integration-only.patch；备份可能含私有配置，不提交/分享。
- 可复用结论：任务增量和用户原修改必须能分别证明；集成与回退都要绑定实际当前状态，而非仅记录“已经备份”。

<a id="model-access-history"></a>
## 2026-10-22｜模型接入按目录草稿测试发布与许可分阶段验收

> 时点说明：下述配置/许可/页面测试状态限10月22日，不是当前环境清单。10月26日型号适配与加载证据见[兼容报告](../reports/model-addition-20261026/REPORT.md)；其共享探针成功不等于新增模型已发布或员工业务通过，不复用旧维护授权。

- 官方候选/目录获取只说明可选择型号；草稿绑定不代表当前发布，MODEL_TEST_REQUIRED 也可能是记录过期而非连接失败。发布、进程加载、输入/接收方许可和真实调用结果分别核对。
- 两步配置及“保存并启用”复用原保存→校验→测试→发布流程；权限不足、已有未审草稿、校验/测试失败均阻断发布，保留输入和原活动版本；规划用途不自动继承默认 answer。
- 403 先看后端 error_code/审计阶段。egress_destination_denied 不是角色无权；UI 修提示不能放宽地址安全或当作连接恢复。
- OCR 固定图探针从 30 秒改为有证据的有界 60 秒；精确文本、原授权/目的地和无自动重试保持。77 项后端与真实固定图 passed 只证明探针，不替代业务文件质量或发布验收。
- 模型页已有多轮局部通过；最新 refactor 单测 66 通过、浏览器 15 通过/1 失败。前端性能收益不能从“少了选择器”推断为供应商响应提速。
- 实际两动态开关本地 true、typed/example false、API ready；生产输入 authority None、summary egress false，真实业务仍阻断。配置开关不签发数据许可。
- 入口：ModelConfigPage.vue、ModelConnectionDrawer.vue、model_access_probe.py、原发布/网络控制；证据见今日两步配置计划、OCR/feature-enable 回执。
- 当时学习记录（现仅按需选用，不是完成条件）：负责人尚未确认可独立区分目录、测试、发布、许可，可沿一次正常操作的阶段结果讲解。
- 2026-10-26 模型兼容补充：共享 _apply_thinking 仅将 glm-5.3 的 disabled 意图转 enabled/low；legacy generate/stream、已发布模型生成与连接探针复用同一边界，旧型号和原预算不变，不新增通用开关。后端 238、evaluation 71 及重载后 6 个固定回答/2 个 JSON 探针通过；未发布新模型、未改变默认模型。早期拒绝未留供应商正文，不能追认为唯一已知根因；10 秒超时历史仍保留。依据：docs/reports/model-addition-20261026/REPORT.md。7 月“关闭 GLM thinking”的经验不能无条件跨型号照搬。

### 2026-12-15 补充：目录版本、显示别名与调用身份分离

- 静态确认 `c979ac71` / `docs/api/model_access_v1.md`：账号列出状态、官方候选、版本来源、历史参考分开；公开资料失效不把旧参考升级为当前账号版本。此处只核对本地实现，不核实供应商型号的当前事实。
- `ModelAccessService` 核对同连接修订下成功目录中的 `recorded_version`；更换调用 ID、接收方或凭据时清除旧记录，旧客户端省略字段只保留同一模型记录。UI 的 `modelDisplayName` 供管理页、抽屉及聊天选择器复用，保留自定义别名，不改变外发 model_id。
- 既有目录→草稿→测试→发布→逐调用许可链不变。三个 model-discovery 浏览器批次保存为 passed，仅说明各自局部 UI；不推定真实目录外发、模型发布、运行加载或业务质量。复用入口：既有模型接入知识卡、今日日报与上述合同。

<a id="office-history"></a>
## 2026-10-24｜受治理 Office 的实际产物验收与增量边界

> 适用性（2026-10-27 整理）：以下R2“未完成”是10月24日当时状态。后续[R2收口](../reports/skills-v1-synthetic/r2-closeout-20261024/README.md)、[R2定点及新员工流程](../reports/skills-v1-synthetic/r2-targeted-20261024/README.md)、[R3报告](../reports/skills-v1-synthetic/r3-20261025/README.md)分别补齐副本、多来源/对账、阅读及代表会议任务证据；不可跨run拼接。共享目标847f在10月25日已获准加载，见[该次维护记录](../reports/skills-v1-synthetic/r3-20261025/release/maintenance-20261025T044236Z/README.md)，不代表现在仍运行该版本或全部业务通过。后续自然语言准备仅按[10月26日报告](../reports/skills-v1-synthetic/office-acceptance-20261026/README.md)限定结论：管理员合成代表任务通过，人工效果、员工新链和共享开放未完成；不推翻既有合同及真实业务暂停。

### 解决的问题与数据流
- 承接 10 月 23 日证据：表格精确编辑不能使用检索 manifest 字符串；模型“完成”不证明文件值/类型/来源正确。原链为 Routing 冻结计划和选区→Execution 物化获准输入/实际字节检查→Evidence→Analysis 核对业务不变量→Delivery 当前权限下载。
- 原件/选区/计划/pin/候选 hash 分别绑定；未选列和隐藏页不进入模型。问题数、匹配关系数、修改单元格数分开。CSV 只扩相应聊天入口，不自动扩公共知识库。
### 已有验证
- 10月24日当时：资料报告真实合成 18 次模型请求后 DOCX/PDF/PNG 与拒绝下载矩阵通过；单补列 5→3 行、匹配2/修改2/问题1，前导零/0/未选列和下载通过。合并13→13行，后续零模型下载复验通过；多来源补列和对账仍有失败。后续已补新员工流程，见本条R2定点链接，各格式范围分别保留。
- 10月24日当时：copy-r2 受控独立检查为 candidate_copy_structure_checked、0模型，原件不变/版本漂移拒绝、零修改 no_changes；不是全链业务验收。structured_meeting 已批准 r2 并有接线代码，当时未找到真实标准答案报告。后续R2已验证代表副本员工流程，R3代表会议4项标准答案及文件通过，不能继续将此“未找到”作为当前状态；仍不代表所有会议输入通过。
- 历史失败保留：phase3-meeting-structured-20261024 首次资源未固定，0模型失败；v2 准备通过但唯一调用 60.016 秒 MODEL_PROVIDER_TIMEOUT，试跑失败、无产物、清理确认。后续R3成功不抹除该次失败，也不把其回写成成功。
### 为什么这样设计与边界
- 完整副本交付权不能从选区许可推导；cache invalidated 不是已重算，no_changes 不伪造业务写入。字段 null 与核验 unknown 不同；会议的建议/决定/否定/主人与日期须独立核验，不能只验证有引用。
- 10月24日范围：历史 verified Analysis 外发 ADR 仍 PROPOSED，结束的单次许可不复活；当时完整员工浏览器流程未完成。此项员工缺口已按上述R2/R3代表流程分别更新；真实业务暂停保留，本地开关不证明共享加载，10月25日仅以对应维护证据说明该次目标加载。
- 入口：office_workbook_execution.py、office_workbook_verification.py、office_skill_runtime.py、managed_skill_run_service.py；依据为 integration.v1/r2 ADR 与 docs/reports/skills-v1-synthetic 下 10 月 23 日 verification.json。
### 当时的学习记录（现仅按需选用）
- 负责人业务规则与 r2 实施批准已记录；当时未验证独立技术判断，不将此列为完成缺口。用户要求讲解时可用版本漂移拒绝和部分完成样例对照原件/计划/候选身份。
- 60秒表达：在原五层中冻结授权选区并独立检查实际文件，分别验收生成、事实、下载和历史；保留冲突、缓存未验证及失败样例，不用模型自报或固定工具通过冒充整体业务成功。

### 2026-10-26 连续性更新（证据窗口 10 月 25–26 日）
- R3 后续报告已关闭阅读代表单问题、会议标准答案及部分员工表格流程缺口；会议管理员/员工各 12 次调用、4 项标准答案通过，不是任意自由改写或固定 KB 问题全通过。多页 PPT 仍超时无候选；PDF 4a 通过只证明独立草稿候选，不代表发布或完整副本 PDF/PNG。
- 原 concat 7 行是计划执行成功却业务目标错配；新 proposal 先明确 concat/enrich/reconcile、基准、映射、fill_empty/overwrite，再以 actor/workspace/session、来源版本/hash、pin 与 15 分钟有效期冻结；确认时重验，变化失效。
- 当前最小路由仅发送当前用户指令，结构/选区由授权 Execution 检查，不让模型自行读表或扩来源。确认前后共享 16 次/240 秒，不重置预算；一次真实合成 enrich 为 1 次准备+9 次 Agent、约195.9秒，输入7/输出4、匹配3/修改单元格6/问题1，原件不变、实际下载及越权拒绝通过。
- 新 proposal 的完整员工浏览器链、管理员效果评审、共享启用与发布仍分别待验；DI 合成身份不能冒称生产员工登录。原真实业务暂停不解除。依据：docs/decisions/2026-10-26-office-natural-language-plan-proposal-v1.md、docs/reports/skills-v1-synthetic/{r3-20261025,office-acceptance-20261026}/README.md。

### 2026-10-27 后续证据与停止边界
- 旧平台独立冻结验收29类87主场景为35 PASS/28 FAIL/14 BLOCKED/10 PARTIAL；8次员工DOCX/PPT文件生成且检查12页PDF不等于8次业务通过。PPT-01/03通过、PPT-02页数不符，不能继续泛称PPT无产物，也不能泛称PPT全部通过。
- 负责人随后停止旧完整平台路线，未完成项保留历史；本地DOCX/简单Excel复用不等于迁移Office Agent/发布体系。依据：`docs/reports/agent-full-acceptance-20261026-run02/RESULTS.md`、`docs/reports/2026-10-27-reusable-assets-review.md`。不同run不拼接，新系统未实施/未验收。

<a id="recording-history"></a>
## 2026-10-24｜请求阶段诊断与持久记录分别验收

> 适用性（2026-10-27 整理）：下文“未找到独立报告”仅是10月24日当时状态，[10月25日结项报告](../reports/2026-10-25-recording-status.md)已确认本地开发及限定定向验收完成；共享加载另列，不能把独立知识库业务失败挂回本模块。10月26日仅重新处理兼容回答标签的具体缺陷，正式页面只读证据覆盖该UI修复，不追认全部后端补丁已加载。旧失败及限定结项保留，重开条件以当前手册为准。

### 解决的问题与核心链路
- 承接 10 月 23 日快照修复：正常 Span 退出不等于业务成功，handoff 不等于分析完成，零耗时 lineage 不等于层耗时。沿原 Sink 记录类型化开始/终态，读取时按请求 ID 汇总保留日志，实际区间并集避免父子/并行重复相加。
- 冻结版本来自请求当时 RuntimeSnapshot；不拿当前配置补历史。兼容、不适用、缺失、失败与 Primary 分开，前端不按固定比例估算阶段耗时。
### 验证与强制记录后续
- 原 JUnit 183/114/102 次执行均无失败，去重332项；共享 API 曾获准重启，公开合成请求和历史读取/桌面浏览器已有证据。这不是后续强制记录能力的全套验收证明。
- 10月24日当时：OWNER 批准 FF_V2_OPERATION_RECORDING_REQUIRED_V1，执行前持久锚点、flush/fsync；失败即停止，返回 diagnostic_persistence_unavailable，不发成功 Done。已有代码/本地 true，当时未找到独立报告或共享加载证明。后续本地有限验收已按上述结项报告关闭；共享生效须依对应加载证据，不保留“全部未验”的过时结论。
### 边界与复用
- 进程硬退出可只留 pending 锚点，不猜终态；永久存储故障无法保证记录故障自身。已经流式发出的内容不可撤回，服务端完成不代表浏览器确认。ID/hash 是引用身份，不是正文永久保存或下载许可。
- 入口：query_log_stream.py、domain/observability/sink.py、operation_span_projection.py、operation_snapshot_service.py；正式依据 docs/decisions/2026-10-23-required-conversation-recording-v1.md。
- 当时学习记录（现仅按需选用，不是完成门槛）：负责人独立归因判断尚未确认；可选择一条不完整请求，沿锚点/开始标记/最终记录说明事实与未知。60秒表达：将“诊断展示准确”与“记录持久性保证”分阶段验收，复用原控制面，不制造绿色状态或第二编排链。
- 2026-10-26 回读更新：docs/reports/2026-10-25-recording-status.md 已明确本地开发与有限定向验收关闭；去重 226 项、后续历史投影 34/试跑记录5（替身0模型），旧5521条记录读取前后原JSONL hash不变。试跑入口锚点、后台观测继承、typed终态投影已有证据；10月24日的“未找到报告”不再作为当前状态。部署加载与独立固定KB业务拒绝分开，不因后者重开记录模块，也不将不同Run拼成同次验收。

## 2026-10-26｜指令型 Skill 复用生命周期而不继承事实权威

### 问题、设计与边界
- 文本指令需要可安装/检查/启用/禁用，但不得变成跨层脚本入口或业务证据。沿原 ZIP/GitHub 封装、不可变版本、CAS、授权和审计加载 SKILL.md 及引用闭包内 UTF-8 文本；缺失、循环、越界、未知资源拒绝，不执行脚本/工具/二进制或外部 URL。
- QR 既有业务优先级不变，仅 conversation.social_reply 承接；Execution 用摘要选候选（至多32，超过转人工明确选择），再精确 pin 加载。只带当前用户指令，禁用后不借历史重新发送旧技能输出。
- skill_package 仅为受控指令来源，不进入业务 Evidence；摘要/正文每次模型调用都重验当前版本、状态、人员及目的地许可。检查通过不是模型效果验收；Office 仍要求同 pin 真实试跑及实际文件核验。
### 证据与复用
- 后端88通过/1 Windows链接跳过，前端154及14个拦截API Vue场景有报告；隔离HTTP/SQLite替身不等于真实模型或在线GitHub接入。FF_V2_MANAGED_INSTRUCTION_SKILLS_V1本地true、示例false；报告共享进程快照未加载，收尾未重启/启用。
- 入口与依据：docs/decisions/2026-10-25-managed-instruction-skills-v1.md、docs/reports/2026-10-25-skill-lifecycle-implementation.md。
- 60秒表达：复用同一生命周期管理指令包，在逐调用许可下加载精确文本版本，把安装完整性、运行授权和业务正确性分开，不让指令包装成事实或工具权限。

## 2026-10-26｜附件企业预授权不替代逐调用检查

### 问题与核心链路
- 重复人工 grant 不适合已批准的企业附件用途；策略只覆盖精确 workspace/profile/destination 和已有 purpose，不外溢至 KB、数据库或其他供应商。
- 每次实际发送仍重验 actor/session、来源父链/版本/可读性、用途、预算与审计；审计失败不发送。UI缓存只展示可用性，不能签发许可；旧精确grant路径保留，关闭预授权不是关闭所有旧有效grant的总开关。
### 证据、取舍与风险
- 原路径grant查询8次变0、SQL112变104，但中位16.105→16.517ms，不宣称延迟改善。JUnit204通过；后续输入稳定与终态投影另有定向证据，不能相加当唯一套件。
- 最新真实XLSX单请求10次模型调用后 partial，结论/概览可显示且刷新保留；独立semantic-review仍未通过内容准确性。响应头等待0字节不能证明供应商排队，不能用HTTP200、空错误字段或UI恢复把业务问题关闭。
- 依据：docs/reports/attachment-preauth-20261025/REPORT.md 与 workflow-xlsx-11/semantic-review.json；不复制原业务行到知识库。60秒表达：把企业预授权变成逐调用控制的输入而不是旁路，减少重复授权操作但保留实时撤销、精确范围、审计失败关闭和独立内容验收。

<a id="asset-review-history"></a>
## 2026-10-27｜资产去向与验证等级分开

### 问题、方法与取舍
- 原平台局部成功不代表员工完整目标成功。负责人已停止旧完整路线；审查完成不等于旧问题全部解决、新系统完成或准许删除旧资产。
- 先核入口、依赖、批准口径与数据权限，再以独立标准答案验证，最后决定保留定义、局部函数、过渡API或不迁移平台。分类是去向，验证是已知程度，两者分开。
- 优先保留五项批准销售/物流指标、字段映射、固定只读SQL、独立核算及代表材料；第一条候选仅2025月度订单数→Excel→改2024保留要求→重开原对话及无权身份反例。
### 核心链路与证据
- 旧受控销售API仍依赖Container、RoutePlan及Evidence/Analysis/Delivery，隔离analyst员工12月订单数12/12一致、匿名401，只证明该旧入口。Oracle执行器的只读事务不能替代身份/来源/行列授权。
- 当前本地DocxParserReal合成文档4块一致；write_table_candidate的12行整数、12来源及公式样文本通过，零模型调用。不证明复杂排版/OCR、Decimal金额、公式重算或授权下载。
- 资产审查记录41个选中文件未变，38有隔离副本一致、3无副本；不等于全进程加载一致。收尾回读7个证据/产物hash均匹配。
### 当前边界与复用入口
- DSH只是优先验证候选，独立当前环境适配、员工权限、多轮恢复及整条交付未验；没有实现新固定查询工具。旧UI、记忆、编排、Office发布及管理后台保留追溯但不列首轮迁移。
- 现有RAG依赖索引/发布/权限，不列首轮必带；若后续迁移仅带原始资料及权限定义，派生索引重建。日期较新不自动推翻在用仓库合同。
- 权威证据：`docs/reports/2026-10-27-reusable-assets-review.md`及同名evidence目录；旧整改停止状态见`docs/reports/controlled-autonomy-20261027/task_plan.md`。
- 60秒表达：用独立答案和调用链区分函数复用、过渡API与新系统验收，保留业务资产和失败证据，把后续实施收敛到一条完整员工结果，不把停止写成成功或删除许可。

## 2026-11-02｜有界任务恢复与用户结果分别验收
- 问题：观察连接断开不应使已授权任务丢失；恢复不能重新查询/写文件或绕过当前权限。
- 方法：原请求绑定→持久 run/checkpoint→执行工具→产物确认→可续订观察；用户改输入与模型改工具参数分开，取消终态阻断迟到结果，恢复沿用原期限和预算。
- 复用原受控查询、附件 manifest、Excel writer 及 Evidence/Analysis/Delivery；不因工具循环变短就删除治理。业务事实、来源绑定与引用排版仍分别归属对应层。
- 验证依据：`docs/reports/agent-comprehensive-20261102/report.md`及最终 XML；隔离员工销售两年24个值独立对照、历史下载与实际进程中断窗口通过。前端313、后端21/86/76/66为重叠集合，不相加；当前收尾只回读证据。
- 适用边界：单worker、原任务期限、指定批准来源；不证明任意崩溃点exactly-once、多worker接管、远端模型计算停止、整体提速或共享发布。正式开关报告为false、隔离true。
- 第二知识库及员工未发布办公技能仍阻塞；销售接续恢复报告原附件失效，只作历史正文，不冒充当前重跑。
- 60秒表达：将请求身份、执行状态和观察连接解耦，以独立结果和原产物验证恢复，同时保留权限、预算和证据核验，把隔离验收与发布门禁分开。

### 2026-11-04补充：正确性、覆盖与技术失败分别判定
- 完整请求→候选覆盖→核验删减后重算→旧draft review补齐→实际Delivery正文/表格；有依据的未知可交付，泛化无法完成不是完成。覆盖合同版本进入复用键，历史对象保持旧hash。
- 47固定8任务/9供应商尝试中，月份扩展假阳性、未来扩展漏判及两覆盖技术失败仍保留；形式拒绝不证明语义正确，退出码0不证明业务通过。7次成功已知19,775 tokens，失败usage未知。
- 本地29/130/234/127各批通过；110边界检查含1个根配置断言失败，不相加。测后JSON指令/拒绝分类/可信协议反馈仅停机同步，未真实复验，四轮未执行。
- 依据：`docs/reports/agent-comprehensive-20261102/integrated46-coverage-repair.md`、`integrated47-independent-review.md`。复用时固定输入与独立预期，不以单配置样本泛化模型能力。

### 2026-11-03补充：恢复与片段成功不等于整链成功
- integrated37真实回指已生效，但模型用旧表编辑重建清单，两次参数拒绝后没有新文件，R3未执行。38仅离线准备，不能把旧截图/下载拼成同版本三轮验收。
- observe_tool保留原诊断、JSON和tool_call_id，只附既有工具合同及条件性下一步；历史建议投影来自选中完成答复已显示正文，保持顺序/重复，目标移除即失效，以低信任数据而非Claim/Evidence消费。
- 回读证据：coverage-feedback-38-final 53通过、portable工具反馈9通过；scope-final为14项1失败，ready才14通过（测试夹具datetime序列化修正）。不累加，不宣称真实模型选择或完整内容已验。
- 独立服务停机与许可撤销是安全收尾，不是全部配置回退：active36临时Pro仍因正常探针回退门禁未过待维护。当前根.env两个开关true而YAML false，历史false不能代表现在；共享加载未验证。
- 同日预算调整正在另一任务推进，固定三次调用的旧证据不可当当前源码合同。保留期限、取消和数据控制；不从本地测试推定新的真实结果。
- 复用入口：`docs/reports/agent-comprehensive-20261102/integrated38-runtime-handoff.md`、`integrated37-runtime-handoff.md`及各XML；原失败和正常回退待维护均保留。

### 2026-11-06补充：原件核对与原会话交付分别留证
- 手册目录与详表数值不一致时保留两种来源；答案声称缺页时，用可定位的详表片段反查。前者是材料冲突，后者是答案错误，不能用统一“信息不足”覆盖。
- 本地手册摘要对照了626个解析片段、23个目录条目及26张性能表；会话历史仍显示未完成，补写不追认线上成功。复用入口：`logs/product-manual-live-20261106/manual-local-summary.md`及同目录历史记录。

### 2026-11-05补充：双维完成状态与有界协议恢复
- coverage.v3把completion和information_state分开：有依据的未知可已回应，但候选必须实际包含未知边界与所需资料；核验删减后重算，Delivery仍核对实际正文。历史v1/v2不隐式升级，复用键消费版本。
- 首调与一次协议修复从实际DTO生成同一完整schema；单调用超时与上游总截止分别约束，不把已发布60秒误作两次合计，也不扩充上游预算。建议受众与事实前提分开，不能用受众身份豁免事实。
- 第54轮初验150cc与修后2ab版本不可拼为同版通过；S03新回包自带gap，缺省复用分支的直接证据是旧失败回包本地回放。122/99/20项XML均通过、集合重叠不累加；真实C01/R46仍误判，四轮未进入。
- 依据：`docs/reports/agent-comprehensive-20261102/integrated51-completion-information-state.md`及`integrated52-fact-recovery.md`第54节。14次真实核验已知64,842 tokens，另10次发布/回退探针分账；独立绑定已回退Pro，不代表用户任务完成或共享发布。

### 2026-11-09补充：Step、核验复用与对等预算不替代内容验收
- Step把主请求、技术尝试、工具回执与原业务阶段关联；单条原状态投影保留修订坐标，压缩不删除原观察，不增加第二循环或记忆。
- 核验已通过结果仅在内容、版本化原文、当前授权和模型绑定有效时复用，当前Evidence ID重新建引用；整稿需求覆盖独立检查。投影去重不等于核验免检。
- 对照先固定共同源码与实载、输入、权限及各组独立额度；供应商实际、估算、执行中预占、等待和拒绝分账。只有双方完整正确才比较效率，失败/partial不能当提速证据。
- 当日最新预算对照40次外发/326865token，修后有定向修订与再核验但仍缺A01及完整建议；无预算拒绝/长度截断不能推导业务通过。最后账本误扣修复仅本地验证，未真实复验。
- 本次回读Step final/progress-green各62项通过，预算8/153/108项各自通过，集合不相加；共享加载及完整业务验收未完成。复用入口：`docs/reports/step-modeling-20261109/report.md`及各XML；不继承旧外发窗口。

### 2026-11-10补充：独立目标失败与副作用约束分别传递
- 原三批51场景为13 PASS/5 FAIL/33 BLOCKED；后续五缺陷在本地受控层复验，不改写原失败或把33阻塞提升通过。
- 仅聊天约束复用file_generation_forbidden贯穿需求理解、工具参数和实际导出；技术查询故障转既有failed回执，让独立附件继续，Delivery披露未解决查询并保持limited。权限、版本、预算和取消仍终止。
- 上下文追加/替换只折叠用户条件，保留时间、指标及文件限制，含糊约束先澄清；普通附件保留公式表达式、缓存状态和公式形文本但不计算，知识库默认数值解析不变。
- 本次回读四份XML为11/92/50/195项全通过且哈希匹配，前端JSON20项通过；8个生产文件匹配修复证据哈希。报告统计后端去重348项，本次不重跑。
- 复用入口：`docs/reports/2026-11-10-three-batch-functional-acceptance/2026-11-10-functional-defect-repairs.md`、`repair-evidence.json`。真实模型/共享加载仍未验证；Windows原生access violation根因未明，不写成业务根因。

### 2026-11-11补充：呈现修复不替代完整内容与版本验收
- 最终输出收口报告为C受阻：知识库两次改表仍文字、附件两次partial，普通介绍仍扩写事实边界。标题/列名含事实仍核验；逐行来源替换共同来源时必须涵盖共享条件。
- 原话和主题传至检索/Analysis、Delivery按已展示Claim ID去重及段落投影均有局部修复；不能据此推导用户指定形式和完整覆盖通过。来源、事实与呈现职责不合并。
- 最新重授权批次报告89次566837token，附件触及32/21次验收子限额，不证明产品全局预算耗尽；两批后停止，不借剩余额度开第三批。
- 回读XML：77/100/153各批全通过，中间115项2失败保留，集合重叠。收尾时12改动文件已有6哈希不一致（4生产/2测试），旧候选测试不代表当前树。共享发布未验。
- 试检索诊断另证实正确片段已召回但词法主体排序/等分摘录有缺口；混合4次均失败且用量未知。先区分原件、索引、候选、排序、摘录、正式答案，不凭预览缺失要求重建。
- 入口：`docs/reports/2026-11-11-final-output-closeout.md`与`2026-11-11-retrieval-preview-root-cause.md`。诊断方案未实施，原文只留本机证据目录，不复制企业原文到知识卡。

### 2026-11-12补充：主候选归属与依赖复用不替代真实验收
- native Goal知识路径改为原计划检索→Evidence资料→同一create_agent供稿→原Analysis核验→Delivery；续接原计划/回执，不重复历史读取、路由和执行。旧路径委派后主Agent退出，不能说旧系统每次生成两份答案；旧非Agent入口生成器仍有消费者。
- 减重仅按实际上下文容量读取、在请求内按候选/同来源内容/身份/授权/模型版本复用成功回执、完成批次先交付；整稿覆盖与最终顺序仍独立。受控70段材料4→2调用不等于真实速度或费用减半。
- 回读减重各XML及知识交接各XML，机器去重分别637/498通过，集合不可相加；知识交接10文件哈希当前匹配，减重6文件中3个漂移，不将较早结果覆盖最新整树。共享加载与真实模型质量未验证。
- 昨日输出缺陷已有后续局部复验，最新revision20修复整组重复及规定/建议归属但用户暂不调用，状态C不变；310项首跑2失败、相关89项及4项复验通过，另5旧协议夹具失败保留，不宣称全量绿色。
- 试检索续修有同v4词法对照、两次真实向量200及当时工作台实载；两次均重排未完成，明确降级，不写成重排通过。收尾5文件中3个不同于该候选哈希，不能把上午加载证据当最新代码实载。
- 入口：`docs/decisions/2026-11-12-main-agent-knowledge-candidates.md`；当日两份Agent实施报告、试检索修复报告及更新后的最终输出收口报告。后续只在适用授权内验收，不继承旧外发窗口。

## 2026-11-09｜目录迁移按消费者与部署证据分别验收
- 问题：模块搬深一层会改变字符串导入、patch与资源根定位；源码归属不能取代五层运行职责或部署输入清单。
- 方法：先冻结本批原字节和映射，再同批修消费者/公共入口/测试路径/资源定位；用AST允许变更范围、测试发现集合及wheel内容核对等价性，部署另验。
- 证据：目录规划记录308模块迁入16包，963个Python文件AST对照、10处根定位一致；迁移前后898测试文件/11919节点一致。wheel包含新模块且旧位置为0，但仍含901测试文件，不能宣称分发范围合格。
- 本次回读migration-tests为476项、443通过/31跳过/2失败；前后对照各100项均17失败。冻结Gate未过，全量运行因并行漂移停止，不把发现数写成通过数。
- 边界：保留app.main:app及公开协议，隔离副本和历史证据不批量改写；回退只按本批映射合并，不能用HEAD覆盖混合工作树。后续8文件漂移、共享加载与生产部署单独核对。
- 入口：`docs/plans/2026-11-09-code-organization-plan.md`及inventory.csv；`.tmp/verification/code-organization/`保留原字节、AST、XML及wheel证据。
- 60秒表达：我把物理迁移与算法变化分开，用消费者映射、AST、发现集合和包资源证明迁移边界；同时保留既有失败、并发漂移和部署缺口，不把目录整理写成全量验收或发布成功。

### 2026-12-07补充：规范端口、薄兼容与存量依赖门禁
- 12/9续办按12/7提交复核：`8a207914`将向量协议收敛到`domain/retrieval/vector_store_port.py`，旧`infrastructure/vector/base.py`只重导出同一对象；领域检索模块改依赖规范端口，避免并行维护两套定义。
- 同提交把`run_chat_stream`拆为入口与7个阶段，保留模块级patch接缝；源码职责分包不改变Query Routing→Execution→Evidence→Analysis→Delivery的运行责任。
- `test_layer_import_boundaries.py`用AST与显式旧边白名单约束新增反向依赖；领域检索设零外层边断言，但全仓仍有白名单，不能说所有依赖已清零。API检查按文件白名单，不是逐条边全量证明。
- `e7662586`记录整批denied在运行器出口拒绝，Evidence允许合法兄弟结果进入既有部分交付；4个旧模块的退役属于原工程提交，不是每日临时资产清理授权。
- 兼容出口仍有ingestion/profile/stage2消费者；被动shadow仍有container接线，不能见旧名就删。移除须核对调用方、配置/回退与原路径测试，另获业务代码授权。
- 验证强度：本次静态读取提交与指南；指南记载23项通过，未取得相应原始测试回执，不宣称本次运行或完整Gate通过。共享加载、用户结果、部署与当前未提交算法改动分别待验。
- 复用：规范定义收敛→保留薄兼容→限制新反向边→分批迁消费者→运行/部署另验。入口为上述提交、`docs/architecture/system_operating_guide.md`的12/7节和边界测试；不是重建第二条运行主链。

## 2026-11-03｜分段核验交付仍属于同一治理链
- 问题：长分析需要及时交付可独立成立的结果，但不能把原始模型token标记成已核验事实。
- 链路：Analysis独立核验片段→当前访问/Evidence版本/引用闭合检查→Delivery既有格式化→协商式verified_section SSE→前端暂态→最终完整结果替换；影子分析、跨目标依赖、比较/整体结论不提前发。
- 拒绝/取消/断线清除暂态，已发片段不再重复delivery_chunk；缺少实时访问检查端口时不发送。没有另建检索、编排或引用映射。
- 依据`docs/reports/verified-section-stream-20261102.md`：报告后端183/42、前端185及类型检查通过，组间重叠不累加；慢片段阻塞时快片段已到SSE，最终对象/hash与关闭基线相同。本次只回读报告。
- 边界：报告时默认关闭且未真实浏览器/模型/代理缓冲验收；11月3日根.env已true但YAML仍false，实际共享加载未查。回退遵守开关及重启授权，不由日报操作。
- 60秒表达：将及时呈现放在已核验事实之后，用原Delivery与客户端协商实现片段交付，并以最终结果一致、当前权限和失败清理限定可提前显示的范围；不把代码接线包装成已部署。

### 2026-11-18补充：补充Evidence接回主链且分层签收
- 补充Evidence复用原计划与共享预算：父Evidence保持不可变，新增一次有界补充后形成累计Evidence，再进入既有Analysis/Delivery；目标、查询范围、来源、权限、Release或checkpoint变化均拒绝，重放复用已有回执，避免第二检索权威。
- 隔离证据：`sup-final-evidence` 47项通过，`sup-final-bind` 17项通过；单项`run_chat_stream`接缝、销售物流离线主链、HTTP/SSE本地替身和前端12项解析也有通过收据。它们证明合同/隔离链路，不证明真实模型、数据库、浏览器或共享加载。
- Windows验证环境另行隔离：IOCP/UDP launcher与短路径使1项匹配链通过、11项未选；回执确认默认/Selector/Proactor自管道和长路径干扰是环境边界，未改生产文件。顶层manifest仍accepted而事件投影到completed/done、delivery仍running，保留为状态接缝。
- 方法论：阶段推进、协议通过、业务正确、真实来源、发布加载分别签收；`formal_real_rag_benefit_proven=false`时不把离线RAG补充收据写成真实收益。证据：`.tmp/verification/supervisor-implementation/sup-final-evidence/pytest.log`、`sup-final-bind/pytest.log`、`.tmp/verification/supervisor-async-env-research-20261118/verification-receipt.json`、`.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json`。

### 2026-11-19补充：真实Provider、source-backed配对与回放边界
- 同一活动Release、文档revision和source binding下，`SqliteVectorStore`实际命中parent `b0`与supplement `b10`，收据绑定parent/supplement/cumulative Evidence、Analysis V8、Delivery V7和finalization；这是source-backed contract证据，不是生产Container闭环或正式收益证明。
- 隔离真实GLM `glm-5.1` / `glm-current` 探针完成1次，最新receipt记录6297ms、合法JSON、0 embedding/销售/物流；正式活动DeepSeek发布未切换。真实Provider成功不能跨级推断复杂RAG质量、成本或人工切换条件。
- 后半链使用`response_replay=true`的受控适配器回放，canonical receipt记录`SqliteVectorStore → Evidence V8 → Analysis V8 → Delivery V7 → finalization`和1 passed；`production_container_full_chain_proven=false`、`formal_real_rag_benefit_proven=false`保留。
- 一次回放测试因live receipt期望SHA与文件原始字节SHA不一致而失败；按证据物料一致性问题处理，未把它写成产品根因，也未重跑或修改业务代码。证据：`docs/reports/2026-11-19-supervisor-full-real-model-update.md`、`docs/reports/2026-11-19-supervisor-source-backed-rag-runtime.md`、`.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-receipt.json`。
- 复用方法：Release/revision/source binding → 真实Provider接缝 → source-backed Retrieval → Evidence/Analysis/Delivery/finalization → 生产Container/收益/人工切换分别签收；哈希漂移先停在证据层。

### 2026-11-30补充：内容替身、预算与恢复投影分别签收
- 今日交接复核更正历史证据：`OfflineKnowledgeCompletion`以`REAL_MODEL_RESPONSE_REPLAY`占位claim和固定supported核验完成后半链，只证明替身装配，不证明原GLM正文正确；live9/replay8使用100000输入override，不属于默认16000。逐次回执与model=0汇总冲突时，不从汇总推定全部调用次数；父检索4条也不等于补查后全部外发4条。
- 旧live9有JSONDecodeError、原响应未保存，1113是字符数。截断/围栏/解析器原因均未知，不凭错误名增加业务容错，也不继承旧外发授权。复用入口：`docs/reports/2026-11-19-supervisor-final-handoff.md`第1节11/30更正。
- 本地依赖/开关启用与health/ready成功是手测准备，不代表复杂RAG收益。协调器analysis操作与业务Analysis必须区分；失联run的读取视图可投影interrupted/pending，但原journal不回写成成功或新终态。
- `.tmp/verification/supervisor-local-crash/fix-2026-11-30/repair-receipt.json`及21项投影/4项async XML支持局部投影修复；两份源码hash匹配启动记录，不覆盖全树。`native_crash_fixed=false`、完整真实问题未复验；最后span retrieval.fusion不足以认定0xc0000005根因。
- 可复用顺序：原始内容/替身→实际预算与逐次调用→同版本源码/实载→业务阶段/读取投影→原问题最终内容；每一项只签收其覆盖范围。60秒表达：保留原失败和原journal，以局部回归证明投影修复，不把就绪、受控回放或状态显示当真实用户结果。

### 2026-12-02补充：授权准备与安全/业务验收分账
- 前一日`local-test-egress-20261201`两份回执记录同Release/data profile下的配置操作，第二份含13用途绑定；purpose明确该本地测试阶段排除授权限制，policy_code_unchanged=true只是回执自述。它们不证明当前DB状态、拒绝路径、实际模型发送或业务结果，两批created/existing计数不加总为唯一用例或授权数。
- 复用顺序：记录类型→绑定版本/用途/环境→实际允许/拒绝与发送证据→同版本用户结果；测试准备不能扩大当前授权或豁免跨层控制面。服务ready和源码断言另记，不升级成测试通过。
- 依据：`.tmp/verification/sv-mainline/local-test-egress-20261201/receipt.json`、`all-model-purposes-receipt.json`；12/1两次desktop-runtime launcher日志只证明当时就绪。今天只回读物料，未连接DB/模型或新测产品；60秒表达：按证据类型限制结论，不把准备数量写成验收规模。

### 2026-12-03补充：公开投影、模型观察与同请求交付分别闭合
- 共享历史500定位到内部presentation_access_binding进入严格公开DTO；仅在公开过滤集合排除，保留服务端存储/访问重验。报告14条记录可生成DTO及用户恢复确认，不以删历史或放宽DTO修复。
- 单主体候选共用subject_label_is_bound；模型观察和提交共用_evidence_matches_task，避免看见不能引用的材料。原概况要求提取KNOWLEDGE_OVERVIEW_GUIDANCE给两个入口复用，独立事实核验不放宽；原始checkpoint/evidence/hash保留。
- Evidence→主Agent供稿→Analysis独立核验→Delivery时效附注→实时/历史视图；日期未审核仍partial，不因附注移到末尾而改状态。窄匹配历史兼容重建AnswerView，只读原存储/引用/权限不变；前端接收与显示排空分别完成。
- 报告原会话重发529ddfd2…约34秒/4调用、3段/1引用，刷新正文/CitationItem/AnswerView一致；这是限定真实结果，不是整体收益。14:40重载中断旧run及新登录resume的NETWORK_CONTEXT_CHANGED拒绝保留，重发成功不追认旧run恢复。
- 依据：`docs/reports/2026-12-03-chat-history-and-output-repair.md`、`2026-12-03-chat-delivery-presentation.md`及output-20261203保存检查。报告多批回归集合重叠，不相加；源码后续续改、完整Gate与普遍质量未验。本次只回读，不新调用模型/DB或重启。
- 复用顺序：原请求/版本/执行者→存储与公开投影→模型实际可见与可提交集合→独立核验→交付状态/限制→实时及刷新结果。60秒表达：修共享接缝，不改历史事实，不用新请求的成功覆盖旧失败或恢复拒绝。
