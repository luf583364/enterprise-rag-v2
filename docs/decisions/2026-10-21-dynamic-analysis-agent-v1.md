# Dynamic Analysis Agent V1：Batch 0–1 冻结边界

最新状态（2026-10-21）：负责人已确认 Batch 1，授权 Batch 2 开始，并取消后续逐批等待确认。
技术门禁通过后连续推进；新业务语义、跨层合同、扩大外发、破坏性操作、索引激活和生产发布仍须确认。
下文 Batch 0–1 的范围记录保留；Batch 2 增补见文末及同一综合方案。

日期：2026-10-21，Asia/Shanghai。负责人已通过真实代码审计，批准 Batch 0–8 总体方向，
并明确本次只实施 Batch 0 剩余基线与 Batch 1 合同冻结，交付后停止等待确认。
持续目标及状态统一维护在[综合执行方案第 18 节](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md#18-dynamic-analysis-agent-v1-2026-10-21)。

## 授权与本次完成定义

- 主功能优先，保持 Query Routing → Execution → Evidence → Analysis → Delivery。
- 核心能力是模型读取第一次实际结果的安全 Observation 后，再提出下一步实际动作。
  固定 DAG、预先生成所有查询、宿主按结果阈值选择预设分支都不算该能力。
- 复用 ExecutionPlan、PlanExecutor、AgentRunState、Evidence、VerifiedClaimV2、DataView、
  Delivery、AnswerViewModelV2、ReportSnapshotV4；不增加平行主链、事件存储或报表系统。
- 首版规划目录仅考虑已批准的销售额、订单数与月维度；客户和商品不在当前开放范围。
- 保持真实 Oracle 结果不外发。规划模型与 answer 分开管理，不继承聊天模型选择或外发许可。
- 最多一个动态执行主开关，不按 Batch 建切换体系。本次不注册或启用运行能力。
- 不改前端视觉、SSE 事件、数据库、索引或模型绑定；回答继续无外气泡。
- 不提交、推送、发布，不做 Shadow、旁路、灰度、回滚演练或独立验证平台。

## 两个独立里程碑

**A：合成数据驱动的真实动态 Agent Loop。** 使用明确获准的规划模型、服务端证实的合成数据，
同一问题与相同初始目录下，仅改变首次工具结果，模型实际提出不同后续调用或结束。
必须记录首次结果/Observation hash、模型请求次序、候选、实际执行回执及累计预算。
模型的第二次请求只能在第一次工具完成后发出；不把宿主 if 分支或替身返回计为真实模型证据。
简单事实允许一轮结束，不强迫所有问题多 Step。

**B：获准真实业务数据端到端分析与自适应交付。** 在模型用途、输入来源和数据外发均获准后，
通过相同主链完成 Evidence、Analysis、聊天、历史和报告一致性验收。A 通过不自动批准 B。
没有可用本地模型且 Oracle 数据不外发时，B 保持待批准/待验证。

## 唯一扩展点与已有硬约束

扩展点为 Execution 内部 `execution.dynamic_analysis.v1`（本批仅冻结名称，未注册）。
由协议/依赖注入选择规划器，底层仍使用同一 CurrentOrchestrationRuntime 和 PlanExecutor。
Query Routing 只给目标与原授权；Analysis/Delivery 不调用新工具。

现有硬约束不放宽：

1. BatchV2 中每个 ToolResult 的 PlanRef 必须与该 Batch 完全一致。
2. 同 Plan 的 `parent_context` 重试不能冒充新子 Plan 绑定。
3. V4 继续复用 V3 reducer：只有正式 Evidence Delta 能推进宏状态的 Plan/Input/Control refs。
4. 内部 Step 使用独立受校验子计划；LoopReceipt 保留各自准确 Batch/Plan refs，不拼装伪 root Batch。
5. 本批 LoopReceipt 尚不是 LF Evidence 节点可接受的输入。Batch 5 必须显式适配多 Batch 准入，
   不得以“DTO 已存在”宣布主链接通；不在本批注册 Artifact codecs 或放宽 resolver 权限。

## 冻结合同

规范见 [Execution Loop v1](../api/execution_loop_v1.md)，Python 位于
`apps/api/app/domain/agent_run/execution_loop.py`，传输镜像位于
`packages/shared-types/src/execution-loop.ts`。

- Anchor 复用原 Request/Plan/Directive/Grant/Runtime refs，并冻结服务器预算与截止时间。
- PlannerRequest/ExecutionStepPlannerV1 冻结规划 DI 输入与协议；只传获准 refs、实际安全观察和累计预算，
  Proposal 必须精确回绑该次输入。协议没有实现，不代表规划模型已注册或获准调用。
- Proposal 只提出当前一步的逻辑查询、finish 或 clarify；后续步必须确认实际收到的 Observation refs。
  不接受 SQL、物理字段、权限、预算或 Evidence 充分性声明。它仍是不可信候选，不是执行许可。
- Observation 不承载任意自由文本或原始行。v1 数值仅用于服务端证明的合成数据；
  governed_business 不得携带 points，连状态/元数据也不能跳过现有模型来源策略。
- StepReceipt 保留真实子 Batch 引用、规范查询指纹及累计预算；安全复用引用原成功执行，
  不制造新 ToolResult、不新增物理工具调用计数。解析 child Batch 后核对每步增量，防止两次执行都填累计一次。
- LoopReceipt 只表达执行终态与 lineage；completed 不等于 Evidence sufficient。

## 统一预算与查询身份

后续 Batch 4 必须修正重复调度器调用时重新 new budget 的路径。本批冻结约束，不宣称已修复。
Execution 内所有 Step 及最多一次 Evidence Delta 共享同一个现有 ExecutionBudgetController、
绝对 deadline 和 ExecutionCancellation；规划模型调用/重试也消耗同一总时限并单独计 Step。
工具失败/超时不退还调用数；缓存命中不新增物理调用，但对应模型决策仍计 Step。
并发许可属于同一 Run，不能在新 Step 重新获得全部许可后绕过已在途限制。

预算具体值由服务端现有约束及后续实测决定，不硬编码需求示例的 3/8/3。
Anchor 必须显式携带实际值，不能由模型返回值覆盖。模型等待、校验、查询及补查共享绝对截止时间。
child Batch 的用量保持本次 dispatch 语义，跨 Step 累计值只放在 LoopSnapshot。
短 deadline 同样约束 active 快照；失败终态保留真实超时耗时，但不可继续调度或恢复成功状态。

规范查询指纹由服务器产生，至少绑定规范化 QuerySpec/参数、指标口径、来源/数据版本、
Grant、行列策略、结果 Schema。排除仅调度用的随机 ID；保留会改变结果或权限的全部信息。
同一请求只用一份已完成查询映射；复用前重验当前授权与来源版本，不能跨用户/来源复用。

## 模型、失败及开关

独立用途保留名 `analysis_planning`；本批仅合同声明，不扩大 ModelPurpose 枚举或配置模型。
Batch 3 必须经过现有模型准入/网络策略，禁止回退到 answer、包装成用户文本或换源绕过拒绝。
合成标签不是授权：构造 Observation 前须从可信 producer/profile 和实际结果引用证实来源，
模型自报 synthetic、客户端 DTO 或日志文字都不能作为证明。真实数据的未来输入许可另行确认。

唯一预留主开关：`FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1`。本批无运行边界，不放空开关到配置中。
Batch 3–4 首次装配时同批补齐 typed/default false、root .env 中文注释及本机意图、example false、
两份 YAML 镜像、真实守卫、关闭兼容测试。开关不能跳过任何数据控制。

无模型/非法候选/无授权工具/预算耗尽/取消/撤权/无增益重复/工具失败必须显式收口；
不得无限重试或静默换旧链。普通 Trace/SSE 仅显示安全进度与原因，不含规划推理、SQL、业务行。

## 本批验证和撤回

合同测试只证明 DTO、引用与预算不变量；没有规划器或循环实现，不计里程碑 A/B 通过。
保留并复验旧 BatchV2、AgentRunStateV3/V4 的拒绝与兼容测试，不修改冻结评测。
本批无 SSE 字段变更，新内部合同不会出现在现有事件解析器中。

撤回只移除本批新合同文件及 shared-types 的单行 export，并精确撤销本批 resolver diff；
保留其他未提交修改、正常日志与测试证据。不整库 restore/reset，不删除数据或重建索引。
本批不需要重启 API，当前运行进程尚未加载 resolver 修补，真实浏览器复验留待获准加载后进行。

## Batch 2 增补：复用原受控编译器

在原 Execution 编译模块中增加候选适配器和物理查询指纹，属于已批准 `execution.dynamic_analysis.v1` 内部纯编译边界。
未创建新 DTO、对外路由、模型用途、配置开关或第二套目录/SQL；B1 协议和五层职责不变。

真实缺口有两项：原编译器不检查候选时间包含于原 Directive/QuerySpec，旧 node.inputs 指纹看不到 typed 日期参数。
新适配器补交集检查，仍要求原单 metric/dimension refs 精确相等，完整 closure、Grant 和 catalog ref 不可替换。
新指纹按实际查询/参数/来源/权限计算，排除随机制品 ID。aggregate 仍取月度源事实，期间求和归 Analysis。

现有 SQL 白名单、参数绑定、scope binding/control、当前权限重验及 Evidence 准入继续为后续运行的必要条件；
本批纯编译测试不代表动态调用、模型许可、真实业务验收或比较 Goal 接线已经完成。
关闭/撤回时仅去掉这两个未注册函数、导入/导出和新增定向测试，原所有编译器调用点不变。

## Batch 3–5 增补：连续推进与循环复用边界

独立 planning 用途、精确合成许可及共享预算/结果驱动循环已通过本地定向检查，真实规划模型绑定
尚未具备。最新技术证据及未验收项统一记录在原方案 §18.7–18.8，不重开架构主链。

负责人进一步确认：核心循环必须业务域无关，本轮范围与批次顺序不变。已将 LF 的当前候选编译和
指标/期间回验放回既有业务编译模块；循环保留生命周期、预算、取消、去重、回执与执行端口，
工具调用继续进入原受控注册表和 ScopeGrant/Control。当前销售规划 DTO/安全投影是获准业务适配形状，
不以此声称跨域工具已上线，也不为未来 ERP/MES/OA 新增抽象或适配器。

多来源交接和既有下游的有限版本兼容依据
[已批准提案](2026-10-21-execution-loop-evidence-compatibility-proposal.md)；旧版本拒绝及 hash 不变，
不扩大权限、外发或发布，不新增动态 Evidence Delta 恢复。批准不等于业务验收通过。

## 2026-10-22 入口接线：开发与真实验收分开

负责人已授权在暂不配置规划用途的情况下完成剩余入口、预算和失败处理，主开关保持关闭。
本次只在原 Container / ChatPrimary / ExecutionNode 内装配已批准 Loop；没有新 DTO、SSE 事件、工具、
模型用途、配置开关或数据来源许可。预算由原 AgentExecutionBudget 服务端默认及原计划期限共同冻结，
不读取测试预算、不在执行中增加限额；实际子 Plan/Batch、累计回执和原 Evidence handoff 保持原身份。

原规划来源模块增加服务端请求局部绑定，以便进入模型调用之前核准请求/Grant/网络身份并装配可信输入。
它与逐次模型来源 ContextVar 分离，不授予调用权限；每次模型 sources/permit 校验继续为唯一外发控制。
当前 factory 只装配已批准的精确合成 producer 与原 PlanExecutor，不能使用普通 Oracle executor；
生产请求无可信绑定即在来源预检前拒绝。正式 API 不自动注入测试身份或来源，模型配置不能解除此限制。

本地替身可验证装配和失败路径；真实规划模型里程碑 A、真实业务里程碑 B、暂缓的历史报告 Plan 兼容分别记录，
不能把它们合并为“所有开发都受阻”，也不能以合成水位跳过正式 Evidence。
配置、定向测试、未完成项和局部撤回统一见原综合方案 §18.11。

2026-10-22 隔离补修：原 Loop 的同步 planner 等待增加父请求取消回调和共享预算截止控制，
不改变协议、预算来源或真实输入授权。工作线程迟到结果不能继续编译/调度；停止等待不代表强制终止供应商线程。
阻塞取消与到期的红/绿例、相邻回归以及当前未获准的真实业务 Observation 接线见综合方案 §19。


## 2026-10-22 D1：本机业务规划输入工程合同（开发已批准，启用未批准）

负责人明确批准 §19.5 D1 的禁用实现，以及 D3 最小合同草案。此批准不授权真实 Oracle 读取、
模型调用、接收方配置、发布、API 重载、生产切流；历史报告兼容继续暂缓。

复用原 Loop/Planner/PlanExecutor/ArtifactResolver/网络策略，不创建第二运行链。
`safe-tool-observation.v1` 保持原样：业务只携带状态和原结果引用，points 必须为空。
新增 Execution 内部短生命周期 `business-planning-observation.v1`：由服务端已编译 Step 和其实际
ToolResult 投影，仅含 opaque observation_ref、result_hash、状态、已批准指标/月份/Decimal或null/单位，
单请求最多120点。原始数值仍由既有 ToolResult 管理，投影不是 Evidence，也不对前端/SSE公开。

`BusinessPlanningModelScope` 不读取数据库。编译仍由原业务编译器完成，工具仍由原注册表/执行器调度；
投影复核实际plan/node、Request/Grant/Lineage、精确 QuerySpec、LF 来源及 known 水位，复用原 Payload
语义/字段投影校验。指标限定 sales_amount_total、sales_order_count，月份维度，一个请求一个指标；
保留未知币种和null，不包括客户/订单行/SQL/工具文字或内部来源名称。

新增控制面 `business-planning-approval.v1` / `business-planning-input.v1` /
`business-planning-permit.v1`，SourceKind 为 business_tool_observation，不能借 synthetic/answer/summary
旧许可。Approval 固定当前上下文、请求/Grant/Lineage哈希、精确发布/模型/目的地版本、接收方集合、
有效期和调用超时；只由服务器已批准权限提供方返回。每次调用重新读取，不将DTO构造等同于授权。

现有 NetworkPolicyService/ModelRequestRuntime/NetworkSourceService 验证实际prompt与来源全量身份；
目的地必须是显式端口、精确host地址批准的字面量loopback，intranet标签/私网IP/DNS名称均不够。
cloud和web_search拒绝。既有认证、撤权、目的地紧急禁用、预算及先审计后发送不变。既有审计事务
只增加 input/approval/destination/prompt 哈希，不持久化数值、完整prompt或模型思维，无数据库迁移。

原 GovernedAnalyticsChatPrimary 在动态查询入口建立请求作用域；原 Container factory 接收业务适配，
合成仍使用其独立的原生产者。`BusinessPlanningInputAuthority` 是服务器权限接口，其两个操作只做
准入和当前许可解析，不允许查询业务行/调用模型；Container 默认为 None，未实现或注册生产签发器。
未配置即在来源预检前阻断；D2需确定实际许可来源、接收方和版本后再接入该提供方。

新增 `FF_V2_BUSINESS_PLANNING_INPUTS_V1=false`，依赖原动态主开关以及模型/网络控制。
子开关关闭拒绝业务适配，保留原合成路径；主开关关闭保持原查询兼容。两者都不能授予数据许可。
本隔离工作树的 .env/local YAML 由安全示例生成并保持false，未复制原私有配置；原运行环境未修改。
真实 A/B 验收由负责人执行，本批仅使用合成SQL数据、模型替身和临时SQLite验证。
