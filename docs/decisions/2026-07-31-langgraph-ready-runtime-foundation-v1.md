# ADR：LangGraph-ready Runtime Foundation v1

## 状态

2026-07-31 Accepted for runtime foundation，经 owner 批准进入下一批。

本决策已实现框架中立合同和当前服务运行时基础，但没有引入 LangGraph 依赖、没有
接入真实主链，也没有产生新的流量开关。

## 背景

项目的正式运行时边界已经确定为：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

Document RAG 第一批虽然已把 Evidence、Analysis 和 Delivery 设为权威结果，但当前
接线仍是 `ChatService` 内的迁移桥：检索先由旧服务完成，再投影到新合同。未来经营
分析、报告审批、人工确认和写回会增加条件边、暂停恢复和副作用控制，适合使用
LangGraph 一类 Macro Orchestrator。

如果现在直接把完整 DTO 和工具调用塞进 `StateGraph`，会同时产生四类债务：

1. Graph 和 `PlanExecutor` 各自拥有一个工具 DAG；
2. Query、SQL、Evidence、表格和 Prompt 进入普通 checkpoint；
3. 领域合同依赖 LangGraph `Command`、Checkpointer 或 provider DTO；
4. Graph stream、SSE、持久化和业务事实耦合，恢复时可能重复发送或写回。

因此必须先冻结框架中立的状态、节点、Artifact 访问和失败语义，再引入具体编排框架。

## 要求

### 功能要求

- 一个 AgentRun 覆盖五层、一次有界 Delta、Delivery 持久化和发送；
- 每层只能返回自己拥有的 Patch；
- 完整 Artifact 可按 ref/hash/type 解析；
- clarification、refusal、cancel 和 failure 是显式终态；
- 当前服务运行时和未来 LangGraph Adapter 使用相同领域语义。

### 非功能要求

- 普通 checkpoint 必须无客户载荷；
- 授权、运行时、Artifact 完整性失败时 fail closed；
- 预算、轮次、transition 和内存容量有硬上限；
- 不建立第二套会话记忆、Citation 映射或工具调度；
- 框架替换不得修改 SSE、Frontend 或相邻层领域合同；
- 当前用户路径保持可部署、可回滚且行为不变。

## 决策

### 1. 先发布框架中立基础

本批发布四个稳定边界：

```text
AgentRunStateV2 / AgentRunStatePatchV2
ArtifactResolver / RequestScopedArtifactResolver
FiveLayerNode / FiveLayerRuntime
CurrentFiveLayerRuntime
```

领域状态和 Application Port 禁止导入 LangGraph、LangChain、FastAPI、SQLAlchemy、
SSE schema 或 provider SDK。未来 Adapter 只负责把节点 Patch 映射成局部 state
update 和条件边。

### 2. 五层 Runtime 是唯一 Macro Orchestrator

```text
FiveLayerRuntime
  query_routing
    -> execution
    -> evidence
       -> execution（最多一次 bounded delta）
    -> analysis
       -> execution（同一个 bounded replan 预算）
    -> delivery
    -> persist_delivery
    -> emit_delivery
```

`persist_delivery` 和 `emit_delivery` 是受控副作用节点，不改变 Delivery 的事实
合同，也不增加业务层。

### 3. PlanExecutor 是唯一 Micro DAG

Execution 节点内部继续使用：

```text
ExecutionPlan
  -> OrchestrationRuntime.execute
  -> PlanExecutor
  -> ExecutionResultBatch
```

LangGraph 只拥有层级转移，不能拥有 capability/tool/knowledge-base 级 DAG。不得使用
自由 ToolNode、ReAct 路由或框架 retry 绕过现有 PlanValidator、预算、ScopeGrant、
Capability Registry 和 PlanExecutor 的超时/重试/取消语义。

### 4. State 只保存安全控制投影

`AgentRunStateV2` 保存 ref、hash、revision、lifecycle、next action、预算、安全
reason 和安全错误。完整 QueryEnvelope、ContextPacket、ExecutionResult、
Evidence、Analysis 和 Delivery Artifact 通过 Resolver 获取。

所有状态变更使用 revision-bound、idempotent `AgentRunStatePatchV2`。Patch
应用器负责生命周期白名单、节点字段所有权、引用不变性、预算不扩张和一次 Delta
上限，框架 reducer 不重新实现这些规则。

### 5. 强制 Artifact-first、Patch-second

节点必须先成功保存完整输出 Artifact 并取得经过校验的 ArtifactRef，再提交引用
Patch：

```text
produce -> resolver.put -> validated ref -> state patch
```

该顺序防止 checkpoint 指向不存在的输出。相同 ref 的 `put` 必须幂等；相同 ID/
revision 对应不同 hash 或 payload 时拒绝。

### 6. 当前 Resolver 明确不是 Durable Store

`RequestScopedArtifactResolver` 只用于证明类型、身份、scope、runtime、hash、TTL
和容量边界。它是请求级、进程内、有限容量实现：

- 进程退出即丢失；
- 不支持多实例共享；
- 不支持跨进程 checkpoint resume；
- 不替代 Restricted Replay，也不承诺生产级加密持久化。

在 Durable Artifact Store 完成授权前置、加密、审计、TTL、删除和 hash 校验之前，
不得把普通 Checkpointer 接入主链后宣称“可恢复”。

### 7. 恢复必须重新验证 Scope 和 Runtime

`thread_id` 固定等于 `agent_run_id`，不能使用 `session_id`。会话记忆继续只在 Query
Routing 读取一次。

每个非 Routing 节点以及每次 Artifact 访问都必须检查 ScopeGrant 仍处于
`issued_at <= now < expires_at`。恢复不能延长授权、扩大资源范围或替换 grant。
RuntimeRef 必须与 Artifact 创建时的 release、data profile、capability registry、
source binding 和 policy snapshot 完全一致。

授权过期、Runtime 变化、Artifact 丢失或 hash 不一致均拒绝恢复。后续如支持
跨 release 恢复，必须定义显式迁移和重新授权协议。

### 8. 当前不引入 LangGraph 和新开关

本批没有真实 LangGraph runtime capability，因此：

- `apps/api/pyproject.toml` 不新增 `langgraph` 依赖；
- `FeatureFlags`、`.env`、`.env.example` 和两个 YAML 镜像不新增开关；
- Container、ChatService、SSE、消息持久化和用户答案路径不变；
- 代码无需重启即可保持当前行为。

提前增加一个不控制真实运行边界的开关会违反仓库 Feature Flag 标准。

未来首次把 Adapter 接入 Document RAG 时，必须新增路由级真实开关，例如
`FF_V2_DOCUMENT_RAG_LANGGRAPH_RUNTIME_V1`，在 Container 装配处二选一运行
Current Primary 或 LangGraph Primary。它不是 Shadow 开关，同一请求不得双执行。

## 安全和失败语义

| 条件 | 结果 |
|---|---|
| Patch revision stale | 拒绝 Patch，可在解析当前 revision 后受控重试 |
| 节点写入其他层字段 | 拒绝 Patch |
| Artifact ref/hash/type 不一致 | fail closed |
| Request、actor、ScopeGrant 或 Runtime 绑定不一致 | fail closed |
| ScopeGrant 过期或尚未生效 | 中止运行，不自动刷新 |
| 第二次 bounded replan | 拒绝 |
| transition 超过上限 | `FiveLayerTransitionLimitExceeded` |
| 请求级 Artifact 超 TTL/容量 | 拒绝访问或写入 |
| `put` 失败 | 不写 Patch |
| `put` 成功而 Patch 失败 | Artifact 等待幂等复用或 TTL/release 清理 |
| 进程重启后仅剩 State | 不支持恢复，创建新 AgentRun |

## 运营复杂度与代价

正面影响：

- LangGraph 以后只是 Adapter，不会进入领域合同；
- 五层闭包、一次 Delta、预算和字段所有权可在纯单元测试中验证；
- 当前服务 Orchestrator 与未来 Graph 共用同一 Patch 语义；
- checkpoint 安全边界可以独立审计。

代价：

- 真实节点必须维护 Artifact codec 和 producer/consumer allowlist；
- 未来 durable resume 需要单独的加密 Artifact Store 和运营清理；
- persist/emit 若进入可恢复 Graph，需要幂等 Outbox，避免重复副作用；
- State V1 与 V2 会并存到旧 Execution/Evidence 路径完成迁移。

## 备选方案

### 现在直接把 Document Primary 包进 StateGraph

拒绝。当前 Primary 仍消费旧检索结果并依赖迁移适配器，套一层 Graph 只会形成装饰性
编排，不能让 Execution 真正拥有检索。

### 用 LangGraph 替换 PlanExecutor

拒绝。会复制预算、依赖、超时、重试、Scope 和审计规则，形成两个不一致的 DAG。

### 把完整对象放入 checkpoint

拒绝。会泄露敏感载荷、放大存储并使 schema/provider 变化破坏恢复。

### 直接复用 Restricted Replay 作为 Artifact Store

拒绝。Restricted Replay 的授权目的、载荷白名单和读取审计不同，不能静默扩展为
运行时通用对象仓库。

### 仅保留当前大 Service Orchestrator

短期保留为兼容实现，长期不作为目标。它不适合人工中断、跨步骤恢复和受控写回，但
在 Graph Adapter 完成前仍是稳定回滚路径。

## 后续 Gate

1. 为五层真实节点定义并接入正式 Application Use Case，不调用 Shadow 命名具体类；
2. 让 Document 检索真正进入 ExecutionPlan + PlanExecutor，不再“先检索后包装”；
3. 如需要 durable resume，先批准并实现 Durable Artifact Store；
4. 再声明并安装受约束的 LangGraph 版本，实现 Infrastructure Adapter；
5. 添加 checkpoint payload 白名单、暂停恢复、Scope 过期和幂等副作用测试；
6. 接入真实 Document 路径时新增完整 Feature Flag 和 rollback 配置；
7. Document 稳定后，DB/Hybrid/Business 分别通过 Owner Gate，禁止复制新的桥接链。

## 参考

- `docs/api/agent_run_state_v2.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/decisions/2026-07-25-analysis-delivery-frontend-langgraph-ready-v1.md`
- `docs/api/analysis_handoff_v2.md`
- `docs/api/analysis_output_envelope_v1.md`
- `docs/api/delivery_plan_v1.md`
- `docs/migration/2026-07-31-document-rag-primary-cutover-handoff.md`
