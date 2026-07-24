# EE-05 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-06。

## 本批完成

1. 新增框架中立 `OrchestrationRuntime` 协议和严格、不可变的 `ExecutionRunOptions`，未引入 LangGraph 类型或依赖。
2. 新增 `CurrentOrchestrationRuntime`，复用当前 Service 调度器；同一幂等键并发合并为一次执行，首次与 replay 均通过正式结果校验。
3. `PlanExecutor` 现在直接输出 `ExecutionResultBatch v1`，覆盖单任务、复合 DAG、就绪节点并行、依赖阻断、partial、预算、总时限、取消和安全异常转换。
4. 新增 `ExecutionResultValidator`，校验版本、stale revision、request/plan/ScopeGrant/runtime、round/superstep、节点全集、能力、requirement、工具幂等键和 partial 一致性。
5. 新增线程安全、first-reason-wins 的合作式 `ExecutionCancellation`。幂等 replay 受 TTL、容量、ScopeGrant expiry 与 AgentRun 主动释放约束，不构成持久化或第二套记忆。

## 数据控制结论

- 工具执行前仍使用 EE-03 已绑定的完整 ScopeGrant；replay 不允许跨 request、plan、grant 或 runtime 使用。
- 失败、超时、取消、预算和依赖错误只输出安全 code/message key；测试证明内部异常文本不会进入 Batch。
- 正式成功结果必须含 typed payload 和来源版本；缺失时 fail closed，不把 legacy 任意字典伪装成正式证据。
- 未连接客户数据库，未新增数据表，未保存 SQL、连接信息、原始堆栈或额外会话历史。

## 有意保留的兼容边界

- `PlanExecutionResult` 旧投影类暂时保留，供 EE-06 前的旧 Evidence 测试和兼容代码引用；新 `PlanExecutor.execute()` 已返回正式 Batch。
- `CurrentOrchestrationRuntime` 尚未注册为权威主链入口；EE-06 负责 Evidence 唯一入口，后续批次完成对比观测、前端可视化与 rollout Gate。
- 本批没有新增 `.env` 开关，因为没有启用新的运行时主链。真实开关仍按计划在 EE-11 添加到 `FeatureFlags`、`.env`、`.env.example` 和两份 YAML，并补启停/回滚测试。

## 复核重点

- 并发相同幂等键是否严格只调用一次工具；不同 plan 是否无法复用缓存。
- SourceProvenance、PolicyProof、RequirementBinding 与 ScopeGrant 是否满足后续 Evidence 收货要求。
- partial 定义是否保持为“同一 Batch 同时存在成功与非成功结果”。
- 取消是合作式边界；已经进入外部阻塞调用的能力是否需要在客户 Adapter 阶段增加驱动级取消支持。
- EE-06 前不得删除 legacy projection、不得让 Evidence 直接 import 当前 runtime/executor。

## 验证命令

```powershell
cd apps/api
.\.venv\Scripts\python.exe -m pytest app/tests/test_plan_executor.py app/tests/test_current_orchestration_runtime.py app/tests/test_orchestration_runtime_protocol.py app/tests/test_execution_result_validator_v1.py app/tests/test_execution_budget_controller.py app/tests/test_execution_scope_binding_v1.py -q
.\.venv\Scripts\python.exe -m ruff check app/application/orchestration_runtime.py app/application/current_orchestration_runtime.py app/application/plan_executor.py app/application/execution_result_validator.py app/domain/agent_run/budget.py app/tests/test_plan_executor.py app/tests/test_current_orchestration_runtime.py app/tests/test_orchestration_runtime_protocol.py app/tests/test_execution_result_validator_v1.py
```

验证结果：

- EE-05 聚焦 Gate：`29 passed`。
- EE-01～EE-05 合同、数据控制、Adapter、Citation、调度与 frozen eval 联合回归：`57 passed`。
- EE-05 相关 Ruff：`All checks passed`。
- 全量后端收集 `1117` 条；结果为 `1098 passed, 8 skipped, 11 failed`。失败集合与 EE-01～EE-04 交接时一致：10 条由缺失 `apps/api/data/lf_ceshi_analytics.db` 引起，1 条为既有 report background job 状态失败；没有新增 EE-05 失败。
- 当前目录无法创建 `.pytest_cache`，pytest 给出 `PytestCacheWarning`，不影响用例执行。

## 停止点

本次严格停止在 EE-05。EE-06（EvidenceIngressPort 与 Normalizer Registry）未实施，等待复核。
