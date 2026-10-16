# Goal Execution Feedback v1

这是既有 Query Routing/Execution 内部扩展点的行为合同；不增加公开 SSE/DTO 字段，不替代现有 RoutePlan、ExecutionPlan、GoalToolResult 或 Evidence 合同。

## 扩展点

| 项目 | 规则 |
| --- | --- |
| 所属 | Query Routing 复用原纯联网分派；Execution 复用原 Goal 编译器与 PlanExecutor |
| 输入 | 已验证 MultiGoalRouteHandoff、原计划和 Grant、执行器发布清单、原请求预算 |
| 工具元数据 | 可选 `supports_goal_dependencies: bool`；仅精确 true 表示接受类型化依赖；缺失/其它值为 false |
| 依赖结果 | 仍由 BoundGoalDependency / GoalResultRef 校验原请求、actor、发布、范围、结果 hash 和有效期 |
| 恢复能力 | 仅已经发布且已授权的 `knowledge_search`；不临时注册工具或换数据源 |
| 可恢复错误 | `RETRIEVAL_BACKEND_UNAVAILABLE`、`RETRIEVAL_TIMEOUT`；`TOOL_TIMEOUT` 仅在共享取消/总期限未触发时 |
| 非恢复终态 | empty、denied、cancelled、未知错误、读取失败、快照/版本变化、业务缺项和证据失败 |
| 次数 | 每请求最多一次额外调用；无富余额度时不重试；为所有尚未执行节点保留初次额度 |
| 时间 | 共用原预算和取消令牌；100ms 退避计入原预算，不重新开始计时 |
| 范围 | 节点、查询参数、Goal/Requirement、actor、源、实体、行列政策与版本不变；每次重新校验 |
| 输出 | 原 GoalExecutionBatch；used_calls 真实计入全部尝试，results 仍只含每个节点一个最终结果 |
| 观察 | `execution.goal_recovery` 仅包含 node_id、固定 reason_code 与 attempt；不记录正文、行或权限详情 |
| 开关 | `FF_V2_GOAL_EXECUTION_FEEDBACK_V1`，默认 false；关闭恢复原执行行为；需重启 API |

## 结果与交付

类型化检索故障通过固定安全原因码交给原 Goal Evidence 状态和 Delivery 文案映射。失败结果不带业务载荷，不因恢复成功而跳过 Evidence/Analysis。一次暂时故障恢复成功才可继续原核验；持续失败明确说明检索不可用或超时，不要求用户为基础设施故障改变问题。

语义目标目录继续描述“用户想做什么”，不能因为工具未就绪而强改目标。执行候选与依赖支持来自真实发布清单；不支持的目标留在原 typed status 中。原分析 V2 和报告合同不因同名 capability 而自动成为 Goal V1 的实现。
