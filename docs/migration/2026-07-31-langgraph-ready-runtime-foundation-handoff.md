# LangGraph-ready Runtime Foundation v1 交接

日期：2026-07-31

## 本批结论

本批没有把 LangGraph 接入用户主链，而是完成了可由当前服务编排器和未来
LangGraph Adapter 共同消费的基础：

```text
AgentRunStateV2
  + ArtifactResolver
  + FiveLayerNode / FiveLayerRuntime
  + CurrentFiveLayerRuntime
```

五层 Macro 顺序已成为显式状态机；Execution 内的 `PlanExecutor` 仍是唯一
capability Micro DAG。当前 Document RAG Primary、DB、Hybrid、Business、SSE 和
Frontend 行为均未改变。

## 验证结果

已执行：

```text
pytest -p no:cacheprovider \
  app/tests/test_agent_run_state_contract_v2.py \
  app/tests/test_request_scoped_artifact_resolver.py \
  app/tests/test_five_layer_runtime.py
```

结果：`37 passed`。测试覆盖五层完整生命周期、一次有界 Delta、Patch
revision/幂等/字段所有权、checkpoint-safe 字段、Resolver
request/scope/runtime/hash/type/TTL/容量约束、transition 上限和框架中立导入边界。

## 已交付文件

运行合同：

- `apps/api/app/domain/agent_run/state_v2.py`
- `apps/api/app/application/artifact_resolver.py`
- `apps/api/app/application/five_layer_runtime.py`
- `apps/api/app/application/current_five_layer_runtime.py`

聚焦测试：

- `apps/api/app/tests/test_agent_run_state_contract_v2.py`
- `apps/api/app/tests/test_request_scoped_artifact_resolver.py`
- `apps/api/app/tests/test_five_layer_runtime.py`

文档：

- `docs/api/agent_run_state_v2.md`
- `docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`
- 本交接文档
- `docs/architecture/system_operating_guide.md` 对应小节

## 关键不变量

1. Graph/Service State 只保存 refs、hash、revision、lifecycle、预算和安全原因；
2. 每层只能写自己的 Patch 字段；
3. 节点必须先 `resolver.put` 完整 Artifact，再把 ref 写入 Patch；
4. 预算、scope 和 runtime 不能因 retry、Delta 或恢复而扩大；
5. Evidence/Analysis 最多共享一次 bounded replan；
6. `thread_id` 必须等于 `agent_run_id`，不能等于 `session_id`；
7. LangGraph 未来只做五层 Macro；PlanExecutor 独占 Execution Micro DAG；
8. SSE、Citation 和 Frontend DTO 不进入 Runtime 或 State 合同。

## 当前运行状态

- 尚未在 Container 注册 `CurrentFiveLayerRuntime`；
- 尚未让 ChatService 调用 `FiveLayerRuntime`；
- 尚未新增真实五层 Node 实现；
- 尚未安装或声明 LangGraph；
- 尚未创建 Checkpointer；
- 尚未新增 Feature Flag 或任何配置镜像；
- 无数据库迁移、SSE 合同或前端变更；
- 本批不需要重启 API，现有路径也没有新的运行时回滚动作。

如果需要撤销本批，只需停止后续代码引用这些新合同；当前主链无需切换开关。不得为了
“回滚”删除既有 Document Primary 开关、合同或迁移脚本。

## Resolver 的真实能力

当前 `RequestScopedArtifactResolver`：

- 进程内保存 Pydantic Artifact 的 UTF-8 JSON；
- 绑定 RequestRef、可选 ScopeGrantRef 和 RuntimeRef；
- 校验 stage allowlist、精确类型、ref/hash、授权有效期；
- 具有 TTL、单项、单请求和全局容量上限；
- AgentRun 完成后可按 run/runtime 显式释放。

它不是 Durable Artifact Store，不支持：

- API 重启后的 Artifact 恢复；
- 多实例共享；
- 依靠 checkpoint 独立恢复完整执行；
- 跨 release/data profile/policy 的恢复；
- 生产级加密持久化和 durable delete 审计。

因此本批只能称为“LangGraph-ready foundation”，不能称为“已迁移 LangGraph”或
“已具备 durable execution”。

## Scope 与恢复限制

`CurrentFiveLayerRuntime` 在每个非 Routing 节点前重新检查 ScopeGrant。Resolver
在每次读写时再次检查 scope、request 和 runtime 绑定。

以下情况必须失败并重新创建 AgentRun：

- ScopeGrant 已过期或尚未生效；
- RuntimeRef 的 release、data profile、registry、source binding 或 policy 不同；
- 请求级 Resolver 已释放或因进程重启丢失；
- Artifact ID/revision/hash/type 不一致；
- 第二次 bounded replan；
- transition 达到上限仍未进入终态。

当前不允许从 checkpoint 中刷新授权，也不允许恢复时换成更宽 ScopeGrant。

## 依赖、开关与部署

| 项目 | 当前值 |
|---|---|
| LangGraph 项目依赖 | 未新增 |
| 新 Feature Flag | 无 |
| `.env` / `.env.example` | 无变更 |
| local/example YAML | 无变更 |
| Container 接线 | 无 |
| API 重启要求 | 无 |
| 用户流量变化 | 无 |

原因是本批没有新的真实运行 capability。现在加入一个未控制行为的开关会违反仓库
Feature Flag 标准。

未来接入 Document 路径时，应新增独立的 runtime selector 开关并完整镜像配置。开关
开启时只运行 LangGraph Primary，关闭时只运行当前 Document Primary；不运行 Shadow
双链，也不重复检索。

## 后续建议顺序

1. 把正式 Query Routing、Execution、Evidence、Analysis、Delivery Use Case 适配为
   `FiveLayerNode`；
2. 拆掉“旧检索完成后再包装 ExecutionResult”的桥，让检索由 ExecutionPlan 和
   PlanExecutor 真正发起；
3. 决定是否需要跨进程恢复；需要时先建设受治理 Durable Artifact Store；
4. 再新增 LangGraph 依赖与 Infrastructure Adapter；
5. 用 InMemory Checkpointer 验证 refs-only checkpoint、暂停恢复和节点幂等；
6. 接真实流量时增加默认关闭开关、enabled/disabled/rollback 测试和 Owner Gate；
7. 最后再设计 Outbox 化的 persist/emit，避免恢复后重复持久化或重复 SSE。

## 已知风险

- 当前 V1/V2 State 并存，接线时不能静默把 V1 checkpoint 当成 V2；
- `CurrentFiveLayerRuntime` 只调度注册节点，不代表真实五层节点已经完成；
- 请求级 Resolver 容量参数需要基于真实 Evidence/Delivery 大小压测；
- persist/emit 目前只有生命周期和 Port 边界，没有 durable outbox；
- 若直接把现有 `DocumentRagPrimaryRuntime` 整体包装进 Graph，会保留 Shadow 命名
  耦合和“先检索后包装”问题，应禁止这种装饰性迁移。
