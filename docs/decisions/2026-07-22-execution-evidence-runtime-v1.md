# ADR：Execution → Evidence 中立运行时合同 v1

- 日期：2026-07-22
- 状态：Accepted；EE-01～EE-12 implemented，authoritative cutover pending owner gate

## 决策

Execution 与 Evidence 之间采用 `ExecutionResultBatch v1 -> ToolResultEnvelope v1 -> typed payload`。编排控制采用 `AgentRunState v1` / `AgentRunStatePatch` / `NextAction`。领域合同与当前 Service、未来 LangGraph、MCP、客户数据库和具体 RAG 引擎无关。

EE-01～EE-04 采用增量兼容：现有能力只执行一次，旧链继续消费 Legacy Safe Projection，同一结果由纯 Adapter 生成 v1 typed projection。EE-05 已增加框架中立 `OrchestrationRuntime`、当前 Service 实现、正式 Batch 调度、结果校验、取消与有界幂等 replay。EE-06 已建立 Evidence 唯一合同入口，但尚未切换权威回答主链。

## EE-06 Evidence 入口决策

- Execution 与 Evidence 之间唯一允许的运行时调用是 `EvidenceIngressPort.ingest(ExecutionResultBatch, EvidenceIngressContext)`；Evidence 不 import Executor、Tool、客户 Adapter、数据库、向量库、LLM 或 LangGraph 类型。
- 入口重新验证封口 Batch，并精确核对 request、plan、ScopeGrant、runtime、batch id/revision/hash；跨请求、跨授权或 stale revision 混装一律 fail closed。
- Normalizer Registry 只按 `(payload family, schema version)` 选择。MCP、Oracle、SQLite、RAG provider、客户名称和 capability ID 都不能进入分派条件。
- `EvidenceCandidate v1` 是标准化候选而不是已接收证据，不具有 coverage 或 sufficiency 语义。EE-07 负责 admission/Provenance/Freshness decision，EE-08 负责 dedup/conflict/coverage/bundle revision。
- `empty` 与其他非成功状态保留 Tool Call 分类引用，不在 EE-06 静默消失；正式逐项 decision/Audit 在 EE-07 完成。
- 容器提供 `evidence_ingress`，并暂时保留同实例 `evidence_assembler` 别名。历史接收 `PlanExecutionResult` 与任意字典的 `assemble` 已移除，避免 Evidence 理解执行器内部结构。
- 本阶段未接管权威主链、未增加数据访问能力，因此没有新增伪运行开关；正式 rollout flag 仍在 EE-11 按四份配置镜像标准实施。

## EE-07 Evidence 接收决策

- `EvidenceProcessingResult v1` 必须保留 request/plan/ScopeGrant/runtime 引用；无候选的 empty/failed/denied 调用也不能丢失治理上下文。
- 每个候选项必须且只能产生一个 `EvidenceAdmissionDecision` 和一个 payload-free Audit；拒绝不能静默发生，Audit 不保存业务字段值、SQL、文档全文或完整 ScopeGrant。
- Provenance 按 candidate kind 的版本化规则验证 source kind、release、data profile、snapshot/index version 和检索时间；不按工具名、客户或 provider 分支。
- Freshness 规则按 candidate kind 显式配置。数据库事实/指标 unknown 默认拒绝；合法 RAG 文档 unknown 以 limitation 保留，并明确不能作为 covered。最大年龄没有客户语义时保持未配置，禁止擅自发明统一 cutoff。
- 普通 Evidence Admission 最大分类只允许配置到 internal/confidential；restricted 内联候选必须拒绝并转受限路径。Admission Policy 必须绑定 runtime policy snapshot，ScopeGrant 到期后不能接收。
- EE-07 输出 `GovernedEvidenceItem v1`，但不做 dedup、conflict、coverage、Bundle revision 或 sufficiency；这些职责仍留在 EE-08/09。
- 本阶段仍未接管权威主链，因此不新增 `.env` 伪开关；正式开关与可视化对比仍由 EE-11 完成。

## EE-08 Dedup、Conflict、Coverage 与 Bundle Revision 决策

- Coverage 的输入不是具体 `ExecutionPlan`，而是框架中立 `EvidenceRequirementSpec v1`。Requirement ID、evidence kind、subject refs 和 minimum distinct items 必须显式给出，Evidence 不回读计划内部结构补语义。
- 去重 identity 包含 requirement、subject/entity、时间、freshness、来源/版本/snapshot、Grant、Runtime Data Profile 和标准化内容。相同值但不同 provenance 保留为独立佐证；完全重复投递才折叠并保留 duplicate refs。
- 冲突只在类型化 comparison key 内判断。不同单位、期间、subject、record 或 document locator 为不可比，不得误报；冲突只保存 item refs/hash/reason code，不复制原始值到控制面。
- Coverage 仅消费 admitted、deduplicated item。Admission limitation、distinct 数不足、冲突、kind/subject mismatch 和完全缺失均有独立状态；任何 unresolved conflict 或 unknown-freshness limitation 都不能产生 `covered`。
- `GovernedEvidenceBundle v1` 是 frozen snapshot。新 revision 通过上一 revision 的 ArtifactRef/hash 建立 lineage，不修改旧对象。EE-08 不暗中合并 delta；Sufficiency、NextAction 和 bounded Delta 仍属于 EE-09。
- 当前 metric 合同没有独立的 granularity/aggregation-definition version；v1 不发明业务语义，使用显式 requirement/period/unit/source-query refs 保守比较。需要跨粒度能力时必须升级合同并由 owner 审核。
- 本阶段仍未接管权威链、未新增数据访问，因此不增加 `.env` 伪开关；EE-11 才实施真实 rollout flag、四份配置镜像和回滚。

## EE-09 Sufficiency、NextAction 与受限 Delta 决策

- `EvidenceSufficiencyJudge` 只读取封口 `GovernedEvidenceBundle` 与精确绑定的评估上下文，确定性输出 `sufficient / delta_required / stop_with_limitations / refused`；分别映射到 Analysis、受限 Delta、带限制 Analysis 和拒绝。
- request/plan/ScopeGrant/runtime/bundle ref/hash 不一致、Grant 过期、restricted 混入普通 Bundle 或泄漏风险一律 `refused`，不能降级为澄清或补查。
- `EvidenceRequirementDelta v1` 只描述未满足的 Evidence 语义、subject/time/freshness/granularity、旧尝试指纹、禁止重复项、剩余预算和 expiry；合同禁止额外字段，不携带 tool、capability、SQL、provider 或物理数据源参数。
- `DeltaReplanner` 只能从父计划既有节点中选择覆盖全部未满足 requirement 的最小子图。capability/source/entity/KB/document/attachment/inputs/ScopeGrant 不能变化；已成功依赖可用 result hash 证明后复用，不能无证明删除。
- 同 CallFingerprint 已产生确定性 `ok / empty / denied` 时不重跑。整个 AgentRun 最多一个 Delta round；第二轮没有新增证据、Coverage、冲突解决或 freshness 提升时立即 `stop_with_limitations`，不存在第三轮。
- Delta 产生新的 ExecutionPlan revision、execution round、batch 与累积 Bundle revision。`ExecutionEvidenceOrchestrator` 依赖 `OrchestrationRuntime` 协议，不依赖当前 Service 或 LangGraph 类型，因此未来只需替换运行时 Adapter。
- EE-09 仍是未接入权威回答链的 seam，不增加 `.env` 伪开关。EE-11 才能建立真实 rollout flag，并同时补齐 `.env`、`.env.example`、local/example YAML、启停/回滚测试和 owner Gate。

## EE-10 真实 Graph Trace 与 Restricted Replay 决策

- Query Routing 继续保持线性 lineage；Execution/Evidence 使用真实 DAG Span。`SpanRecord` 新增可选 linked parents，用于多依赖节点和跨轮复用依赖；线性 QR Span 禁止使用该字段。
- Execution capability duration 直接来自 `ToolResultEnvelope.execution_metrics`，Batch duration 来自封口 Batch 时间，Evidence/Application stage 在真实函数边界用单调时钟测量。禁止按总耗时比例生成伪 Span。
- 普通 Trace 使用闭合 `ExecutionEvidenceSpanProjection`，只保存 kind/mode/round/superstep/attempt、ref/hash、安全 reason、count 和 budget；rows、SQL、全文、Provider、DSN、凭据和完整授权集合没有字段。
- `OrchestrationGraphView v1` 从 typed Span 构建完整内部父子/依赖边、每轮真实窗口和服务端 critical path。Retry、Resume、bounded Delta 明确区分；Delta 目标可连到上一轮已证明成功的依赖 Span。
- Trace sink 是非权威 fire-and-forget。sink 写失败或 Graph 投影失败不能改变执行结果、Evidence、旧答案、Citation、SSE 或会话；安全 DTO 自身畸形则在写入前拒绝。
- Restricted Replay 升级为 schema v4，仅在投影策略明确授权时加密保存执行证据控制证明：计划/Grant/runtime refs、授权资源 ID 集、Batch/Bundle/Decision/Delta/Graph refs/hash。无授权时在加密前移除；合同没有 rows、SQL、全文或任意 metadata 字段。
- Restricted read 继续强制 capability、purpose、AES-GCM、TTL 与“审计提交成功后才披露”。缺 key、篡改、过期或 audit sink 故障全部 fail closed。
- EE-10 复用既有 `FF_V2_TRACE_LINEAGE`、`FF_V2_RESTRICTED_REPLAY` 和数据控制，不创建新的流量开关；新主链仍未接管聊天。EE-11 才实现 Comparison Store/API 与真实 rollout 配置。

## EE-11 Comparison Store 与管理读取决策

- Legacy/V1 只比较同一次已授权结果产生的安全投影；Comparison Engine 不得调用工具、记忆或任何数据源。
- Request、ScopeGrant、Runtime Profile、release 或 source snapshot 不一致时标记 `not_comparable` / `incomplete`，不能伪装成 mismatch。
- 普通 Store 只保存 ref/hash/count/status/reason/version/duration/安全 semantic ID；完整授权投影继续只进入 AES-GCM Restricted Replay。
- 管理 API 使用真实 SQLite Store、服务端分页和管理员认证；受限详情复用 capability + purpose + TTL + audit-before-disclosure。
- `FF_V2_EXECUTION_EVIDENCE_COMPARISON` 是本批唯一新增真实开关；依赖 SQLite、Observability、Trace。Shadow/V1 开关等 EE-13 有真实接线后再创建。
- Comparison 故障由未来 Shadow 调用 `record_best_effort` 隔离，不得改变旧答案或 Evidence 结果。

## EE-12 前端能力对比工作台决策

- 复用现有 `/admin/traces`、App Shell 和 Console token，通过“请求诊断 / 能力对比”切换，不新增路由体系或展示数据源。
- 共享 TypeScript 合同逐字段镜像 EE-11 snake_case API；前端 API 没有 comparison mock，列表的 verdict、capability 与分页参数全部提交服务端。
- 左侧真实请求列表与右侧详情使用同一高度和内部滚动；详情分为差异矩阵、真实 DAG、Evidence 治理、版本与数据控制。Graph 缺失只显示部分状态，禁止估算 span。
- 受限视图使用独立抽屉和显式 purpose；关闭抽屉即清空结果。授权、TTL、解密与审计仍完全由后端决定。
- EE-12 不新增开关，直接消费 `FF_V2_EXECUTION_EVIDENCE_COMPARISON`。开关关闭或 Store 为空时分别显示禁用/真实空态，不影响请求诊断和聊天主链。

## EE-05 当前运行时决策

- 当前实现 ID 固定为 `current-service-runtime.v1`，协议输入只有已授权计划、执行上下文和控制型 options；不接收框架私有状态。
- `PlanExecutor` 负责 single/composite DAG、就绪节点并行、依赖阻断、调用预算、总时限和合作式取消，输出 `ExecutionResultBatch v1`。
- `ExecutionResultValidator` 在首次结果和 replay 时都 fail closed 校验 request/plan/grant/runtime、revision、round、superstep、node/capability/requirement，以及 Batch status/failure/content summary 一致性。
- replay 仅为请求级内存能力：按幂等键串行化相同调用，受 ScopeGrant 到期时间限制，并在 AgentRun 结束时主动释放；它不是第二套记忆、checkpoint 或客户数据仓库。
- EE-05 不启用新主链，因此不增加伪运行开关；真实主链 rollout flag 仍按计划在 EE-11 连同四份配置镜像和回滚测试实施。

## 理由

现有 `payload: dict[str, Any]`、`permission_scope=role` 和任意 `source_versions` 会让 Evidence 理解每个执行器内部结构，也无法证明请求级授权。版本化 typed contract 把变化限制在 Adapter/Registry，并让 ScopeGrant、策略、来源、freshness、错误和 hash 可验证。

## LangGraph-ready 约束

- 本阶段不安装 LangGraph。
- `thread_id = agent_run_id`，且不得等于会话 session ID。
- Graph State 只含 ref/hash/status/control，不能成为第二套短期记忆或客户 payload 存储。
- 未来 LangGraph adapter 把 Node Result/Command/checkpoint 映射为本项目合同；Evidence 不导入框架类型。

## 数据控制

调用前验证 actor/workspace/ScopeGrant/plan/capability/source/entity/KB/document；重试、恢复和 Delta 只能保持或缩小授权。普通 Trace 和 Comparison 不保存原始 rows、全文、SQL、连接信息或完整 ScopeGrant。

EE-02 复审明确禁止把未知治理结果伪装成零：旧执行器无法提供脱敏字段数或过滤行数时，`PolicyProof` 保存 `null`，同时结果必须带 `POLICY_FILTER_COUNTS_UNAVAILABLE` limitation。Payload 条数、内容 hash、来源和授权集合必须交叉校验，不能由调用者各自声明后直接信任。

## EE-03 授权贯通复审

- `ExecutionScopeBinding` 固定 request、RoutePlan、ExecutionPlan、ScopeGrant、runtime、actor/workspace，以及 capability/source/entity/KB/document/attachment/行列策略集合。
- 计划第一次绑定后不可换 Grant；同一 Grant 的完全相同绑定可幂等返回。retry、resume、Delta 必须签发新 Grant，引用上一 Grant hash，签发时间不能倒退，授权集合与过期时间只能保持或缩小。
- 每个工具调用前重新核对 ExecutionPlan canonical hash、scope binding、精确节点定义和 Grant expiry。同 node ID 换工具或参数、Context 建立后篡改计划、长 DAG 后续节点使用过期 Grant，一律在数据访问前拒绝。
- 调用时选定的 source/entity/KB/document/attachment 必须同时属于 Grant 和节点声明的更窄范围，不能在同一 Grant 内横向切换到计划未选资源。
- 未显式指定知识资源时，授权服务使用角色能力与启用注册表共同限定的服务器默认集合；显式请求仍只能通过集合交集缩小。
- 当前知识检索 connector 不能真正执行文档/附件级过滤。即使 ID 已授权，也返回 `DOCUMENT_FILTER_NOT_ENFORCED`，禁止用整个 KB 检索冒充单文档检索。
- 上述均属于不可绕过的数据控制，不配置 feature flag；当前权威回答链仍未切换。

## EE-04 类型化适配与 Citation 复审

- DB Adapter 只消费已经执行行列策略的 `DbResultDTO`；行宽、重复/缺失列语义或不受支持标量不一致时 fail closed，不读取 `query_meta.sql`，也不补查数据库。
- Analytics Adapter 只接受真实 `StructuredAnalysisResult`，仅复制 KPI、来源查询引用和行数。指标 ID 与固定单位必须通过 Metric Registry；单位元数据查表不属于业务重算，表格、图表和 narrative 不参与指标推导。
- 有数据但没有 `aggregate_metrics.v1` 可表达 KPI 的结果明确拒绝，不用表格猜指标；零行零 KPI 作为空结果。该限制在后续扩展分析业务语义前保持显式，不能以空成功掩盖。
- RAG Adapter 将 `EvidencePack` 单次投影为 `document_excerpts.v1`，保留 `source_type` 和 Citation lineage，并复核每一条结果的 KB 都等于请求级授权 KB；不重检索、不读第二次记忆。
- 文档旧链、文档 typed payload 和 DB 行 Citation 都经过 Evidence-owned canonical mapper。旧 `CitationItem` 字段、编号、预览长度和 SSE 顺序保持不变，`chat_service` 不再自行拼装 DB Citation。
- 本批次没有新增运行能力或授权旁路，因此没有新增 `.env` 开关；当前旧回答链仍权威，加载代码需要重启 API。

## 后果

增加合同和 Adapter 成本，但 DB/Oracle/MCP/RAG/编排框架变化不再扩散到 Evidence。真正新增预测、假设等业务语义时仍需新合同版本和 owner 审核，不能伪装成既有事实类型。
