# Goal Execution 合同、有界恢复与结果绑定 v1

状态：负责人明确要求执行 EX-1～EX-3 优化清单。本 ADR 记录现有 Execution 内部扩展，
不改变五层之间的合同、业务字段语义、公开 Chat/SSE 或发布门禁。

## 依据与选择

现有 PlanExecutor 已有一次请求级暂时故障重试，但会重放相同的资源并发方法；
编译器只检查 supports_goal_dependencies，无法判断上一步的载荷类型是否被工具接受；
生产 GoalKnowledgeSearchTool 明确拒绝依赖结果。复用这些实现，补齐实际参数消费，
不新增调度器、模型工具循环或结果存储。

## 内部合同

1. 工具可发布 `dependency_input_types: tuple[str, ...]`。结果绑定开启时，依赖工具必须
   同时明确支持依赖并发布接受的载荷种类；编译器逐边核对生产者 output_type，执行时重验。
   请求绑定后的工具不得改变发布的依赖类型、依赖支持或恢复支持声明。
2. GoalNodeInvocation 增加内部 `retrieval_mode=default|serial_resources`，默认行为不变。
   只有 knowledge_search 明确发布串行恢复支持且恢复旗开启时，调度器可在原暂时错误的
   一次重试中选择 serial_resources。节点、原 query、Grant、版本、源、行列和日期不变。
   原总预算、取消、100ms 退避和每请求一次恢复继续生效；空结果、未知错误、权限或证据失败不恢复。
3. 文档目录到检索只读取 DocumentCatalogPayloadV1.items[].identity 的 kb/document/revision/hash。
   必须与消费者已绑定的当前 Release 文档身份完全一致，并在消费者的原授权源和文档集合内。
   目录不能新增来源，内容不作为指令或新的用户 Query。空目录阻止依赖执行。
4. 当前检索过滤合同仅支持每库一个 file_id 等值条件，因此每个消费者库最多接收一个目录身份；
   多个目录可合并相同身份，冲突或多个文档明确返回 DEPENDENCY_DOCUMENT_CARDINALITY_UNSUPPORTED。
   不把空集合解释成全库，也不静默截断。未提供依赖的普通知识检索保持原行为。
5. 检索消费内部文档选择参数，只能收窄读取目标；首次读取、重排和证据入口继续原快照/授权重验。
   原 GoalKnowledgeScopeV1 和 Grant 不修改。返回结果必须属于选定文档，仍经原 Membership/Evidence/Analysis。
6. 引用继续使用原 GoalResultRefV1 / BoundGoalDependency 的请求、actor、release、范围 hash、载荷 hash 和到期校验。
   上游失败或无可用载荷阻止依赖步骤，独立成功结果保留；授权失败仍终止整份请求并抑制载荷。

## 配置与回退

- `FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1`：默认 false；依赖 goal_execution_feedback_v1。
  关闭恢复原来的并发方法原样重试，不放宽任何权限或证据校验。
- `FF_V2_GOAL_RESULT_BINDING_V1`：默认 false；依赖 goal_execution_feedback_v1 和 kb_document_catalog_goal_v1。
  关闭撤下知识检索工具的目录依赖消费能力，保留原独立知识查询及原依赖调度。
- 两旗在根 .env / local YAML 为本地验证 true，example 两面 false；需重启 API。
  无数据库迁移、新依赖、生产切流或远端模型请求。代码回退仅撤本批增量，不能覆盖已有脏工作区。

## 验证要求

覆盖默认关闭/四面配置、发布元数据不符、错误载荷类型、错误参数、跨请求/源/文档/版本/载荷/过期、
真实知识适配器消费目录字段、串行恢复实际调度、总预算/取消/撤权、持续失败、独立目标部分成功。
生产实现与合成数据的链路验证不等于真实提供商或公司资料业务验收。
