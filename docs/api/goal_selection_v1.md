# 原受管计划的 Goal 选择 V1

依据负责人已批准的 [具体合同审阅](../decisions/2026-11-05-governed-goal-selection-review.md)。本节为 Execution 请求及回执；Evidence/Analysis 子集覆盖见同名 `SelectionCoverageContextV1` 的生产者和消费者。共享启用、外发及发布仍需各自授权。

## 不可变父闭包

Query Routing 仅构建一次原完整请求的 RoutePlan、Grant、resolved handoff；`CurrentOrchestrationRuntime.compile_goal_handoff` 复用原编译器产生完整 compilation。选择不裁剪 route/goals、来源或编译结果，不重算一个新父计划，不重新解释模型子问句。初期仅 exact RoutePlanV3 的新请求；pending/previous-pending/checkpoint 和其他版本明确拒绝。所选 Goal 必须属于原知识 domain；已有工具与授权决定其是否可执行。

`app.domain.agent_run.goal_selection` 发布：

- `GoalSelectionRequestV1`，版本 `execution-goal-selection.v1`：原 request/trace、route/grant/compilation ref、非空唯一 selected_goal_ids、真实 dependency_result_refs、可选 gap 和 canonical content_hash。
- route ref 复用原 ID/revision/canonical hash；grant ref 使用原 ID、revision=1、原 grant_hash；compilation 没有独立 ID，因此以 `compilation-{content_hash前24位}`、revision=1、原 content_hash 标识原对象。所有 ref 均复用 `ArtifactRef`。
- `GoalExecutionSelectionBatchV1`，版本 `goal-execution-selection-batch.v1`：沿原 Goal batch 的结果、预算和 lineage 字段，新增 selection_ref、selected_goal_ids、deferred_goal_ids。结果仅覆盖选中且原本 scheduled 的节点，包括依赖阻断结果；旧 full batch 合同不变。
- `GoalSelectionResultV1`，版本 `execution-goal-selection-result.v1`：executed/deferred/blocked Goal ID、原 GoalResultRef、后续充分性/分析/交付引用和 outcome。ready 仅表示选择内目标完成，未选目标仍 deferred。
- `SelectionCoverageContextV1`，版本 `selection-coverage-context.v1`：同一 selection 和原三份 ref、选中 Goal 的原 requirement 对、相同真实依赖引用及 hash。Evidence/Analysis 据此限定子任务覆盖，不能把未选目标补为事实。

## 调度、依赖与失败

`execute_goal_handoff(..., selection=..., dependency_results=...)` 在同一调度器中传递选中 node 集合，不创建第二执行器。原 node.query、requirement、GoalScopeGrant、权限/版本/来源绑定和取消仍逐项校验。未选 capability 不调用 request-bound binder，纯知识选择不能触发业务绑定或查询。选择不改变已发布工具的输出合同。

依赖 refs 只允许原 DAG 声明的前驱。server-only `dependency_results` 必须是原 `GoalToolResultV1`，不能是 Query ViewModel 或模型自报状态；校验请求、actor、release、parent grant、node scope、输出/result hash、有效期及当前 SourceBinding 版本。缺依赖时选中节点 blocked，零业务 IO；拒权仍整体 fail closed。无选中 scheduled 节点时 batch=None，回执不足和 blocked ID 仍明确。

同 selection 的幂等重放先重验授权/来源，避免重复工具执行。完整执行和 selection 不能互相重放以重置预算。旧调用未传 selection 时继续原 full 计划行为；默认关闭时 selection 明确拒绝。

## 预算及恢复

原 compilation.plan 的 `max_calls/max_elapsed_ms` 不变。内部单进程选择复用同请求的 `ExecutionBudgetController`；caller 不得每个子调用 release。原任务终态统一清理 runtime 资源。

持久运行入口使用额外的 server-only `selection_remaining_calls` 和 UTC-aware `selection_deadline`。根任务 store 在调用前原子预留额度，回执后只退明确未用额度；崩溃中的未结算预留继续占用。两参数必须同时给出，剩余额度不超过原 max_calls，期限不晚于原 UTC deadline 和 Grant expiry/revalidate 边界，不允许恢复后延长。每次局部 batch.used_calls 是本次实际用量；整体原子记账由现有根任务存储承担。0额度、少于100ms余量、过期或不完整预算明确拒绝，不重新申请完整预算。

Chat 当前接 exact V3 普通知识问答；catalog/full-text 和 continuation 显式不支持。私有原 subset batch 随任务保存，后续仅从原 DAG 前驱恢复真实 ToolResult/ref，并复查原 scope/type/version；模型观察只有状态与引用，没有 raw batch。依赖是否可用由原工具声明决定，协议替身的 QA→QA 正例不能代表生产工具已支持此组合。

Analysis 按完整原 route 的 Goal 切分原预算，再取选中项的固定份额；相交新集合不能重复分析已处理 Goal，exact 缓存只复用结果。query/gap 文字变化不是新执行或新预算。

关闭开关时，尚未产生子结果的请求恢复原完整 runtime 委托，并立即终结外层工具图；已有子结果时明确 limited，禁止重放整份请求。新历史仍可读取，原父计划和已保存结果不重写。该控制以单 worker 和原 store 原子性为边界，不支持多 worker 竞态。代码存在和本地检查不证明共享进程已加载或真实模型组合验收通过。

正式开关为 `FF_V2_BOUNDED_GOAL_SELECTION_V1` / `FeatureFlags.bounded_goal_selection_v1`，typed default、根 `.env`、example 及两份 YAML 镜像默认关闭；依赖既有 bounded chat、multi-goal execution 和 knowledge semantic analysis。Runtime 与 PlanExecutor 均有关闭边界，入口由根任务注入同一开关，不因合同批准自动启用共享环境。任何隔离真实验证的启用与外发仍受独立授权窗口限制。

Selection 消费者应调用 `GoalSelectionResultV1.require_matches(selection, route, grant=..., compilation=...)`，生产者还可传 batch 复核真实结果引用。该共用校验核对 executed/blocked 恰为选中目标分区、deferred 恰为原未选目标，以及引用的请求、父 Grant、原节点作用域/输出类型；不能只比较 selection_ref 就接受“已完成”声明。Evidence/Analysis 增补版本仍携带相同 context，不能静默按原 full-plan DTO 读取子批次。
