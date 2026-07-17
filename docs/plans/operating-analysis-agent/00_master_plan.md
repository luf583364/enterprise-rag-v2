# 可信经营分析助手实施计划（最终架构版）

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按业主确认的 AgentRun 架构，把现有知识问答、描述性分析和报告能力升级为可理解自由问题、可选择单一或复合调用、可验证证据且可安全接入客户只读数据库的私有化经营分析助手。

**Architecture:** 每次请求首先形成可追溯的 AgentRun Envelope；可复用的会话上下文工具从 Session Message Store 选择短期记忆并处理历史回忆。LLM 仅生成语义理解/计划候选，确定性解析器、理解策略、主路由、计划校验器和工具策略决定能否执行。执行器按单一计划或复合 DAG 调用受控工具，结果先成为 Evidence Bundle；验证后只形成一份 Verified Analysis Snapshot，再由 Delivery Planner 生成对话内分析、异步报告或可选操作，并合流为 DeliveryBundle。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、Vue 3、TypeScript、pytest、Vitest、既有 Context/Working Memory、Query Catalog、Retrieval、Reporting、Audit/Outbox。

---

## 0. 状态、范围与实施纪律

- 本轮只重构计划；不得自动开始 Batch、修改业务代码/测试/配置，或执行 `git add/commit/push`。
- 本目录 7 份文档是该架构的唯一实施依据。`docs/plans/business-workspace/` 是已交付底座；`docs/plans/router-shadow-flywheel/` 是未来 RAG Router Shadow 的专项输入，不得抢先进入客户试点主链。
- 单一 **Analysis Orchestrator** 是编排状态机，不是“只做单个分析调用”；它必须能批准一个工具或多个有依赖关系的工具 DAG。
- 非目标：自由 NL2SQL、源库写入、ERP/MES/WMS 写入、无限 Agent 循环、自动经营决策、模型直接获得权限、将客户原始行/全文文档交给 LLM。

## 1. 已核实的可复用基础

| 图中组件 | 当前真实实现 | 重构方式 |
|---|---|---|
| 短期记忆 | `domain/context/window.py::select_memory_window`、`working_memory.py::select_working_memory` | 抽为跨工作区 `ConversationContextTool`；保留相关性选择、token 预算、压缩和 fail-safe。 |
| 上下文/历史回忆 | `ConversationQueryAgent`、`QueryPlan`、`ConversationHistoryExecutor` | 拆开“记忆选择/历史回忆”与“语义理解”；历史回忆仍不访问 RAG/DB。 |
| Session Message Store | `ChatRequest.history`、sessions API/持久化模型 | 先定义 store port；当前前端 history 兼容实现为 adapter，后续可切服务端会话真源。 |
| 分层路由 | `WorkspaceIntentRouter`、`WorkspaceRoutingService`、`routing/router.py::decide_route` | 作为 Main Hierarchical Router 的兼容 fallback，不再要求用户遵守关键词/固定槽位。 |
| 受控数据访问 | `QueryCatalog`、policy、result policy、`AnalyticsPlanner`、`BusinessService` | 继续作为唯一数据工具底座，LLM 永不产出 SQL。 |
| RAG/引用 | Retrieval EvidencePack、`CitationItem`、`api/citations.py` | 适配为 Knowledge Search Tool / Tool Result Envelope，Citation 单一来源不变。 |
| 报告 | `ReportSnapshot`、`ReportService` | 报告只消费 Verified Analysis Snapshot，绝不重新查询。 |
| 审计/坏例 | QueryLog、Span、Audit、BadCaseStore、DatasetRegistry | 汇入 AgentRun Trace，记录结构化元数据、不记录原始结果或思维链。 |

**当前限制：** `run_chat_stream` 在 `workspace_mode==business` 时先分流，因此短期记忆目前只实际运行于知识链。Batch 1 必须把 Context Tool 移到工作区判断之前，才能被经营分析、知识问答和报告请求共同复用。

## 2. 目标架构（业主确认图的可执行表达）

```mermaid
flowchart TD
  U["用户问题"] --> ENV["Request / AgentRun Envelope\nrequest_id, session_id, identity, workspace_mode\nraw_query, release_id, model_version"]
  U --> SMS["Session Message Store"]
  SMS --> MEM["Conversation Context Tool\nWorking Memory Selector / History Recall"]
  ENV --> MEM
  MEM --> CP["Context Packet\nselected_turns, memory_summary, context_hints"]
  CP --> SU["Semantic Understanding\nLLM 结构化理解"]
  SU --> UC["Understanding Candidate\n不可直接执行；含 DeliverableSpec"]
  UC --> DR["Deterministic Resolver\nEntity / Time / Period / Source Binding"]
  DR --> RU["Resolved Understanding\n实体、期间、EvaluationFrame、来源绑定"]
  RU --> UP["Understanding Policy\n工作区、角色、权限、能力、预算"]
  UP -->|"需澄清"| PCS["Pending Clarification State"]
  PCS --> CQ["澄清问题"]
  UP -->|"历史回忆"| HRE["History Recall Executor\n只读会话历史"]
  UP -->|"批准"| RIS["RouterInputSnapshot"]
  RIS --> MR["Main Hierarchical Router\nworkspace / task_type / execution_policy"]
  MR --> AP["Analysis Planner\nGoal / EvidenceRequirements / Steps / Budget"]
  AP --> SHAPE{"Single or Composite?"}
  SHAPE --> SP["Single Plan"]
  SHAPE --> DAG["Composite DAG"]
  SP --> EP["ExecutionPlan"]
  DAG --> EP
  EP --> PV["Plan Validator\nDAG、工具允许、权限、预算、依赖"]
  PV --> EBC["Execution Budget Controller\ncalls / tool-class / elapsed"]
  EBC --> EX["Plan Executor / Scheduler\n并行独立步骤、串行依赖步骤"]
  EX --> AT["Descriptive Analytics Tool"]
  EX --> BT["Business Lookup Tool"]
  EX --> KT["Knowledge Search Tool"]
  AT & BT & KT --> TRE["Tool Result Envelopes"]
  TRE --> EA["Evidence Assembler"]
  EA --> EB["Evidence Bundle\n事实、Citation、时效、实体、权限"]
  EB --> EJ["Evidence Sufficiency Judge"]
  EJ -->|"缺失 Requirement 且有预算"| DP["Delta Replanner"]
  DP --> EP
  EJ -->|"充分 / 停止"| CB["Claim Builder"]
  CB --> CV["Claim Verifier"]
  CV --> VSB["Verified Analysis Snapshot Builder"]
  VSB --> VAS["Verified Analysis Snapshot\nVerified Claims、Evidence、KPI、Charts、Tables\nLimitations、data_as_of、content_hash"]
  VAS --> DLP["Delivery Planner\nDeliverableSpec + 交付策略"]
  DLP --> IP["Inline Presentation Builder\n摘要、KPI、图表、表格预览、Citation、限制"]
  DLP -->|"明确要求报告"| RJ["Report Job / Generator\n只读 VAS"]
  DLP -->|"可选报告"| OFFER["Generate Report Action\n携带 verified_snapshot_id"]
  OFFER -->|"用户点击"| DLP
  IP --> IR["Inline Analysis Response"]
  RJ --> RS["ReportSnapshot"]
  RS --> EXP["PDF / XLSX ExportArtifact"]
  IR --> DB["DeliveryBundle\ninline_response、report、actions、status"]
  RS --> DB
  EXP --> DB
  DB --> OUT["统一对话消息卡\n回答、图表、报告状态、下载入口"]
  ENV -."脱敏元数据".-> TRACE["Trace / Audit / Bad Case"]
  MR -."脱敏元数据".-> TRACE
  EX -."脱敏元数据".-> TRACE
  EB -."coverage / reason".-> TRACE
  CV -."验证结果".-> TRACE
  RIS -."未来、独立延期".-> LS["RAG LoRA Shadow Router\n只预测后停止"]
  LS -."comparison only".-> LCR["Router Comparison Record"]
```

## 3. 关键决策与边界

1. **理解与执行分离。** LLM 可理解任意表达，提出意图、实体、时间、交付目标和候选能力；它不能确定角色、权限、SQL、表/列、工具参数或最终结论。
2. **记忆是工具而不是路由私货。** `ConversationContextTool` 输出 `ContextPacket`，不执行 RAG/DB/Analytics；`HistoryRecallExecutor` 是该工具的特殊只读分支。
3. **单一与复合显式建模。** `ExecutionPlan.shape` 只能是 `single` 或 `composite`；复合计划是 DAG，独立节点可并行、依赖节点串行，不能由 LLM 临场自由循环。
4. **工具结果先标准化。** 任一工具只返回 `ToolResultEnvelope`，由 Evidence Assembler 写入 Bundle；工具不得直接写最终答案。
5. **分析与交付分离。** Claim Verifier 后只能由 `VerifiedAnalysisSnapshotBuilder` 固化 VAS；`DeliveryPlanner` 决定 inline/report/offer，`DeliveryBundle` 是前端唯一交付契约。报告或导出只读 VAS，不能重跑分析或重查客户库。
6. **RAG LoRA Shadow 保留为目标架构支线。** 它未来只读取 `RouterInputSnapshot`、预测后停止、写 Comparison Record；不影响主路由，不是客户试点 gate。

## 4. 数据可控硬约束

- AgentRun Envelope 只包含 request/session/workspace/release/model/脱敏实体引用；不保存凭据、原始结果或完整 prompt。
- LLM 输入仅限用户问题、经选择/压缩的 Context Packet、批准语义词典；不得含原始数据库行、完整内部文档、权限策略细节或连接信息。非私有模型须有客户书面数据出境授权。
- Auth / RBAC / Catalog / row policy / field policy / PII mask / timeout / audit 在 LLM 之后、工具之前强制执行；默认 fail closed。
- Trace/Audit/Bad Case 只记录 reason code、计数、hash、版本、coverage、latency 和结果状态；不记录 chain-of-thought。

## 5. 批次与依赖（重编排）

| Batch | 文档 | 交付核心 | Gate |
|---|---|---|---|
| 0 | 本文 | 基线、ADR、客户数据准入签字 | 基线全绿、脏改动归属、只读/口径/RBAC 决策完成。 |
| 1 | 01 | AgentRun Envelope、Session Store port、可复用记忆/上下文、语义理解、确定性解析、澄清状态、主路由 | 自由问题可理解；历史回忆不查数据；模型候选 0 次越权。 |
| 2 | 02 | AnalysisGoal、Evidence Requirements、Single/Composite DAG、ExecutionPlan、Plan Validator、预算控制器 | 每个计划可验证；单一/复合判断可回归；无自由工具调用。 |
| 3 | 03 | Executor/Scheduler、三个工具 adapter、Tool Result Envelope、Evidence Assembler/Bundle | 并发/依赖正确；每个结果有权限/时效/来源；工具不直出答案。 |
| 4 | 04 | Sufficiency Judge、Delta Replanner、Claims、Verified Snapshot、Delivery Planner/Bundle、异步 Report Job | 只补缺口；无证据 claim 不输出；一份 VAS 驱动所有交付，报告不重查。 |
| 5 | 05 | 全链路 Trace/Audit/Bad Case、审核工作台、评测资产；RAG Shadow 仅设计/后置准入 | 脱敏可审计；holdout 隔离；Shadow 不影响任何主请求。 |
| 6 | 06 | E2E 评测、客户预生产对拍、金丝雀、白名单试点与回滚 | 所有准入项签字、P0 绿、回滚和断库演练通过。 |

每个 Batch 都必须包含：允许/禁止文件、DTO/schema、先失败测试、模块/回归测试、人工验证、阶段报告、明确回滚；实施代理不提交，业主决定跨 gate。

## 6. 当前阻断项

- 前端 PDF 报告渲染相关未提交改动造成 1 个 Vitest 失败，必须由原变更归属处理。
- P0 `CTX05` 回归失败，必须先恢复/确认既有上下文行为，不能由新架构掩盖。
- 后端全量 pytest 尚未获得可归档的最终摘要，Batch 0 必须在干净工作区复跑。
- 客户 DB 的真实视图、字段映射、指标口径、时效、角色矩阵、索引/超时仍需客户业务方、DBA、安全方签字。
## 7. 2026-07-17 共享记忆重编排（本节覆盖本文此前所有“RAG 自行选记忆”的表述）

### 7.1 不变的目标

一次用户提问只允许产生一次短期记忆选择。该选择发生在最上层、任何 `workspace` 分流之前：

```mermaid
flowchart LR
  U[用户问题] --> AR[AgentRun Envelope]
  S[Session Message Store] --> CT[ConversationContextTool\n每个 AgentRun 恰好一次]
  AR --> CT
  CT --> CP[ContextPacket\ncontext_packet_id / selected_turns / summary\neffective_query / QueryPlan / metrics]
  CP --> SU[Semantic Understanding]
  CP --> RCA[RagConversationContextAdapter]
  RCA --> RAG[现有 RAG 检索链]
  SU --> P[理解、路由、规划、执行]
  P --> RAG
```

- `ConversationContextTool` 是对当前 `select_memory_window`、`select_working_memory`、`ConversationQueryAgent` 与 `ConversationHistoryExecutor` 的组合封装，不是重写短期记忆算法。
- `Semantic Understanding`、Analysis Planner、Replanner 和 Knowledge Search 都只读取同一份 `ContextPacket`；不得再次挑选会话轮次、再次压缩记忆或再次改写追问。
- `RagConversationContextAdapter` 把包内已有的 `selected_turns`、`effective_query`、`QueryPlan` 和历史读取决定映射为当前 RAG 链所需的输入；它是兼容层，不是第二个 Memory Selector。
- `history_recall` 仍然仅通过 `ConversationHistoryExecutor` 读取会话历史，绝不访问 RAG 或客户数据库。

### 7.2 RAG 功能与日志的不可破坏契约

迁移不是删除旧链路后再观察。先建立特征化回归基线，再以 feature flag 切换：

1. `FF_V2_SHARED_CONTEXT_TOOL=false`：完整保留当前知识问答路径，作为随时可用的回滚实现。
2. `FF_V2_SHARED_CONTEXT_TOOL=true`：顶层只构造一次 `ContextPacket`；RAG 只经 Adapter 消费该包，禁止再调用选择器。
3. 只在测试或非生产 shadow 比较中允许比较新旧输出；线上主请求不得为了比较而运行两次记忆选择。
4. 以下 RAG 可观察结果必须字段级、顺序级兼容：`effective_query`/`QueryPlan`、检索请求与引用、`QueryLog.working_memory_*`、`chat.memory` span、既有 context/route/retrieval SSE 事件、Audit 关联与请求延迟预算。可新增 `context_packet_id` 到内部 AgentRun Trace，但不得替换或删改旧字段。
5. 任何一个基线用例的回答、引用、历史召回、QueryLog、Span 或 SSE 序列不等价，即禁止打开该 flag；直接回滚到旧 RAG 路径，不清理会话或审计记录。

### 7.3 批次影响

| Batch | 本次重编排后的强制交付 |
|---|---|
| 1 | 顶层一次性 Context Tool、`ContextPacket`、RAG Context Adapter、旧 RAG 行为及日志兼容基线 |
| 2 | Planner/Replanner 只传递 `context_packet_id` 与已解析上下文，不得二次调用记忆 |
| 3 | Knowledge Search Tool 只能接收 Adapter 输入；测试断言一次 AgentRun 只有一次选择器调用 |
| 5 | Trace/Bad Case 记录上下文版本和兼容失败原因，不记录记忆明文 |
| 6 | E2E/Pilot 将“RAG 功能与日志等价、每 AgentRun 一次记忆”列为不可豁免准入项 |
