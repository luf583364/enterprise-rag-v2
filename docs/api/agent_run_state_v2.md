# AgentRunState v2

状态：合同、请求级 Artifact Resolver 和框架中立服务运行时已实现；尚未接入
Container、ChatService 或任何用户流量。

## 1. 目的

`AgentRunStateV2` 是完整五层 AgentRun 的 checkpoint-safe 控制状态：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

`persist_delivery` 和 `emit_delivery` 是 Delivery 之后的受控副作用节点，不是第六、
第七个业务层。状态只记录生命周期、预算、控制字段、安全错误和不可变 Artifact
引用，不承载完整业务载荷。

合同版本：

```text
agent-run-state.v2
agent-run-state-patch.v2
```

## 2. 安全状态形状

```text
AgentRunStateV2
  state_id
  agent_run_id
  revision
  parent_revision_ref?
  lifecycle

  request_ref
  query_envelope_ref
  context_packet_ref?
  route_plan_ref?
  pending_route_state_ref?
  execution_plan_ref?
  scope_grant_ref?
  runtime_ref

  execution_batch_refs[]
  evidence_bundle_ref?
  delta_requirement_ref?
  analysis_input_ref?
  analysis_output_ref?
  delivery_plan_ref?
  answer_view_ref?
  persisted_delivery_ref?
  emission_ref?

  budget_state
  control_state
  next_action
  reason_codes[]
  safe_errors[]
  created_at
  updated_at
```

普通状态禁止出现：

- 原始或改写后的 Query；
- 完整历史消息和记忆正文；
- SQL、Prompt、凭据、数据库行；
- Tool Result、Evidence 正文、Claim、Data View 或表格载荷；
- Delivery 正文、Answer View 内容或 SSE DTO；
- 堆栈、内部策略细节和 provider 私有状态。

`query_envelope_ref.artifact_hash` 必须等于
`request_ref.query_envelope_hash`。`context_packet_ref` 存在时，其
`artifact_id` 必须等于 `request_ref.context_packet_id`。

## 3. 生命周期

主路径为：

```text
created
  -> routing
  -> route_ready
  -> executing
  -> execution_ready
  -> evidence_processing
  -> evidence_ready | evidence_ready_limited
  -> analyzing
  -> analysis_ready | analysis_ready_limited
  -> delivery_planning
  -> delivery_ready | delivery_ready_degraded
  -> persisting
  -> persisted
  -> emitting
  -> completed
```

受控分支：

```text
routing -> clarification_required
evidence_processing -> delta_required -> executing
analyzing -> delta_required -> executing
任一允许边 -> refused | cancelled | failed
```

`completed`、`clarification_required`、`refused`、`cancelled` 和 `failed`
是终态，终态禁止继续应用 Patch。澄清是一个 AgentRun 的终态；用户补充信息后应创建
新的受权威会话记忆约束的请求，不得在旧 checkpoint 上伪造 ScopeGrant。

每个 lifecycle 只能携带与其一致的 `next_action`。条件边读取
`next_action.action`，不得根据自由文本或模型输出自行决定下一层。

## 4. 各阶段引用闭包

| 阶段 | 必须已存在的引用 |
|---|---|
| `created` / `routing` | Request、QueryEnvelope、Runtime |
| `route_ready` | ContextPacket、RoutePlan、ScopeGrant |
| `executing` 之后 | ExecutionPlan |
| `execution_ready` 之后 | 至少一个 ExecutionResultBatch |
| Evidence 决策之后 | EvidenceBundle |
| `delta_required` | DeltaRequirement |
| Analysis 开始后 | AnalysisInput |
| Analysis 完成后 | AnalysisOutput |
| Delivery 完成后 | DeliveryPlan、AnswerView |
| `persisted` 之后 | PersistedDelivery |
| `completed` | Emission |

Clarification 只要求 ContextPacket、RoutePlan 和可选 PendingRouteState，不要求或
伪造 ScopeGrant。

## 5. Patch 合同

`AgentRunStatePatchV2` 是节点唯一允许返回的控制更新。它必须包含：

```text
agent_run_id
expected_revision
source_node
idempotency_key
至少一个语义变化
updated_at
```

Patch 应用规则：

1. `agent_run_id` 和 `expected_revision` 必须匹配当前状态；
2. 相同幂等键和相同 Patch hash 重放返回当前状态；
3. 相同幂等键对应不同 hash 时拒绝；
4. revision 每次只增加 1，并记录前一 revision 的状态 hash；
5. lifecycle 只能沿白名单边推进；
6. 最大调用数和最大耗时不得扩大，已用调用数和已用耗时不得回退；
7. execution round 最多增加 1，bounded replan 最多使用 1 次；
8. RoutePlan、ContextPacket、ScopeGrant、Analysis、Delivery 和副作用引用不可覆盖；
9. ExecutionPlan 和 EvidenceBundle 只允许在有界 Delta 中增加一个不可变 revision；
10. reason code 稳定去重，安全错误按 `error_id` 唯一。

### 节点字段所有权

| source_node | 可写业务字段 |
|---|---|
| `query_routing` | ContextPacket、RoutePlan、PendingRouteState、ScopeGrant refs |
| `execution` | ExecutionPlan、Execution batches、预算、轮次控制 |
| `evidence` | EvidenceBundle、DeltaRequirement、AnalysisInput refs |
| `analysis` | AnalysisOutput、DeltaRequirement refs |
| `delivery` | DeliveryPlan、AnswerView refs |
| `persist_delivery` | PersistedDelivery ref |
| `emit_delivery` | Emission ref |
| `orchestrator` | 控制状态 |

所有节点可以写自己合法的 lifecycle、next action、安全 reason 和安全错误，但不能借此
写入其他层拥有的 Artifact 字段。

## 6. Artifact-first、Patch-second

真实节点必须按以下顺序工作：

```text
resolve 输入 Artifact
  -> 执行本层 Use Case
  -> resolver.put(完整输出 Artifact)
  -> 获得并校验 ArtifactRef
  -> 构造 AgentRunStatePatchV2
  -> apply_state_patch_v2
```

不得先把一个尚未成功保存的引用写入 State。`put` 失败时不产生 Patch；`put`
成功但 Patch 因 stale revision 等原因失败时，请求级 Artifact 可以由相同 ref
幂等复用，或最终由 TTL/`release` 清理。节点重试不得用相同 Artifact ID 写入不同
hash。

## 7. Artifact Resolver 与恢复限制

`ArtifactResolver` 按 Artifact kind 注册显式 codec。Codec 固定：

- 精确 Pydantic 类型；
- ref/hash 构造方法；
- producer/consumer stage 白名单；
- 是否必须绑定 ScopeGrant。

每次 `put` 和 `resolve` 都必须绑定相同的 RequestRef、RuntimeRef，以及数据类
Artifact 所需的 ScopeGrantRef。非 Query Routing 阶段的访问上下文必须携带
ScopeGrant；Resolver 会重新检查授权有效期、ref/hash、类型和运行时绑定。

当前 `RequestScopedArtifactResolver` 是有 TTL、容量和字节上限的进程内实现：

- 不持久化、不加密，不是生产级 Durable Artifact Store；
- API 进程重启后完整 Artifact 全部丢失；
- 因此即使未来存在 checkpoint，也不能据此声称支持跨进程恢复；
- `release(agent_run_id, runtime_ref)` 只删除相同 AgentRun 和 Runtime 的请求级载荷。

恢复时不得静默刷新 ScopeGrant 或改写 RuntimeRef。授权已过期、release/profile/
policy 版本变化、Artifact 丢失或 ref/hash 不一致时必须拒绝恢复；当前正确做法是重新
授权并创建新的 AgentRun。跨版本迁移需要后续独立 ADR。

## 8. Macro 与 Micro 边界

`FiveLayerRuntime` 只负责五层转移、终态和总 transition 上限，是 Macro
Orchestrator。Execution 节点内部继续调用既有执行端口和 `PlanExecutor`；
`PlanExecutor` 是唯一的 capability Micro DAG 调度器。

未来 LangGraph Adapter 不得：

- 把每个 Tool、知识库或 Execution node 再建成 LangGraph 节点；
- 使用自由 Agent/ToolNode 绕过 ExecutionPlan、ScopeGrant 或 Capability Registry；
- 同时运行 LangGraph retry 和 PlanExecutor retry；
- 把完整 Artifact 或 SSE event 写进 Graph State。

## 9. 当前接线状态

`CurrentFiveLayerRuntime` 已提供框架中立、确定性的 next-action dispatch，并在每个
非 Routing 节点前重新检查 ScopeGrant。`FiveLayerRunOptions.thread_id` 必须等于
`agent_run_id`，避免把会话 ID 变成第二套记忆或多个请求共享的 checkpoint key。

本批没有：

- 在项目依赖中加入 `langgraph` 或 `langchain`；
- 实现 StateGraph Adapter 或生产 Checkpointer；
- 注册 Container 或改动 ChatService；
- 新增 Feature Flag、环境变量、SSE 事件、数据库表或前端 DTO；
- 改变当前 Document RAG Primary、DB、Hybrid 或 Business 路径。
