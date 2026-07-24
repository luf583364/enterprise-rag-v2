# ADR：Router → Execution 稳定接口与运行态知识库目录 v1

- 日期：2026-07-23
- 状态：Accepted；本地启用，正式流量仍待 Owner Gate

## 决策

本轮整改属于 **Query Routing → Execution** 边界收口，不是把 Router 改造成新的执行器。Query Routing 继续产生经确定性校验的 `RoutePlan v1` 与请求级 `ScopeGrant`；Execution 只消费这些不可变合同并产生 `ExecutionPlan`。未来引入 LangGraph 时，只替换实现 `OrchestrationRuntime` 的执行层 Adapter，`RoutePlan`、`ScopeGrant`、Evidence 合同和 Analysis 合同不随框架迁移。

```text
QueryEnvelope + 单次记忆包
  -> RoutePlan + ScopeGrant + RuntimeSnapshot
  -> Execution runtime protocol
       current-service-runtime.v1（当前）
       langgraph-runtime.v1（未来可替换）
  -> ExecutionResultBatch
  -> Evidence
  -> Analysis
```

## 知识库目录与授权分离

- 新增框架中立 `ScopeRegistryProvider`。每个请求冻结一次资源目录快照，RoutePlan 授权与 RuntimeSnapshot 使用同一 provider；provider 不依赖 LangGraph、检索器或具体工作流实现。
- `ActiveKnowledgeScopeRegistryProvider` 把知识库注册表中的活动逻辑 KB 合并进已启用的 knowledge source。它只完成“目录可发现”，不会跳过角色能力、显式请求资源、来源状态和请求级 ScopeGrant 交集。
- 开关关闭时使用 `StaticScopeRegistryProvider`，精确恢复静态 AgentRun YAML 注册表；不会删除知识库、索引或客户原始数据。
- 当前运行时只有既有角色/能力策略和请求资源交集，没有擅自发明持久化的 workspace/user 逐 KB ACL。Provider 已接收可信 actor/role/workspace context，后续可以换成 ACL-backed provider，而不改 RoutePlan 或 Execution 合同。

## LangGraph-ready 约束

LangGraph Adapter 可以负责 DAG 节点、依赖、重试、超时、取消和 checkpoint 的框架映射，但必须满足：

1. 输入只接受已验证 RoutePlan、ExecutionPlan、ScopeGrant、RuntimeSnapshot 与控制预算。
2. 不读取第二套会话记忆，不重新判断知识库范围，不签发或扩大 ScopeGrant。
3. Graph state 只保存 ref/hash/status/control；不得把客户行、SQL、文档全文或凭据变成 checkpoint 状态。
4. 重试、resume、delta replan 只能保持或缩小 actor/workspace/source/entity/KB/document/行列范围。
5. 输出仍是 `ExecutionResultBatch v1`；Evidence 不 import LangGraph 类型。

日期解析、总结意图、检索查询扩展和多目标 Goal 仍属于 Query Routing 的语义理解与 `GoalSpec[]` 生成。它们不是强塞进硬规则：确定性日期/业务槽位优先，模型只能提供有界候选；多目标由 Execution 转换成 DAG，Evidence 只验证执行结果覆盖哪些 requirement，不重新规划业务 Goal。

## 终态日志与 Bad Case

- `QueryLogRecord` schema v3 统一记录 `proceed / clarify / reject`、终止阶段、授权结果、是否进入执行和是否发生检索。0 ms 表示阶段未执行，不再被解释为“运行很快”。
- 系统异常类路由终态自动进入待人工复核的问题样本；合法澄清和合法权限拒绝只记审计，不自动污染训练候选。
- Bad Case 前端显示中文；API、metadata、筛选值和提交参数继续使用稳定英文 code。提升仍须通过人工正确结果与离线隔离门，线上路径不读取 Bad Case 队列。

## 能力对比覆盖漏斗

管理 API 新增 `/api/admin/execution-evidence-comparisons/coverage`，只聚合真实 Query Log 与 Comparison Store，展示“收到请求→完成路由→授权通过→进入执行→发生检索→进入对比”。没有进入 Shadow 白名单的请求不会伪造 Comparison 记录。

## 开关与回滚

- 开关：`FF_V2_DYNAMIC_KB_SCOPE_CATALOG`
- 本地 `.env`：`true`
- `.env.example`：`false`
- local YAML：`true`；example YAML：`false`
- 依赖：QueryEnvelope、Authorized Scope Grant、知识库注册表和静态 AgentRun Registry。
- 生效：修改后重启 API。
- 回滚：设为 `false` 并重启 API，恢复静态 YAML 目录；既有聊天 SSE、索引、知识库文件和授权控制保持不变。

## 后果

新建并处于活动状态的 KB 不再因为漏维护静态白名单而在路由授权前消失；同时，执行框架可以从当前 Service 迁移到 LangGraph 而不重新设计 Router、权限或 Evidence。代价是目录 provider 成为明确的请求级依赖，未来接真实逐 KB ACL 时必须补持久化策略、迁移和隔离测试，不能把“活动”误当成“所有用户已授权”。
