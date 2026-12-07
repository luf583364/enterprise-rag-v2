# 原受管计划内的知识节点选择：具体合同审阅

状态：负责人已于2026-11-05明确批准按本合同继续实施。批准不包含共享启用、模型费用、知识库发布、权限扩大或切流；真实验证另有独立限时授权。依据本轮 A6 实施中发现的真实接缝。

## 需要决定的行为

允许在**同一份原 RoutePlan、Grant、resolved handoff 和执行 compilation**中，仅执行模型选中的、已获授权的知识 Goal；未选业务 Goal 明确为 deferred，不重新理解整份原问题，也不把模型改写的子问题当成新的执行授权。

没有该接缝时，当前 `CurrentOrchestrationRuntime.execute_goal_handoff` 编译全部 route.goals，`PlanExecutor.execute_goals` 执行整份 compilation；现有 recovery 只处理同一 knowledge_search 节点失败/超时，不能承担任意子 Goal 选择。`build_goal_analysis_request` 也按全部原 Goal 构建覆盖范围。过滤原 route.goals、重算 hash、拼一个新 Grant 或用月度表格冒充原 GoalResult 都不可接受。

## 最小合同差异

原 RoutePlan、Grant、QueryEnvelope、CitationItem 和已核验事实合同均保持不可变。新增一个 Execution 请求和一个选择回执；Evidence/Analysis 只添加精确子集覆盖上下文。

```text
GoalSelectionRequestV1
  schema_version: execution-goal-selection.v1
  request_id / trace_id
  parent_route_ref: 原 RoutePlan ID + revision + canonical hash
  parent_grant_ref: 原 Grant ID + revision/hash
  parent_compilation_ref: 原 compilation/plan ID + canonical hash
  selected_goal_ids: 非空、唯一、原计划 Goal ID 的真子集或全集
  dependency_result_refs: 原计划中真实已完成 GoalResult 的版本/hash 引用
  gap: 可选的未满足要求说明，不是事实或权限

GoalSelectionResultV1
  selection_ref
  executed_goal_ids / deferred_goal_ids / blocked_goal_ids
  tool_result_refs: 复用原 ToolResultEnvelope/GoalToolResult
  sufficiency_ref / verified_analysis_refs / delivery_refs
  outcome: ready | partial | insufficient | refused | failed

SelectionCoverageContextV1（Evidence/Analysis 的增补输入）
  selection_ref
  parent_route_ref / parent_grant_ref
  requirement_refs: 仅来自 selected_goal_ids 的原要求
  dependency_result_refs: 与 Execution 相同的真实依赖
```

字段最终命名可沿仓库现有 ref 类型统一，语义不得放宽。不得增加模型自报已完成、任意新 source/entity/field、原始业务行或第二套引用映射。

## 生产者和消费者

1. 原 Query Routing 只建立一次完整请求的 RoutePlan/Grant/handoff；传给现有 bounded Execution，不能由外层模型覆盖原 effective_query 的全局条件。
2. `CurrentOrchestrationRuntime` / `MultiGoalExecutionPlanCompiler` / `PlanExecutor` 按选择从原 compilation 提取可运行节点和原 scope binding，不重新授权或重规划来源。
3. 缺少依赖时返回 blocked；已完成依赖只能解析原真实 GoalResultRef。`fixed_monthly_query` 的另一份 view/table 不等于这些依赖。
4. 原 Evidence/Goal analysis handoff 消费 selection 覆盖范围，未选 Goal 不计作“知识子任务失败”；原整份任务仍保持未完成要求。
5. Delivery 只汇合已验证内容与原 citation/file identity。主模型只接收原结果引用、状态和覆盖缺口，不新增企业事实外发。

## 验证与回退

- 原计划混合知识/业务，选择知识时业务 IO 为零，完成知识后保留业务 deferred。
- 用户原始时间、主体、否定、来源选择和权限不可因子问题改写而丢失；撤权、版本变化、过期、取消均停止。
- 依赖缺失/错误 hash/跨请求结果不能执行；同 scope 的合法已完成依赖可复用。
- Evidence/Analysis 按选择内原 requirement 核验，不把未执行目标补成事实；整体完成仍核对全部原要求。
- 流式、终态、历史、复制、文件与当前 A1–A5 修复兼容。
- 作为独立启用的接线，需默认关闭的正式开关、根 `.env` 与 example/YAML 镜像、真实运行边界及关闭/回退测试；批准实施不自动批准共享开启。
- 关闭恢复既有完整 runtime 委托；新旧历史读取保留。上线前另做原门禁和加载验收。

## 当前启用边界

本合同已批准实施，`FF_V2_BOUNDED_GOAL_SELECTION_V1` 仍为 false；不因批准合同自动开启共享运行。知识工具的 query/gap 不能覆盖原要求。当前 Chat 仅接 exact V3 的普通知识问答选择；catalog、full-text、续问版本明确不支持。Runtime 的依赖输入只按原工具已声明的类型接收，不能把 QA 摘录当作 catalog；外层月度查询 View 也不能冒充原业务 GoalResult。

这些限制作为当前实现边界记录，不新增审批。上线、真实组合验证与知识库发布仍分别遵守原授权和门禁。
