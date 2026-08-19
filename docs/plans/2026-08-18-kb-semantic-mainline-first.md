# Knowledge Base Semantic Mainline-First Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 先完成授权范围内的知识库语义自动选库、Top 1–3 跨库检索、RRF/Evidence 融合和基础产品接线；发布演练、回滚、Shadow、旁路兼容和强韧性验证统一延期。

**Architecture:** 继续复用现有 `ScopeGrant -> AuthorizedResourceRoutingService -> AnswerService -> RetrievalService -> Evidence -> Analysis` 主链。语义选库只能处理人工批准的安全 Profile，并且必须发生在授权 KB 集合形成之后；跨库检索只消费选中 KB 的固定逻辑引用，不创建第二条编排链，也不允许模型扩大授权范围。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、现有 VectorStore/Embedding 接口、GLM 结构化输出接口、Vue 3/TypeScript、pytest、ruff、vitest。

---

## 1. 计划效力与当前状态

- 本计划自 2026-08-18 起覆盖 `docs/plans/2026-08-17-kb-cutover-semantic-auto-routing.md` 的原 Batch 3–8 执行顺序。
- 原计划 Batch 0–2 保留为历史事实：发布基线、显式构建入口和隔离 `xlsx` Release 试点已经完成。
- 下一批从本计划 **Batch 3** 开始，不再执行原 Batch 3 的 R1/R2 请求中切换、撤权/墓碑/应急、回滚和 flag-off 演练。
- 默认不提交代码；只有 Owner 明确要求时才提交。禁止 `stash`、`reset`、`checkout`、`clean` 或覆盖现有未提交工作。
- 当前功能开发不修改默认数据库、不迁移第二个真实 KB、不打开生产 Feature Flag、不调用真实客户内容做测试。

## 2. “主功能开发完成”的定义

满足以下四项即可结束本轮功能开发：

1. 已批准的 KB Profile 能建立语义索引，索引内容不包含正文、ACL、物理 collection 或 backend ref。
2. `AuthorizedResourceRoutingService` 能在 `ScopeGrant` 允许的 KB 子集内自动选择 Top 1–3 个 KB；显式 scoped 请求仍是硬上限。
3. 选中 KB 能按请求绑定的逻辑版本并行检索，使用库内 rank 做 RRF，形成一个 Evidence 集合和一个 Citation 映射。
4. 主聊天链和基础 UI 能展示自动选择/搜索/命中的 KB；不开启 Shadow、Comparison、Canary 或第二条旁路链。

这一定义表示“功能代码可用”，不表示“已经生产切流”或“运维韧性已经验收”。

## 3. 本轮明确延期的工作

以下内容移入功能完成后的独立加固计划，不作为 Batch 3–6 的阻塞项：

- R1 请求中激活 R2、请求固定跨切换演练。
- Release rollback、flag-off 回切和 legacy 旁路演练。
- 权限撤销、Document tombstone、KB emergency disable 的故障注入演练。
- Shadow、Comparison、Canary、双写、暗流量和旁路对比。
- Job Worker 崩溃恢复、租约恢复、灾备恢复、GC 物理删除。
- 第二个真实 KB 的迁移、真实多库流量切换、真实 GLM/Embedding 验收。
- 全量冻结样例、压力/负载测试、完整后端/前端回归和生产发布 Gate。

延期不等于删除安全边界。RBAC、ScopeGrant 子集约束、固定逻辑版本、Evidence 成员校验、Citation 单一来源和物理引用不外泄仍属于主功能合同，必须保留最小单元/合同测试。

---

## Batch 3：安全 Profile 语义索引

### 目标

把当前只保存成员/hash 的 ProfileIndex 扩展为真正可语义召回的安全画像索引。只索引人工批准 Profile 的安全字段，不索引知识库正文。

### 文件

- Create: `apps/api/app/domain/knowledge_base/profile_routing.py`
- Modify: `apps/api/app/application/knowledge_base_profile_index_builder.py`
- Modify: `apps/api/app/application/knowledge_base_profile_index_artifact_store.py`
- Create: `apps/api/app/application/knowledge_base_profile_semantic_index.py`
- Create: `apps/api/app/tests/test_knowledge_base_profile_semantic_index.py`
- Modify: `apps/api/app/tests/test_knowledge_base_profile_index_builder.py`
- Create: `docs/api/knowledge_base_profile_routing_v1.md`

### 合同

画像语义文档只允许以下逻辑字段：

- `kb_id`、`profile_version_id`、`profile_hash`
- `name`、`description`、`routing_terms`、`business_domains`、`entity_types`

禁止正文、ACL 细节、prompt 指令、collection、backend ref、数据库 URL 和凭证。

本批不新增 sample questions、language、document types、readiness 或 priority。它们尚无已批准的数据权威；如以后需要，必须先由 Owner 冻结字段语义和迁移合同。

现有 `KnowledgeBaseProfileIndexBuilder -> ProfileIndexArtifactPublisher` 是唯一发布权威。Builder 已持有完整 approved `KnowledgeBaseProfileVersion`，由它生成 canonical text、embedding 和不可变 artifact；新的 semantic index 只负责按逻辑 `profile_index_version_id` 重开和搜索，不建立第二套 publish 路径。

建议最小协议：

```python
class KnowledgeBaseProfileSemanticIndex(Protocol):
    def search(
        self,
        *,
        profile_index_version_id: str,
        query: str,
        allowed_kb_ids: tuple[str, ...],
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]: ...
```

### TDD 步骤

1. 在 `test_knowledge_base_profile_semantic_index.py` 先写失败测试：draft、disabled、未知字段和正文载荷全部拒绝。
2. 运行测试，确认因合同/实现不存在而失败。
3. 实现确定性的 canonical profile text/hash；把疑似指令文本当普通数据，不拼入系统提示词。
4. 使用 Fake Embedding 让现有 Builder 发布两个 approved Profile，再按 `profile_index_version_id + allowed_kb_ids` 做搜索。
5. 增加 artifact descriptor 重开测试，证明 search 不依赖进程内临时成员。
6. 增加结果子集测试：返回 KB 必须满足 `result.kb_ids <= allowed_kb_ids`。
7. 更新 Profile routing API 文档；不增加公开物理字段。

### 最小开发检查

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_profile_semantic_index.py app/tests/test_knowledge_base_profile_index_builder.py app/tests/test_knowledge_base_profile_index_artifact_store.py -q --basetemp=.tmp/pytest-kb-main-b3
ruff check app/domain/knowledge_base/profile_routing.py app/application/knowledge_base_profile_semantic_index.py app/application/knowledge_base_profile_index_builder.py app/application/knowledge_base_profile_index_artifact_store.py
```

完成后停止，不做真实模型调用、真实第二 KB 导入或发布演练。

---

## Batch 4：授权语义自动选库与受控重排

### 目标

在 `ScopeGrant` 形成之后，对允许的 Profile 子集做语义召回；存在多个候选时用结构化 GLM 接口重排。开启后直接进入现有主链，不建设 Shadow/Comparison/Canary 分支。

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
- Modify: `apps/api/app/tests/test_authorized_resource_selector_v1.py`
- Create: `apps/api/app/tests/test_knowledge_base_semantic_routing_config.py`
- Modify only if selection projection changes: `apps/api/app/tests/test_resource_selection_sse_contract.py`
- Modify only if selector contract version changes: `docs/api/resource_selection_plan_v1.md`

### Feature Flag

- 环境变量：`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1`
- typed 字段：`knowledge_base_semantic_routing_v1`
- 默认和 example 为 `false`。
- 根 `.env` 在至少两个真实 KB 具备 active Release/Profile 前保持 `false`，避免把当前单库试点误写成生产启用。
- enabled 时必须依赖 Release pipeline、snapshot pinning、authorized resource routing 和可恢复 Profile semantic index；依赖缺失直接返回 typed unavailable，不扫描全局 KB。

### 选择语义

- semantic flag-on 时，`auto` 从授权候选中选 Top 1–3；`all_authorized` 表示从全部授权候选中选 Top 1–3，不等于检索全部授权 KB。
- `scoped` 只在调用者指定集合中选 Top 1–3，绝不扩大范围。
- 本轮不凭经验硬编码高/低置信阈值。零候选返回 typed no-candidate；单候选直接选择；多候选统一进入结构化 reranker。
- reranker 输入只有授权候选的安全画像和当前有效 query；输出只允许 KB ID、confidence、matched needs、reason codes。
- 模型输出若包含候选集外 KB，整次选择拒绝，不接受“部分合法”结果。
- 候选 Snapshot KB 必须绑定同一个 ready `profile_index_version_id`；混合版本返回 typed unavailable，不猜全局 active ProfileIndex。
- semantic selector/reranker 只产出有序候选；现有 `AuthorizedResourceSelector` 继续生成并校验唯一 `ResourceSelectionPlan`。若选择算法合同升版，必须同步 `selector_version`、API 文档和合同测试，不能把新算法伪装成旧 v1 lexical selector。

### TDD 步骤

1. 写失败测试：selector 只收到授权 KB IDs，不能调用全局 list。
2. 实现 embedding 排序与稳定 tie-break，返回 Top 1–3 逻辑 KB IDs。
3. 写失败测试：Fake GLM 返回未授权 KB 时得到 `MODEL_RESOURCE_SELECTION_OUT_OF_BOUNDS`。
4. 实现 provider-neutral reranker Protocol 和严格 JSON/Pydantic 校验；pytest 只用 Fake，不调用真实模型。
5. 把有序候选交给现有 `AuthorizedResourceSelector`，再由 `AuthorizedResourceRoutingService` 绑定 ResourceDescriptor/SnapshotRef；不把物理引用放入选择 DTO。
6. 完成配置四面同步和 default-off 测试；不新增 shadow score、comparison row 或暗流量日志。

### 最小开发检查

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_semantic_selector.py app/tests/test_knowledge_base_reranker.py app/tests/test_authorized_resource_routing_service.py app/tests/test_authorized_resource_selector_v1.py app/tests/test_knowledge_base_semantic_routing_config.py -q --basetemp=.tmp/pytest-kb-main-b4
ruff check app/application/knowledge_base_semantic_selector.py app/application/knowledge_base_reranker.py app/application/authorized_resource_routing_service.py app/domain/agent_run/resource_selection.py app/core/config.py
```

完成后停止，不打开真实运行环境的语义选库开关。

---

## Batch 5：并行跨库检索与 RRF Evidence 融合

### 目标

把选中的 1–3 个 KB 放入同一主请求执行：每库独立检索、按库内 rank 做 RRF，最终只产生一个 Evidence 集合和一个 Citation 映射。

### 文件

- Modify: `apps/api/app/application/answer_service.py`
- Modify: `apps/api/app/application/retrieval_service.py`
- Modify: `apps/api/app/domain/retrieval/evidence.py`
- Modify: `apps/api/app/domain/agent_run/resource_selection.py`
- Create: `apps/api/app/domain/evidence/rank_fusion.py`
- Create: `apps/api/app/tests/test_multi_kb_parallel_retrieval.py`
- Create: `apps/api/app/tests/test_cross_kb_rank_fusion.py`
- Modify: `apps/api/app/tests/test_multi_resource_evidence_merge.py`
- Modify: `apps/api/app/tests/test_citation_single_source_v1.py`

### 主链约束

- 最大 3 个 KB、并发度最大 3。
- 每个 KB 只消费路由阶段已经绑定的逻辑 Snapshot/Release 引用；不在检索时重新解析 active index。
- RRF 只比较每库 rank，不直接比较不同索引的 raw/cosine score。
- Evidence 去重必须把 KB、Release、document/revision、source kind 和 chunk/fact identity 纳入 key。
- Citation 继续来自 Evidence 的单一映射；前端不再做第二次 citation 拼装。
- 不新建 `shadow retrieval` 或平行 Evidence 管线。
- 固定 Snapshot 路径任一 KB 的授权、版本、artifact 或检索失败均整单 fail-closed；本轮不引入“部分成功”降级，避免吞掉安全失败。

### TDD 步骤

1. 写纯函数失败测试，固定 RRF 公式、稳定 tie-break 和每库证据配额。
2. 实现 `reciprocal_rank_fusion()`，输入为按 KB 分组的 rank 列表。
3. 写 3 个 Fake KB 并发测试，证明最大并发数和输出顺序稳定；全局 deadline/超时矩阵延期。
4. 把 `AnswerService` 逐库串行循环改为有界并发，但保持 scoped 模式和 SnapshotRef 一一对应。
5. 把融合结果送入现有 Evidence 去重/冲突/coverage 流程；不修改 Analysis 层事实生成规则。
6. 增加一个最小安全失败语义：任一选中 KB 失败时不返回其他 KB 的部分答案；不在本批做超时矩阵或故障注入演练。

### 最小开发检查

```powershell
cd apps/api
pytest app/tests/test_multi_kb_parallel_retrieval.py app/tests/test_cross_kb_rank_fusion.py app/tests/test_multi_resource_evidence_merge.py app/tests/test_citation_single_source_v1.py app/tests/test_knowledge_base_snapshot_pinning.py app/tests/test_knowledge_base_evidence_lineage.py -q --basetemp=.tmp/pytest-kb-main-b5
ruff check app/application/answer_service.py app/application/retrieval_service.py app/domain/retrieval/evidence.py app/domain/evidence/rank_fusion.py
```

完成后停止，不迁移第二个真实 KB，也不做压力测试。

---

## Batch 6：主聊天链与基础产品接线

### 目标

让现有聊天入口直接使用自动选库和跨库融合结果，并在基础 UI 中展示 selected/searched/hit KB。使用两个合成 Release/Profile fixture 完成开发态贯通，不做生产切流。

### 文件

- Modify only if a verified gap remains: `apps/api/app/application/chat_service.py`
- Modify only if a verified gap remains: `apps/api/app/application/container.py`
- Modify: `apps/api/app/schemas/events.py` only if the public event contract changes
- Modify: `packages/shared-types/src/events.ts` only if the public event contract changes
- Modify: `apps/web/src/types/events.ts` only if the public event contract changes
- Modify: `apps/web/src/utils/sseParser.ts` only if the public event contract changes
- Modify only if a verified gap remains: `apps/web/src/components/dialogue/DialogueWorkspaceSettings.vue`
- Modify only if a verified gap remains: `apps/web/src/stores/dialogue.ts`
- Modify only if a verified gap remains: `apps/web/src/components/chat-home/ChatEvidencePanel.vue`
- Create: `apps/api/app/tests/test_knowledge_base_semantic_mainline.py`
- Verify existing coverage; modify only if required: `apps/web/src/components/chat-home/ChatEvidencePanel.test.ts`
- Modify only if required: `apps/web/src/components/dialogue/DialogueWorkspaceSettings.test.ts`
- Modify only if required: `apps/web/src/utils/sseParser.test.ts`
- Update: `docs/architecture/system_operating_guide.md`
- Create: `docs/decisions/2026-08-18-authorized-semantic-kb-routing-v1.md`

### 实现步骤

1. 用两个合成 approved Profile/Release fixture 写主链失败测试：自然语言 query 自动选中 1–2 个 KB 并进入跨库检索。
2. 在 Container 完成 selector、reranker、parallel retrieval 的单一依赖注入；enabled 路径不落回新的旁路实现。
3. 优先复用现有 ResourceSelectionTrace 和 Citation 合同；若确有缺口才修改公开事件，并严格同步事件五面和解析测试。
4. UI 默认显示“自动选择”，高级范围继续保留 scoped/all-authorized；展示 selected/searched/hit 名称和有限原因，不展示未授权候选。
5. 更新 ADR 和 operating guide，明确当前状态为“功能实现、默认关闭、未生产切流”。
6. 只跑主链和相关前端组件测试；不跑回滚、Shadow、Canary、灾备、冻结评测或全量压力测试。

### 最小开发检查

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_semantic_mainline.py app/tests/test_authorized_resource_routing_service.py app/tests/test_resource_selection_sse_contract.py app/tests/test_multi_kb_parallel_retrieval.py app/tests/test_citation_single_source_v1.py -q --basetemp=.tmp/pytest-kb-main-b6
cd ../..
npm --prefix apps/web run test -- src/components/dialogue/DialogueWorkspaceSettings.test.ts src/components/chat-home/ChatEvidencePanel.test.ts src/utils/sseParser.test.ts
git diff --check
```

### 功能开发完成条件

- 合成双库请求能自动选择授权 KB 并完成跨库 Evidence/Citation 输出。
- scoped 请求不会自动扩库。
- 未授权 KB 不会进入 Profile 候选、检索输入或公开结果。
- 不暴露 backend ref、collection、数据库 URL、token 或客户正文。
- Feature Flag 保持默认关闭；真实切流与运营验收进入后续独立计划。

### 2026-08-18 实际落地记录

- 新增合成三画像/双授权 Release/Snapshot 主链测试；第三个未授权画像实际存在于共享语义 artifact，
  但不进入重排输入、检索调用或公开 ResourceSelectionTrace/Citation。
- Red 阶段发现 `scoped` 在 Grant 宽于显式请求时会扩库；修复后显式请求与活动授权目录的交集同时
  约束语义 recall 和唯一 `AuthorizedResourceSelector`，双库 auto 与单库 scoped 均转绿。
- Container、ChatService、ResourceSelectionTrace、canonical Citation、SSE 解析与 Vue selected/
  searched/hit 展示已经具备所需接线，因此 Batch 6 没有修改公开事件五面或前端实现，没有建立旁路。
- ADR 与 operating guide 已更新；开关仍默认关闭，未连接真实模型、真实第二 KB 或生产流量。

---

## 4. 功能完成后的延期清单

功能开发完成后，Owner 再决定是否开启以下独立计划；它们不应反向阻塞 Batch 3–6：

1. 第二个真实 KB 的 baseline/Profile/Release 迁移。
2. 真实 Embedding/GLM 效果校准和语义阈值冻结。
3. R1/R2 请求固定、rollback、flag-off/legacy 回切演练。
4. 撤权、墓碑、emergency、超时、部分失败和重试的故障注入。
5. Shadow/Comparison/Canary、暗流量和发布观测。
6. Job Worker、崩溃恢复、灾备、GC 和生产保留策略。
7. 全量 backend/frontend/evaluation、负载测试和生产发布 Gate。

## 5. 执行纪律

- 每次只执行一个 Batch，完成后停止并报告改动、最小测试和剩余缺口。
- 代码改动仍执行 Red -> Green 的最小 TDD；“不做验收演练”不等于允许无测试实现。
- 不恢复 Shadow、Comparison、Canary，不创建新旁路链，不借 Feature Flag 绕过鉴权或 Evidence 校验。
- 不提交、stash、reset、checkout、clean；不修改默认数据库或真实 artifact。
- 不打印 `.env`、数据库 URL、token、物理 collection、backend ref 或客户内容。
