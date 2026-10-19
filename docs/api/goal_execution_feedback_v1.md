# Goal Execution Feedback v1

这是既有 Query Routing/Execution 内部扩展点的行为合同；不增加公开 SSE/DTO 字段，不替代现有 RoutePlan、ExecutionPlan、GoalToolResult 或 Evidence 合同。

## 扩展点

| 项目 | 规则 |
| --- | --- |
| 所属 | Query Routing 复用原纯联网分派；Execution 复用原 Goal 编译器与 PlanExecutor |
| 输入 | 已验证 MultiGoalRouteHandoff、原计划和 Grant、执行器发布清单、原请求预算 |
| 工具元数据 | 可选 `supports_goal_dependencies: bool`；仅精确 true 表示接受依赖；结果绑定开启时还须发布 `dependency_input_types: tuple[str, ...]` 并逐边匹配实际载荷类型 |
| 依赖结果 | 仍由 BoundGoalDependency / GoalResultRef 校验原请求、actor、发布、范围、结果 hash 和有效期 |
| 恢复能力 | 仅已经发布且已授权的 `knowledge_search`；不临时注册工具或换数据源 |
| 可恢复错误 | `RETRIEVAL_BACKEND_UNAVAILABLE`、`RETRIEVAL_TIMEOUT`；`TOOL_TIMEOUT` 仅在共享取消/总期限未触发时 |
| 非恢复终态 | empty、denied、cancelled、未知错误、读取失败、快照/版本变化、业务缺项和证据失败 |
| 次数 | 每请求最多一次额外调用；无富余额度时不重试；为所有尚未执行节点保留初次额度 |
| 时间 | 共用原预算和取消令牌；100ms 退避计入原预算，不重新开始计时 |
| 范围 | 节点、业务查询参数、Goal/Requirement、actor、源、实体、行列政策与版本不变；每次重新校验；新增技术方法选择见下文 |
| 输出 | 原 GoalExecutionBatch；used_calls 真实计入全部尝试，results 仍只含每个节点一个最终结果 |
| 观察 | `execution.goal_recovery` 仅包含 node_id、固定 reason_code、attempt 与 retrieval_mode；不记录正文、行或权限详情 |
| 开关 | `FF_V2_GOAL_EXECUTION_FEEDBACK_V1`，默认 false；关闭恢复原执行行为；需重启 API |

## 结果与交付

类型化检索故障通过固定安全原因码交给原 Goal Evidence 状态和 Delivery 文案映射。失败结果不带业务载荷，不因恢复成功而跳过 Evidence/Analysis。一次暂时故障恢复成功才可继续原核验；持续失败明确说明检索不可用或超时，不要求用户为基础设施故障改变问题。

语义目标目录继续描述“用户想做什么”，不能因为工具未就绪而强改目标。执行候选与依赖支持来自真实发布清单；不支持的目标留在原 typed status 中。原分析 V2 和报告合同不因同名 capability 而自动成为 Goal V1 的实现。

## 2026-10-17：有界方法恢复与目录结果绑定

内部能力 `execution.goal_adaptive_recovery.v1` 由 `FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1`
控制，默认 false，依赖既有执行反馈。GoalNodeInvocation 的 `retrieval_mode` 默认 `default`；
仅发布 `supports_serial_recovery is True` 的知识检索工具在原一次重试中可接收 `serial_resources`。
KnowledgeSearchTool 按原资料源顺序串行读取，同一查询、快照、授权及预算不变；仍执行实时访问、
重排输入及证据入口检查。关闭新旗恢复原样重试，不取消原失败停止条件。

内部能力 `execution.goal_result_binding.v1` 由 `FF_V2_GOAL_RESULT_BINDING_V1` 控制，默认 false，
依赖执行反馈和文档目录。编译器只能将候选收窄为 unavailable，不能扩权；发布声明、编译类型及
请求绑定后的工具元数据必须一致。BoundGoalDependency 仍携带原引用及载荷，并增加原结果的
source_versions；构造时校验引用和载荷 hash，调度时核对身份、范围、结果种类及有效期。

首个生产消费者是 GoalKnowledgeSearchTool，接受 `document_catalog.v1`，按目录 identity 中的
库、文档、Release、revision、content_hash 等身份与消费者当前绑定身份和版本逐项匹配。
向检索传递的内部 `document_selection` 为库 ID → 一个文档 ID；它不是新 Grant 或新的 Query。
空选择、越界选择在 embedding/后台读取前停止；检索结果也须属于选定文档，不能返回其它资料。
当前每库仅支持一个精确文档等值过滤，多个文档返回 `DEPENDENCY_DOCUMENT_CARDINALITY_UNSUPPORTED`，
错误类型/身份/版本则阻止依赖目标。上游失败或空结果阻止依赖，独立目标继续；权限失败终止全请求。
关闭新旗撤下知识工具的依赖消费，保留原独立检索。两项新旗均需 API 重启，无数据库迁移或公开 SSE 变化。

注册与回退详见 [Execution ADR](../decisions/2026-10-17-goal-execution-contract-recovery-binding-v1.md)。
