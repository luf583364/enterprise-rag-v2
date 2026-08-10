# LangGraph-ready Runtime Foundation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 为唯一五层主链增加框架中立的 `AgentRunStateV2`、受治理的请求级 Artifact Resolver，以及可由当前服务编排器或未来 LangGraph 适配器共同实现的宏编排端口。

**Architecture:** 领域层只保存 ref/hash/lifecycle/next_action，不导入 LangGraph。Application 层提供 Artifact Resolver 与五层节点/运行时协议，并用一个确定性服务运行时验证这些协议可执行。现有文档 Primary、SSE、数据库和混合链路本批不切换；下一批再让真实文档检索经 `ExecutionPlan + PlanExecutor` 进入该边界。

**Tech Stack:** Python 3.11+、Pydantic v2、typing Protocol、pytest；本批不新增 LangGraph 运行时依赖。

---

### Task 1: 冻结 AgentRunStateV2 合同

**Files:**
- Create: `apps/api/app/domain/agent_run/state_v2.py`
- Create: `apps/api/app/tests/test_agent_run_state_contract_v2.py`
- Create: `docs/api/agent_run_state_v2.md`

**Step 1: Write the failing tests**

- 覆盖五层状态只含安全引用，不含 Query、rows、Evidence 正文、Prompt、SQL 或凭据。
- 覆盖 `created -> routing -> route_ready -> Execution -> Evidence -> Analysis -> Delivery -> persist -> emit -> completed` 合法迁移。
- 覆盖非法跨层、终态回退、预算扩大、Scope/Artifact ref 覆写、旧 revision、幂等键碰撞全部拒绝。
- 覆盖一次 bounded delta 允许执行批次追加、ExecutionPlan/Evidence Bundle 单调升版，但不允许扩大授权范围。

**Step 2: Run tests and confirm failure**

Run:

```powershell
pytest apps/api/app/tests/test_agent_run_state_contract_v2.py -q
```

Expected: FAIL because `state_v2` does not exist.

**Step 3: Implement the minimal contract**

- 新建 `AgentRunStateV2`、`AgentRunStatePatchV2`、`AgentRunNextActionV2`、`SafeRunErrorV2` 和 `apply_state_patch_v2`。
- 复用 v1 的 `ArtifactRef`、`RequestRef`、`ScopeGrantRef`、`RuntimeRef` 与预算类型。
- 每次 patch 都绑定 `expected_revision`、`idempotency_key`、`source_node` 与有时区时间。
- 只允许相邻阶段迁移；terminal 状态不可继续修改。

**Step 4: Run tests and confirm pass**

Run:

```powershell
pytest apps/api/app/tests/test_agent_run_state_contract_v1.py apps/api/app/tests/test_agent_run_state_contract_v2.py -q
```

Expected: PASS; v1 compatibility remains intact.

### Task 2: 增加受治理的请求级 Artifact Resolver

**Files:**
- Create: `apps/api/app/application/artifact_resolver.py`
- Create: `apps/api/app/tests/test_request_scoped_artifact_resolver.py`

**Step 1: Write the failing tests**

- 同 request/actor/agent_run/runtime/ScopeGrant 可按精确 ref/hash/type 解析。
- 跨 actor、跨 request、跨 run、跨 runtime、过期 ScopeGrant 全部 fail closed。
- 同一 artifact identity 的不同 hash/type 拒绝；重复存入相同不可变对象幂等。
- `release(agent_run_id)` 后内容不可再解析。
- 每 run 与全局容量均有上限，避免形成无界第二存储。

**Step 2: Run tests and confirm failure**

Run:

```powershell
pytest apps/api/app/tests/test_request_scoped_artifact_resolver.py -q
```

Expected: FAIL because the resolver does not exist.

**Step 3: Implement the minimal resolver**

- 定义 `ArtifactResolver` Protocol、`ArtifactAccessContext` 与显式 `ModelArtifactCodec`。
- 实现线程安全的 `RequestScopedArtifactResolver`；只做进程内、请求级暂存，不写日志、不写普通 checkpoint。
- 每次解析重新计算领域 Artifact ref，校验请求身份、授权快照、运行时版本、TTL 和目标模型类型。
- 明确该实现不支持跨进程 durable resume；未来持久化实现必须替换同一 Protocol。

**Step 4: Run tests and confirm pass**

Run:

```powershell
pytest apps/api/app/tests/test_request_scoped_artifact_resolver.py -q
```

Expected: PASS.

### Task 3: 增加五层宏编排端口和当前服务参考运行时

**Files:**
- Create: `apps/api/app/application/five_layer_runtime.py`
- Create: `apps/api/app/application/current_five_layer_runtime.py`
- Create: `apps/api/app/tests/test_five_layer_runtime.py`

**Step 1: Write the failing tests**

- 使用相邻层 fake 验证节点顺序固定为 Query Routing、Execution、Evidence、Analysis、Delivery、Persist、Emit。
- 相同领域 patch 在当前运行时中幂等；最大 transition 数受限。
- resume 时 ScopeGrant 过期即拒绝，不执行后续数据或副作用节点。
- Execution 节点只占一个宏节点；内部 DAG 继续由 `PlanExecutor` 所有，避免双重调度。
- 领域与端口源码不出现 `langgraph`/`langchain` 导入。

**Step 2: Run tests and confirm failure**

Run:

```powershell
pytest apps/api/app/tests/test_five_layer_runtime.py -q
```

Expected: FAIL because the runtime port does not exist.

**Step 3: Implement the minimal runtime**

- 定义 `FiveLayerNode`、`FiveLayerRuntime`、`FiveLayerRunOptions`。
- 当前参考实现按 `next_action` 调度显式节点，并只接受 `AgentRunStatePatchV2`。
- 不在运行时保存业务 payload；节点通过 Artifact Resolver 解析完整对象。
- Persist/Emit 是显式、幂等的受控副作用节点。

**Step 4: Run tests and confirm pass**

Run:

```powershell
pytest apps/api/app/tests/test_five_layer_runtime.py -q
```

Expected: PASS.

### Task 4: 记录架构决策和迁移边界

**Files:**
- Create: `docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/migration/2026-07-31-langgraph-ready-runtime-foundation-handoff.md`

**Step 1: Document the decision**

- 采用“领域合同 + Artifact Resolver + Runtime Adapter”，拒绝把 `StateGraph`、`Command`、checkpointer DTO 放入领域层。
- LangGraph 只拥有五层宏编排、bounded replan 和 pause/resume；`PlanExecutor` 继续拥有 Execution 内部 DAG。
- 普通 checkpoint 只保存 `AgentRunStateV2`；完整 payload 留在受治理 Artifact Store。
- 本批不接在线流量，因此不新增 `FF_V2_*`。首次真实接线必须新增默认关闭的完整配置镜像和 rollback 测试。

**Step 2: Update the operating guide**

- 标记当前文档 Primary 仍是过渡桥。
- 标记本批端口/状态为已实现、LangGraph adapter 和 durable Artifact Store 为未接线。

### Task 5: Run gates and review the dirty worktree safely

**Files:**
- Review only: all files changed by Tasks 1-4

**Step 1: Run focused lint/tests**

```powershell
ruff check apps/api/app/domain/agent_run/state_v2.py apps/api/app/application/artifact_resolver.py apps/api/app/application/five_layer_runtime.py apps/api/app/application/current_five_layer_runtime.py apps/api/app/tests/test_agent_run_state_contract_v2.py apps/api/app/tests/test_request_scoped_artifact_resolver.py apps/api/app/tests/test_five_layer_runtime.py
pytest apps/api/app/tests/test_agent_run_state_contract_v1.py apps/api/app/tests/test_agent_run_state_contract_v2.py apps/api/app/tests/test_request_scoped_artifact_resolver.py apps/api/app/tests/test_five_layer_runtime.py -q
```

Expected: PASS.

**Step 2: Run backend and evaluation gates**

```powershell
pytest apps/api
pytest tests/evaluation
```

Expected: PASS, except documented environment-dependent skips.

**Step 3: Review diff without staging unrelated user work**

```powershell
git diff --check
git status --short
```

The current `main` worktree already contains earlier user changes, so this batch must not stage or commit a broad path set automatically. A commit is deferred until the owner selects the exact files.

---

## 已完成追加批：Document RAG Primary 去 Shadow 硬依赖

状态：2026-07-31 已完成。以下记录只追加实施结果，不修改上方 Foundation 原任务和
验收叙述。

本批保持同一次 Authorized Resource Routing 后的单次检索结果，不增加向量库、文档库
或会话记忆访问。Document RAG Primary 的专属启动依赖已收敛为：

```text
AnalysisDirective
+ Authorized Resource Routing
+ Delivery ViewModel
```

Primary 使用独立的、无 Comparison Store 的 Execution/Evidence 与 Analysis 组装。
因此以下旁路能力可以全部关闭而不影响 Primary：

```text
Execution/Evidence Comparison
Execution/Evidence Shadow
Analysis Shadow
Analysis Shadow Review
Delivery View SSE
```

本地已按该形态运行：Primary 与三个核心依赖为 `true`，上述五个旁路开关为
`false`。修改环境变量后仍需重启 API；回滚继续只关闭
`FF_V2_DOCUMENT_RAG_PRIMARY_V1` 并同步 local YAML 审计镜像。

聚焦测试结果：

```text
34 passed
```

当前仍复用 `ExecutionEvidenceShadow`、`AnalysisPassiveShadow`、
`AnalysisShadowRunner`、`DeliveryShadowV1` 等 Shadow-named 内部适配器，也仍是
`AnswerService` 先检索、再包装 Execution/Evidence 的迁移桥。该追加批只解除运行时
硬依赖，不把这些类型宣称为最终架构。Primary 的公开 Result 已不再携带 Shadow
comparison/runtime DTO，也不再依赖 SSE `CitationItem`；SSE 映射只留在
ChatService 边界。

下一批才实现真正的 LangGraph Adapter：以本计划交付的
`AgentRunStateV2 + ArtifactResolver + FiveLayerRuntime` 为边界，让 LangGraph
负责五层 Macro，让 `PlanExecutor` 保持唯一 Micro DAG，并先把文档检索迁入真实
`ExecutionPlan`。完整交接见
`docs/migration/2026-07-31-document-rag-primary-shadow-decoupling-handoff.md`。
