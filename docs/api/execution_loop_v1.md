# Execution Loop v1（Batch 1 冻结）

状态：2026-10-21 负责人已确认 Batch 1 冻结合同；其后 Batch 0–8 的核心循环与入口接线已完成，主开关保持关闭。
2026-10-22 当前证据见综合执行方案 §18–19；真实业务请求/Observation 绑定与真实模型/业务验收仍未完成，本文 V1 限制未放宽。
所属层：Execution。扩展点：`execution.dynamic_analysis.v1`。
实施边界见 [ADR](../decisions/2026-10-21-dynamic-analysis-agent-v1.md)。

## 输入与输出

| 合同 | 关键内容 | 信任边界 |
| --- | --- | --- |
| ExecutionLoopAnchorV1 | 原 RequestRef、root PlanRef、Directive ref、ScopeGrantRef、RuntimeLineageRefV1；AgentExecutionBudget、模型/并发/补查上限、started_at/deadline_at | 只能由服务器从真实原始授权和版本构造；不能从模型接收 |
| GovernedQueryCandidateV1 | candidate_id、aggregate/timeseries、MetricRefV2、DimensionRefV2、整月日期窗口 | 不可信逻辑候选；不包含 SQL/物理字段/权限；Batch 2 解析获准目录并检查原范围 |
| ExecutionStepProposalV1 | 一步 execute/finish/clarify、当前可独立执行的 queries、已看到的 Observation refs、必要 missing_slots | 禁止 future_steps/完整预设 DAG；第二步以后必须确认观察引用；禁止权限、预算、充分性声明 |
| SafeToolObservationV1 | 原 ToolResultV2 ref、Step、安全状态、data_origin、有限整月窗口数值、固定 analysis_planning 用途 | 非 Evidence；v1 仅可信合成数据可带数值；真实业务点被拒绝，元数据仍须网络授权 |
| ExecutionPlannerRequestV1 | Anchor/Directive/获准目录 refs、step_index、实际安全 Observations、累计预算、固定 analysis_planning 用途 | Execution 的规划端口输入，不是可直接发送云端的提示词；原 Resolver/网络门禁继续约束 refs 解析与实际模型输入 |
| ExecutionLoopBudgetSnapshotV1 | 复用 ExecutionBudgetSnapshot，增加 model_steps_used/evidence_replans_used | 累计使用量不倒退；调用、时间和按工具计数闭合 |
| ExecutionStepReceiptV1 | Proposal ref、真实 child PlanRef/BatchV2 ref、同 Request/Grant/lineage、query fingerprints、执行/复用状态、累计预算 | 保留实际子计划身份；不能把子结果改挂 root Plan |
| ExecutionLoopReceiptV1 | Anchor、按序 StepReceipt、最终累计预算、类型化 stop_reason | 完成不代表证据充分；不是 BatchV2 的替代别名 |

所有合同冻结、extra forbid；制品 refs 使用既有 VersionedArtifactRefV1，hash 使用 canonical_sha256。
仅新合同 revision 1 有效；当前状态及历史对象不补字段、不重新封 hash。
shared-types 镜像复用既有 Request/Plan/Scope/Metric/Dimension/Runtime refs，不新增权限体系。
ObservationMetricPointV1 与候选共用 `period_start` / `period_end_exclusive` 的整月窗口校验：
单月点覆盖一个月，全年/半年 aggregate 点覆盖多个完整月份，不能把年度合计伪标为某月。
数值保留 Decimal 字符串/null；同一 Observation 的指标 ID/版本及起止期间组合唯一。

## 不变量与待运行时执行的检查

纯合同已校验：日期整月/有序、字段白名单、action/queries/missing_slots 一致、引用 schema/唯一性、
后续 Proposal 不能缺观察引用、作用域/route/lineage 恒定、Step 顺序、预算累计及上限、
reuse 的原成功 Step/Plan/Batch/指纹恒定且不增加物理调用数。日期不接受时间戳或布尔值的隐式转换。
`require_step_batch` 再校原 BatchV2，拒绝不同 Plan 的 Batch 和篡改 ToolResult 对应关系。
第二步起必须传入 `previous_budget`，非 reuse 的累计调用增量必须等于解析后 child Batch 的 `budget_usage.used_calls`；
reuse 增量为零。BatchV2 保留**本次 child dispatch 用量**，LoopSnapshot 才保存跨 Step 累计值；
不能将根累计调用数塞回受 child Plan 上限约束的 BatchV2。真实按工具归属仍须由后续同一 Controller 和受校验 Plan 证明。

`ExecutionStepPlannerV1.propose_next(request, cancellation=...)` 是唯一冻结的规划协议，无实现、无提供方绑定。
`require_planner_response` 要求 Proposal 的 step_index 与 Observation refs（包含 hash、顺序）精确匹配实际 Request；
Request 第一轮无观察，后续轮包含上一完成 Step 的观察，不能带未来 Step 或新的权限正文。

以下属于后续接线强制门禁，**DTO 本身不产生这些能力或许可**：

1. 从 ArtifactResolver 解析所有精确 refs，再验证 ID/schema/revision/hash、当前授权及失效状态。
2. 校验候选 Metric/Dimension/时间属于原 Directive、Grant、FieldPolicy 与版本目录。
   首版只开放已批准销售额/订单数/月维度；不因 DTO 能表示其他 semantic ID 就放行它。
3. 调用上述精确 Request/Proposal 校验，并从实际工具结果构造 Request；解析 Anchor 后核对原 Directive、目录、预算及来源，
   不能仅因模型填了某个 ref 或合同 helper 通过，就认为它已经看过真实查询结果。
4. 模型调用开始时间晚于前一工具完成和观察投影；下一次实际参数由该次模型 Proposal 产生。
   同题不同首次结果导致不同实际后续动作，才能证明结果驱动。
5. 由可信合成 producer/profile 及原 ToolResult 证实 synthetic，不能以该字段自证。
   经过现有模型用途与网络来源策略；拒绝时不向 answer 或其他提供方回退。
6. 编译器继续产生既有 ExecutionPlan、QuerySpec、参数、Control；所有实际结果经原 BatchV2 校验。
   LoopReceipt 在 Batch 5 通过明确适配交给 Evidence，不注册第二个执行权威。

比较仍由多个获准期间输入和 Analysis 的确定性算子表达；v1 不新增执行侧比较计算。
空结果不补零，未支持维度按当前规则拒绝或澄清；LLM 不计算最终数值或建立因果结论。

## 预算接口与退出

`ExecutionLoopBudgetPortV1` 冻结最小接口：

- `execution`：同一个现有 ExecutionBudgetController；不是每个 Step 的新实例。
- `reserve_model_step()`：每次实际模型调用前原子计数，失败/重试不退还。
- `remaining_elapsed_ms()`：从原绝对 deadline 派生，不重置计时起点。
- `snapshot()`：返回相同预算权威的累计快照。

调度器后续注入此实例，继续用既有 reserve/complete/cancel 和同一个 ExecutionCancellation。
并发许可在原 Run 内共享；所有查询重试和 Evidence Delta 都受原总额限制。
累计 active 快照受原 `deadline_at-started_at` 限制，即使它比 max_elapsed_ms 更短；
终态 limited/cancelled 可诚实保留超时后的实际耗时，不钳制耗时冒充成功。
终态不得再启动模型/工具 Step、恢复 active 或增加调用/补查计数，也不能报告 completed/clarification_required。
本批仅定义接口，不实现 controller wrapper、Semaphore、模型适配器或 Agent Loop。

stop_reason 白名单：completed、clarification_required、no_authorized_tools、budget_exhausted、
cancelled、authorization_revoked、no_progress、planner_unavailable、invalid_proposal、tool_failed。
无新工具 dispatch 的缓存复用仍消耗模型步数；复用只限当前请求、同规范指纹及当前有效权限。

## 兼容、可观测与关闭

保留现有 root AgentRunStateV4/reducer、BatchV2 和同 Plan retry 语义。
运行制品存于原 request-scoped Artifact 边界；不添加会话表、持久事件流或对外新端点。
普通 SSE/Trace 不发送 Proposal、Observation、完整回执、SQL、原始业务数据或模型推理。
未改事件字段，因此本批不扩 SSE union/Parser；将来改事件时执行 AGENTS 五处同步门禁。

主开关预留 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1`，尚未注册/启用。
首次运行接线同批完成全部配置镜像、开关守卫和 disabled 兼容验证。
本批可撤去新合同及单行 shared export；既有运行路径和已存历史不依赖这些定义。

## Batch 2：候选编译与物理查询身份

`application/governed_analytics_execution_v2.py` 的纯 `compile_governed_query_candidate_v1` 接受原服务器解析的
ExecutionInputV2、候选、原目录/精确 closure、独立 child input ID 和服务器时钟，返回原 InputV2/ExecutionPlan。
它不解析存储、调用模型或执行查询，不建立第二套 SQL 编译器，也未接入 Container。

- 重验候选与完整原 Input，拒绝 model_copy 绕过；原指标与维度 refs（含版本）必须精确相等且限于销售额/订单数/月。
- 同时保留原 Directive 明确时间范围和原 QuerySpec 范围，候选只能落在二者交集；不能根据 Profile 补出更宽时间。
- 拒绝过期、尚未生效或到达 authorization_revalidate_at 的 Grant；正式执行仍须当前权限重验，纯编译成功不是执行许可。
- 保持原 Request/Route/Directive/Grant/Runtime 和 Profile/SourceBinding/DQ/Row/Field refs，编译后目录完整 ref 必须与原输入相同。
- 使用原 `select_lf_metric_request` 映射及 `compile_governed_lf_analytics_execution_v2` 生成完整闭包，未改变精确语义校验。
  原单指标目标不能切换另一指标；多指标 root 的子 Directive 语义尚未冻结，不以 subset 放宽代替。
- aggregate/timeseries 都取既有月度事实；原 Proposal 保留消费意图，Analysis 再做期间求和，不能把月序列伪称为 Execution 产生的全年单点。

`governed_analytics_query_fingerprint_v1` 从重验后的 Input 生成物理查询指纹，绑定模板/目录、指标与维度定义、
实际日期参数、来源/Profile/Binding/DQ、Grant、Row/Field、结果 schema/预算/时区及 runtime lineage。
排除 candidate/step/input/spec/parameter-binding 的随机调度 ID；相同物理查询在 aggregate/timeseries 之间可共享执行结果。
指纹不授予跨请求缓存权，复用仍限原 Run、同原授权且经过当前权限重验；本批仅提供身份函数，不实现缓存。

前置权限链继续复用 `CurrentDataQueryRuleAccess`：运行接线须先验证白名单和当前会话/角色/规则/revision，再做可能触发 Oracle schema preflight 的 closure resolve。
本批不修改既有权限服务、不增加 admin 特例，不将未执行的运行检查算成本批证明。

## Batch 3：独立用途和精确合成输入接线

获准范围及完整输入合同见 [合成规划建议](../decisions/2026-10-21-analysis-planning-synthetic-input-proposal.md)。
`DynamicAnalysisStepPlannerV1` 实现上述规划 Protocol：仅在原 published scope 内用 `analysis_planning` 做一次 complete，
失败/错误 JSON 仍计调用尝试；严格拒绝重复键、非有限数字、未来 DAG、额外字段或错误观察引用，不修 JSON、不重试、不 fallback。
它返回候选且不执行工具；取消前/后、原绝对期限和终态预算均检查，底层在途调用仍依原传输 timeout。

`BuiltinSyntheticSalesProducer` 不接收行/快照/loader；固定内置场景实际执行原 QuerySpec 后，
用既有月度映射构造 ToolResultV2，再从实际 payload 投影 points/单位，保留来源限制。
producer/result/Observation/Anchor 经原 ArtifactResolver 精确存取，当前 issued ledger 与 hash 双核对；
证明复验不产生新结果或写 Artifact。合成 proof 不是 Evidence，也不能被当正式销售结果。

`ExecutionPlanningModelScope` 从精确原 Input/Anchor/目录、实际 Observation 构造白名单 prompt 和固定期限许可，
Scope 为请求局部 ContextVar，既有短期记忆仍只在 Query Routing 读取；不重放业务历史或发送原始问题。
每次模型来源复验实际签发制品、原 Request/Grant/lineage，原 API 再检查 owned session、当前 registry 和查询规则。
网络许可绑定完整 prompt 及实际目的地，secret/HTTP 前均复验，并在原事务记录哈希证明，审计失败阻断。

同一个主开关已完整登记：`FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 代码/示例默认 false，根 `.env`/local YAML true。
关闭并重启保留旧聊天路径；无明确 planning 发布绑定仍不可调用，不自动从 answer 选模型或激活。
本地替身传输与兼容测试见综合方案 18.7，真实模型动态里程碑 A/B 尚未通过；后续共享预算、Driver 和多 Batch Evidence 不因本批绿测而自动成立。

## Batch 4：共享调度与业务适配边界

`ExecutionLoopBudgetV1` 在所有 Step 注入同一个原 `ExecutionBudgetController`，实际工具注册、
ScopeGrant/ExecutionControlContext 校验和调度继续由原 `CurrentOrchestrationRuntime` / `PlanExecutor` 负责。
原 `ExecutionNode` 是类型化工具调用，不另建 Tool Registry 或 ToolCall 系统；`ToolResultEnvelopeV2`
和安全 Observation 的身份、状态、累计预算、取消与终止规则不依赖 LF 的 SQL 或指标值。

`DynamicAnalysisExecutionLoopV1` 只编排当前一步，持有 root 身份并核对原回执。业务编译和候选回验通过
`compile_step` / `validate_step` 注入；后者必须对实际 typed 输入重算物理指纹，不能由模型提交。
原 Resolver 的精确 codec/stage/Grant 继续约束制品存取，回调不授予工具注册或扩大权限的能力。
同一步各节点使用各自的 typed Input 与 Control，仍只产生一份真实 Plan/Batch。

LF 专用部分集中在既有 `governed_analytics_execution_v2.py`：候选编译、原指标/维度版本与期间回验、
源绑定和物理查询指纹；`BuiltinSyntheticSalesProducer` 与 `ExecutionPlanningModelScope` 是当前
合成销售验证适配器。当前 Proposal 的月度候选、catalog 与 Observation points 是获准分析输入形状，
不是已经开放的任意工具参数/业务文本外发通道。未来能力仍需其既有工具版本、授权和安全投影准入；
本轮不增加跨域编排或 ERP/MES/OA 适配器，也不建立第二个循环。

本地真实原传输至调度替身检查已通过，未完成真实规划模型验收；同一主开关和撤回方式不变。
多来源 Evidence 交接按[已批准兼容提案](../decisions/2026-10-21-execution-loop-evidence-compatibility-proposal.md)
继续，不能将 SafeObservation 直接当 Evidence，亦不修改合成源的未知水位。

## Batch 5：精确来源与原下游兼容

`ExecutionLoopEvidenceInputV1` 由 Execution 封存 root Request/Plan/Input/QuerySpec/Directive/Grant/Runtime、
实际 LoopReceipt，以及按原执行顺序排列的 child Step/Plan/Batch 和每个节点 Input/QuerySpec/Control refs。
只有 `completed` 且所有实际来源完整成功的 Loop 可交接；复用指向原实际 Step，不制造新 Batch。
`build_execution_loop_evidence_input_v1` 复验当前控制；Evidence adapter 不读取 Control，
通过原 Resolver 的受控读取权限核对交接清单、原批次和输入，不重新执行查询。

`GovernedEvidenceBundleV3` 保留全部 `original_items`，独立记录首次实际成功事实的选择及 alias。
同口径、同月、同值只计算一次，所有 alias 的限制与警告继续保留；异值、未知或不同水位拒绝。
manifest 的 `root_query_spec_ref` 必须由实际 root Input 取得；内嵌 `root_query_spec` 与该 ref 精确匹配，
联合 coverage 根据原目标判断，
不能因只查到十月就将全年需求缩成十月。`AnalysisInputV3` 只接受其精确 BundleV3/DecisionV3。
该 Input 对所有 original_items（包括未选 alias）复验原 Directive 的主体，不能让去重隐藏来源错配。

原 SnapshotV3、AnalysisOutputV2、DeliveryPlanV2、AnswerViewV2 和 ReportSnapshotV4 保留版本。
已有报告中间封装 SnapshotV2、HistoricalAnalysisArtifactV1 同样只做精确版本兼容与深度重验，
不新增报告体系。旧输入/证据/引用/hash 保持；新旧错配或未知版本拒绝。
V4 state 只新增 Execution-owned、首次设置后不可覆盖的 handoff ref；缺该 ref 的 V4 和所有 V3 state
仍仅接受旧 Evidence/Input 分支。本批没有新增动态 Delta 恢复。

同一组原 Evidence/Analysis/Delivery 节点根据受控 handoff 分派，原无 handoff 路径保持。
普通聊天 Execution 的动态装配仍待后续批次；现有代码/本地节点测试不代表 API 已切换。
没有新增 SSE 字段、数据库迁移、功能开关或外发许可；前端继续消费原 AnswerViewV2。


## D1 local business projection extension (engineering approved, rollout disabled)

Loop V1 schemas, proposal refs and receipts remain unchanged. Business observations in
`SafeToolObservationV1` still cannot contain points. A transient Execution-owned
`BusinessPlanningObservationV1` is constructed from the actual registered step result:
`schema_version`, `observation_ref` (the opaque original V1 observation reference),
`result_hash`, `status`, `points` (existing metric/version, whole-month start/end-exclusive,
finite Decimal or null, unit). Only sales_amount_total or sales_order_count, one metric,
sales_month, and at most 120 points across a request are supported.

The existing Loop passes value-free observations. Its existing planner's prompt builder
resolves the server-issued projection under a current local input approval; output remains
ExecutionStepProposalV1 with acknowledgments of those same V1 observation refs. No model
may submit a projection or alter QuerySpec, ScopeGrant, source/version or Evidence watermarks.
Original ToolResults still enter the original Evidence pipeline. Projection schemas are not
SSE events, verified answers or stored permission tokens. Shared types mirror the extension.

BusinessPlanningInputAuthority has no default production implementation. The server chat
request scope requires its admission before source preflight, then checks its current exact
approval at scope preparation and each call. Missing authority/flag/approval is an explicit
refusal, never fallback to a fixed chain reported as successful dynamic execution.
