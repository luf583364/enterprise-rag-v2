# Knowledge Base Cutover and Semantic Auto-Routing Implementation Plan

> **2026-08-18 执行顺序变更：** 本文 Batch 0–2 保留为历史依据；原 Batch 3–8 已停止执行。后续主功能开发以 `docs/plans/2026-08-18-kb-semantic-mainline-first.md` 为准。不要再启动本文的回滚、安全故障注入、Shadow/旁路或全量发布演练。

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将已经实现的知识库版本化框架收口为可发布、可回滚的真实运行能力，并在此基础上实现授权范围内的语义自动选库、跨库检索和证据融合。

**Architecture:** 计划分为两个硬隔离阶段。阶段 A 只处理当前知识库升级工作树的发布收口、显式构建入口、`xlsx` 单库试点和第二知识库迁移；阶段 B 才增加安全画像语义索引、GLM-5.1 受控重排、Top 1–3 并行检索和 Evidence 融合。所有选库均发生在 ScopeGrant 之后，模型不能扩大授权集合或接触物理索引引用。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、SQLite、现有 VectorStore、Embedding-3、GLM-5.1、Vue 3/TypeScript、pytest、ruff、vitest。

---

## 1. 当前事实基线

新会话开始时必须重新验证，不能直接相信本文中的数量：

- 当前分支预期为 `codex/batch-knowledge-base-release-snapshot`。
- 当前 HEAD 仍是 `05cff93`；知识库升级主要存在于未提交工作树。
- 工作树约有 181 项变化，禁止 reset、stash、checkout 或覆盖用户文件。
- Alembic head/current 已到 `20260816_0026`。
- 知识库 Release/Snapshot 两个根 `.env` 开关当前为 `false`；运行时仍走 legacy 路径。
- 8 个真实知识库仍为 `migration_state=legacy`，没有 active Release、ProfileVersion 或 ActivationEvent。
- `KnowledgeBaseCandidateIndexBuilder` 和 `KnowledgeBaseReleaseBuilder` 已实现，但尚无完整生产构建入口/Worker。
- 旧 Retrieval 兼容测试 25 项通过，KB 冻结验收 10 项通过。
- 前端 232 项测试和 production build 通过；lint 为 0 error、1 warning。
- 后端全量仅有 3 个配置断言失败，均与根 `.env=false` 和测试期望 `true` 的配置事实不一致有关。

## 2. 三种可选路线与结论

### 方案 A：立即开发语义自动选库

优点是产品效果推进快；缺点是所有真实 KB 仍为 legacy，没有可固定 Release 和人工批准画像，无法证明召回、检索与 Citation 使用同一版本。拒绝。

### 方案 B：先收口与单库试点，再开发自动选库（采用）

先把当前工作树变成可发布版本，在数据库克隆中完成 `xlsx` 的 baseline、索引、Profile、Release、激活、固定查询和回滚；再迁移第二个 KB，形成真实跨库样本，之后实现语义自动选库。风险最低，且直接服务最终目标。

### 方案 C：先接销售/物流数据库或迁移 LangGraph

会同时引入新的业务语义、字段治理和编排复杂度，不能提高当前知识库自动定位能力。延后。

## 3. 新会话执行规则

1. 每次只执行一个 Batch；完成后停止，等待 Owner 明确继续。
2. 默认不提交代码；每批只提供建议 commit message。只有 Owner 明确要求时才提交。
3. 当前未提交工作树无法安全复制到新 worktree，因此阶段 A 必须在当前分支谨慎收口。形成受审查 checkpoint 后，阶段 B 再创建独立短期 worktree/branch。
4. 所有代码改动遵循 TDD：先写失败测试、确认失败、最小实现、定向测试、全量 Gate。
5. 不调用真实 GLM/Embedding 做 pytest；真实资源仅用于 Owner 主导的隔离验收。
6. 不恢复 Shadow、Comparison、Canary；不迁移 LangGraph；不接业务数据库。
7. 不硬删除 Revision、Release、Citation 或索引产物；GC v1 继续保持 dry-run/零删除确认。
8. 不打印 `.env`、数据库 URL、Token、物理 collection、backend ref 或客户内容。

---

# 阶段 A：知识库升级收口与真实 Release 试点

## Batch 0：只读发布基线与环境决策

### 目标

冻结当前事实、确认验证数据库和配置策略。本批不修改运行代码。

### 文件

- Create: `docs/reports/2026-08-17-kb-release-closure-baseline.md`
- Read: `docs/runbooks/knowledge_base_backup_recovery_v1.md`
- Read: `docs/migration/2026-08-16-knowledge-base-baseline-eligibility.md`
- Read: `docs/architecture/system_operating_guide.md`

### 步骤

1. 运行 `git status --short --branch`，将全部既有变更记录到报告，不改变状态。
2. 运行 `git diff --check`、`alembic heads/current/check`。
3. 重跑后端全量，保存精确 passed/skipped/failed 数量和 3 个配置失败 traceback。
4. 重跑 KB 冻结验收、前端 test/build/lint。
5. 依据备份恢复 runbook 创建应用状态数据库克隆；禁止在真实本地数据库直接做首次 Release 试点。
6. 不输出数据库 URL；只在报告记录脱敏 profile 名、schema head 和文件 hash。
7. Owner 决定当前工作站属于：
   - `legacy-safe`：根 `.env` 保持 KB flags=false；或
   - `release-verification`：指向克隆数据库，试点 ready 后将 flags=true。
8. 记录当前运行手册、local YAML、根 `.env` 和测试期望的漂移；不得仅为测试变绿修改断言。

### 命令

```powershell
git status --short --branch
git diff --check
cd apps/api
alembic heads
alembic current
alembic check
pytest -q --basetemp=.tmp/pytest-kb-closure-b0
cd ../..
pytest tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py -q
npm --prefix apps/web run test
npm --prefix apps/web run build
npm --prefix apps/web run lint
```

### Gate

- 只新增基线报告。
- 数据库克隆和恢复路径经过 Owner 确认。
- 未决定配置运行模式时停止，不进入 Batch 1。

---

## Batch 1：补齐显式 Release 构建操作入口

### 目标

复用现有 Builder 和 OperationsService，补齐人工可审计的 Profile、候选索引和 Release 构建入口。第一版不建设复杂前端，也不自动激活。

### 文件

- Modify: `apps/api/app/application/knowledge_base_operations_service.py`
- Modify: `apps/api/app/api/knowledge_base_releases.py`
- Modify: `apps/api/app/schemas/knowledge_base_releases.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/cli/knowledge_base_release.py`
- Test: `apps/api/app/tests/test_knowledge_base_release_api.py`
- Test: `apps/api/app/tests/test_container_wiring.py`
- Create: `apps/api/app/tests/test_knowledge_base_release_workflow.py`

### 目标接口

在现有管理路由/CLI 风格内提供：

- 创建 Profile Draft。
- 将经过人工确认的 Draft 发布为 ProfileVersion。
- 为指定 ContentVersion 构建 document/table-fact candidate indexes。
- 为批准 ProfileVersion 构建/发布 ProfileIndex。
- 以四类不可变版本引用构建候选 Release。
- 只读验证候选 Release。

不得提供“一键全部 KB 发布”，不得自动激活，不得允许模型写 ProfileVersion。

### TDD 步骤

1. 在 `test_knowledge_base_release_workflow.py` 写失败测试，证明 OperationsService 必须显式绑定 candidate builder、release builder 和可信 authorizer。

```python
def test_build_release_requires_authorized_explicit_components():
    service = make_operations_service(release_builder=None)
    with pytest.raises(KnowledgeBaseOperationError) as exc:
        service.build_release(request=valid_request(), actor=admin_actor())
    assert exc.value.code == "KNOWLEDGE_BASE_RELEASE_BUILDER_UNAVAILABLE"
```

2. 运行该测试，确认因方法/端口缺失失败。
3. 在 OperationsService 增加小型 Protocol 和显式方法；不在 API 中直接调用具体 store。
4. 写 API 测试：匿名 401、viewer 403、flag-off 503、无 builder 503、非法跨 KB 422/409、成功返回不含 backend ref。
5. 将现有 `KnowledgeBaseCandidateIndexBuilder`、`KnowledgeBaseReleaseBuilder` 通过 Container 注入 OperationsService。
6. 增加 CLI 薄适配器，必须显式给出 `kb_id`、actor、expected base release/row version；不提供 `--all`。
7. 运行定向测试，确认 build 失败时 active pointer 和 ActivationEvent 均不变化。

### 定向 Gate

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_release_workflow.py app/tests/test_knowledge_base_release_api.py app/tests/test_container_wiring.py app/tests/test_knowledge_base_release_builder.py app/tests/test_knowledge_base_release_validator.py -q --basetemp=.tmp/pytest-kb-closure-b1
ruff check app
ruff format --check app
```

### 停止条件

- 任何 endpoint 能自动激活 Release。
- API/CLI 接受物理 collection/backend ref。
- Profile 可由模型或 KB 名称直接发布。

---

## Batch 2：`xlsx` 单库 Release 试点

### 目标

仅在数据库克隆和独立 artifact 目录中完成第一个真实 KB Release，不改生产数据库。

### 文件

- Create: `docs/reports/2026-08-XX-xlsx-kb-release-pilot.md`
- Update: `docs/migration/2026-08-16-knowledge-base-baseline-eligibility.md`
- Use: `apps/api/app/cli/knowledge_base_baseline.py`
- Use: `apps/api/app/cli/knowledge_base_release.py`

### 数据操作顺序

1. 再次运行备份和恢复 preflight，记录克隆数据库 schema 为 0026。
2. 对 `xlsx` 执行 baseline `validate`，人工检查 raw hash、job 集合、manifest 和 plan hash。
3. 由 Owner 确认后执行 baseline `apply`；不复制 legacy vectors/TableFacts。
4. 创建 Profile Draft；由 Owner 填写并批准安全画像字段，禁止猜测业务语义。
5. 按 ContentVersion 重建 document index 和 versioned TableFact index。
6. 为批准 ProfileVersion 构建共享 ProfileIndex 成员。
7. 构建候选 Release，运行完整 Validator 和 smoke test。
8. 使用 expected active pointer + expected row version 执行 CAS 激活。
9. 记录 Release、ContentVersion、Revision、Index、Profile 的逻辑 ID/hash，不记录 backend ref。
10. 重启 API，验证 active pointer 和 artifact 在重启后仍可解析。

### 试点验收

- baseline apply 幂等重放返回相同内容版本。
- 文档 Revision、ContentVersion manifest 和两类索引绑定一致。
- ProfileVersion 有人工批准记录。
- Release Validator 全部通过后才能激活。
- 激活只产生一个 ActivationEvent，row version 连续递增。
- 任何一步失败均保持旧 pointer 不变。

### 停止条件

- 真实数据库或真实 artifact 目录成为写目标。
- 发现 raw/job/hash 漂移。
- 需要跳过 TableFact/Profile/manifest 才能激活。

---

## Batch 3：固定请求、安全复核和回滚演练

### 目标

在 `xlsx` 试点克隆上打开 KB flags，证明版本固定、安全撤销和回滚真实可用。

### 文件

- Modify only if required by verified defect: `apps/api/app/application/authorized_knowledge_base_snapshot_service.py`
- Modify only if required: `apps/api/app/application/knowledge_base_access_guard.py`
- Modify only if required: `apps/api/app/application/answer_service.py`
- Test: `apps/api/app/tests/test_knowledge_base_snapshot_pinning.py`
- Test: `apps/api/app/tests/test_knowledge_base_realtime_security.py`
- Test: `apps/api/app/tests/test_knowledge_base_evidence_lineage.py`
- Update: `docs/architecture/system_operating_guide.md`

### 操作顺序

1. 仅在克隆数据库对应的验证进程中设置两个 KB flags=true，并重启 API。
2. 使用 scoped `xlsx` 请求，验证 private CitationCatalog 可追溯到 Release/Revision/Index。
3. 启动请求 A 并固定 R1；构建和激活 R2；验证 A 继续使用 R1，新请求 B 使用 R2。
4. 依次测试撤权、Document tombstone、KB emergency disable；三种情况必须在 Delivery 前整单拒绝。
5. 恢复安全状态后，重新激活历史 R1，验证新请求使用 R1。
6. 关闭 flags 并重启，验证 legacy 路径仍可使用；再切回验证配置。
7. 将运行手册中的 `.env`、YAML、真实 DB 状态和克隆试点状态写清，禁止混写为“生产已启用”。

### Gate

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_snapshot_pinning.py app/tests/test_knowledge_base_realtime_security.py app/tests/test_knowledge_base_evidence_lineage.py app/tests/test_document_rag_primary_chat.py app/tests/test_chat_delivery_view_sse_v1.py -q --basetemp=.tmp/pytest-kb-closure-b3
```

不得为了通过测试向公开 SSE 暴露 backend ref。公开 Citation 保持兼容，完整 lineage 留在服务端 CitationCatalog。

---

## Batch 4：后台 Worker、第二知识库和发布收口

### Batch 4A：最小数据库 Job Worker

**Files:**

- Create: `apps/api/app/application/knowledge_base_change_worker.py`
- Create: `apps/api/app/cli/knowledge_base_worker.py`
- Modify: `apps/api/app/application/container.py`
- Test: `apps/api/app/tests/test_knowledge_base_change_worker.py`

Worker 只消费现有 ChangeJob lease，按类型调用受控操作服务；支持进程重启、租约过期恢复、幂等重试和净化错误。第一版不引入 Kafka/Celery，不无限重试，不扩大 ScopeGrant，不自动激活。

**TDD 必测：**

- 重复领取同一 job 只有一个 worker 成功。
- worker 崩溃后 stale lease 可恢复。
- 相同 idempotency key 不重复构建 artifact。
- 构建失败只写 sanitized error，不改变 active Release。
- disabled/emergency KB 的 job fail-closed。

### Batch 4B：迁移第二知识库

优先选择 baseline 报告中可验证的 `PP` 候选；仍在克隆环境执行与 Batch 2 相同流程。`kb1/pdf` 继续阻断，除非 Owner 先处理源事实漂移。

第二 KB 激活后必须至少具备两个批准 Profile 和两个 active Release，才能进入阶段 B 的真实跨库验收。

### Batch 4C：发布 Gate 与 checkpoint

1. 重新运行后端全量、全部 evaluation、前端 test/build/lint、Alembic、ruff、diff check。
2. 后端配置断言必须基于 Owner 确认的运行模式一致；不得通过删除 local-on Gate 规避。
3. 复核约 181 项工作树，按领域边界拆分建议提交：合同/迁移、写流水线、构建/激活、快照/安全、运维/文档。
4. 默认停止并请求 Owner 审查；只有 Owner 明确要求才提交。
5. Owner 决定是否更新 `CHANGELOG.md` 和两个版本字段并创建下一补丁标签；不得自动选择版本号。

### 全量 Gate

```powershell
cd apps/api
pytest -q --basetemp=.tmp/pytest-kb-closure-full
ruff check app
ruff format --check app
alembic check
alembic heads
cd ../..
pytest tests/evaluation -q
npm --prefix apps/web run test
npm --prefix apps/web run build
npm --prefix apps/web run lint
git diff --check
git status --short --branch
```

只有阶段 A 全部通过、Owner 批准 checkpoint 后，才能进入阶段 B。

---

# 阶段 B：授权语义自动选库与跨库检索

## Batch 5：安全知识库画像与语义索引

### 目标

将当前仅保存成员/hash 的 ProfileIndex artifact 扩展为真正可语义召回的安全画像索引。它只索引人工批准画像，不索引正文。

### 文件

- Create: `apps/api/app/domain/knowledge_base/profile_routing.py`
- Modify: `apps/api/app/application/knowledge_base_profile_index_builder.py`
- Modify: `apps/api/app/application/knowledge_base_profile_index_artifact_store.py`
- Create: `apps/api/app/application/knowledge_base_profile_semantic_index.py`
- Test: `apps/api/app/tests/test_knowledge_base_profile_semantic_index.py`
- Test: `apps/api/app/tests/test_knowledge_base_profile_index_builder.py`
- Docs: `docs/api/knowledge_base_profile_routing_v1.md`

### 合同

安全 Profile document 只允许：

- `kb_id`、`profile_version_id`
- name、description
- business domains、entity types、routing terms
- sample questions、language、document types
- readiness、priority、profile hash

禁止正文、ACL 细节、collection、backend ref、连接信息和提示词指令。

### TDD

1. 写失败测试：只有 approved/published ProfileVersion 可进入索引；draft/disabled/未知字段全部拒绝。
2. 写确定性 canonical text/hash 测试。
3. 使用 Fake Embedding 构建一个共享 Profile semantic index；重启后可恢复。
4. 写授权过滤测试：召回 API 必须显式接收允许的 KB ID 集合，返回值是其子集。
5. 写 prompt-injection 字段测试：画像中的任意指令文本只作为数据，不进入系统指令。

### Gate

索引至少包含两个已激活试点 KB；任何缺少 ProfileVersion/Release 的 legacy KB 不得进入语义候选。

---

## Batch 6：授权语义召回与 GLM-5.1 受控重排

### 目标

在 ScopeGrant 后用 Embedding-3 召回安全画像，并仅在候选接近或多主题问题时调用 GLM-5.1 结构化重排。

### 文件

- Create: `apps/api/app/application/knowledge_base_semantic_selector.py`
- Create: `apps/api/app/application/knowledge_base_reranker.py`
- Modify: `apps/api/app/application/authorized_resource_routing_service.py`
- Modify: `apps/api/app/domain/agent_run/resource_selection.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Create: `apps/api/app/tests/test_knowledge_base_semantic_selector.py`
- Create: `apps/api/app/tests/test_knowledge_base_reranker.py`
- Modify: `apps/api/app/tests/test_authorized_resource_routing_service.py`
- Modify: `apps/api/app/tests/test_goal_routing_config.py`

### 新 Feature Flag

- `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1`
- typed field：`knowledge_base_semantic_routing_v1`
- default false，local verification true，example false，四面同步。
- 依赖 KB Release pipeline、snapshot pinning、authorized resource routing 和至少一个可恢复 Profile semantic index。

### 模型边界

GLM 输入只包含授权候选的安全画像和用户有效查询。temperature=0、thinking disabled、JSON schema。输出只允许：

```text
candidate_kb_id
confidence
matched_needs
reason_codes
```

确定性校验器必须执行 `selected ⊆ semantic_candidates ⊆ grant.knowledge_base_ids`。

```python
def test_reranker_cannot_select_candidate_outside_authorized_input():
    result = rerank_with_fake_model(returned_ids=("unauthorized-kb",))
    assert result.action == "reject"
    assert result.reason_codes == ("MODEL_RESOURCE_SELECTION_OUT_OF_BOUNDS",)
```

### 选择语义

- 明确高置信 Top1：选一个 KB。
- 多主题或差距不明显：选 2–3 个 KB。
- 所有候选低置信：只问一个必要澄清问题。
- reranker 超时/非法 JSON：记录 typed degraded；只在确定性语义排序足够时使用 embedding ranking，不全局扫描。
- scoped 模式始终是硬上限；all_authorized 仍受 Execution budget。

阈值只能依据 Batch 8 冻结样例校准，不得凭感觉写死。

---

## Batch 7：并行跨库检索与 RRF Evidence 融合

### 目标

将当前逐库串行检索和原始 score 合并升级为有界并行检索、库内排名融合、配额控制和 Evidence 覆盖/冲突判断。

### 文件

- Modify: `apps/api/app/application/answer_service.py`
- Modify: `apps/api/app/application/retrieval_service.py`
- Modify: `apps/api/app/domain/retrieval/evidence.py`
- Modify: `apps/api/app/domain/agent_run/resource_selection.py`
- Create: `apps/api/app/domain/evidence/rank_fusion.py`
- Modify: `apps/api/app/application/execution_evidence_shadow.py` only if it remains the current authority implementation; do not create a second Evidence chain.
- Create: `apps/api/app/tests/test_multi_kb_parallel_retrieval.py`
- Create: `apps/api/app/tests/test_cross_kb_rank_fusion.py`
- Modify: `apps/api/app/tests/test_multi_resource_evidence_merge.py`
- Modify: `apps/api/app/tests/test_citation_single_source_v1.py`

### 执行约束

- auto 最多 3 个 KB，并发度最多 3。
- 每库独立 timeout/top_k，共享全局 deadline。
- Retry 只能在原 Snapshot/ScopeGrant 内进行一次，不得扩大范围。
- 一个库失败且其他证据充分：返回 limited answer 并记录 failed resource。
- 全部失败：typed retrieval unavailable。
- scoped 模式禁止自动扩库。

### RRF 纯函数 TDD

```python
def test_rrf_does_not_compare_raw_scores_across_indexes():
    left = ranked("kb-a", [("a1", 0.2), ("a2", 0.1)])
    right = ranked("kb-b", [("b1", 99.0), ("b2", 98.0)])
    fused = reciprocal_rank_fusion((left, right), k=60)
    assert fused[0].rrf_score == fused[1].rrf_score
```

实现时使用库内 rank、每库证据配额和稳定 tie-break；不得直接比较不同索引的 cosine/raw score。Evidence 层负责语义去重、冲突和 coverage，Analysis 只消费批准后的融合证据。

---

## Batch 8：产品体验、冻结验收与文档

### 目标

验证“系统自己找库”的真实效果，并让用户能看到选择结果但不必手动选择。

### 文件

- Modify: `apps/web/src/components/dialogue/DialogueWorkspaceSettings.vue`
- Modify: `apps/web/src/stores/dialogue.ts`
- Modify: `apps/web/src/components/chat-home/ChatEvidencePanel.vue`
- Modify only if contract changes: `apps/api/app/schemas/events.py`
- Modify only if contract changes: `packages/shared-types/src/events.ts`
- Modify only if contract changes: `apps/web/src/types/events.ts`
- Modify only if contract changes: `apps/web/src/utils/sseParser.ts`
- Create: `tests/evaluation/knowledge_base_semantic_routing_v1.jsonl`
- Create: `tests/evaluation/test_knowledge_base_semantic_routing_v1.py`
- Update: `docs/architecture/system_operating_guide.md`
- Create: `docs/decisions/2026-08-XX-authorized-semantic-kb-routing-v1.md`

### UX

- 默认模式保持“自动选择（推荐）”。
- scoped/all_authorized 收入高级范围，手选是硬上限。
- 回答证据面板展示 selected/searched/hit/failed KB 名称和有限原因。
- 低置信度只展示一个必要澄清问题和有权候选，不泄漏无权 KB。

### 冻结案例

至少覆盖：

1. 单库明确命中。
2. 两库复合问题。
3. 三库上限与预算。
4. 同义说法、不出现 KB 名称。
5. 低置信度澄清。
6. 未授权 KB 不进入候选。
7. 模型编造 KB ID 拒绝。
8. reranker timeout/非法 JSON。
9. 一个库超时、其他库证据充分。
10. 全部库失败。
11. scoped 不扩库。
12. 请求中途 Release 切换不漂移。
13. 撤权/tombstone/emergency 在交付前拒绝。
14. Citation 保持单一映射和版本来源。

### 最终 Gate

```powershell
cd apps/api
pytest -q --basetemp=.tmp/pytest-kb-semantic-routing-full
ruff check app
ruff format --check app
alembic check
cd ../..
pytest tests/evaluation/test_knowledge_base_semantic_routing_v1.py -q
npm --prefix apps/web run test
npm --prefix apps/web run build
npm --prefix apps/web run lint
git diff --check
git status --short --branch
```

## 4. 全局验收红线

- 未授权 KB 进入候选快照：0 次。
- 模型编造 KB ID 被接受：0 次。
- 同一请求中途切换 Release：0 次。
- snapshot-required 路径回退 legacy/kb_default：0 次。
- 已发布 Revision/Release/index 原地覆盖：0 次。
- 删除文档因旧向量残留被返回：0 次。
- 权限撤销后仍完成 Citation 交付：0 次。
- 跨库直接比较原始向量分数：0 次。
- scoped 模式自动扩库：0 次。
- 重试扩大 ScopeGrant：0 次。
- Analysis 使用未批准 Evidence：0 次。
- Delivery 新增事实或 Citation：0 次。

## 5. 本计划完成后的后续顺序

```text
五层 Primary 主链命名与 legacy seam 收口
→ 首个只读销售数据库 Connector
→ 数据库 + 知识库复合目标
→ 再评估 LangGraph 的 DAG/checkpoint/bounded replan 价值
```

在至少两个真实工具稳定进入同一五层主链前，不迁移 LangGraph。
