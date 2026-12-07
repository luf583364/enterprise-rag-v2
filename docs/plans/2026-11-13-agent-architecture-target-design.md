# 单主 Agent + 工具架构：项目检查与目标设计

> 对象：enterprise-rag-v2 当前工作区与 2026-11-13 运行证据。
>
> 性质：架构评估与目标设计，不是已实施变更。本文不授权改代码、重启服务、发布知识库或扩大权限。

## 1. 结论

你的方向是对的：**一个主 Agent + 工具**，比多 Agent 更适合这个垂类项目。代码里也已经有不少主流 Agent 该有的东西：

- LangGraph `create_agent` + checkpoint；
- 工具调用中间件、参数校验、重复调用保护；
- run journal、进度事件、取消/恢复；
- 工具预算、模型预算、知识/附件子能力；
- 五层合同、权限和发布版本。

但目前更像：

> **一个主 Agent + 十几个工具 + 多个“委派运行时”**

还不是：

> **一个主 Agent 平台：控制器、能力、状态、证据、审批、评测各自有明确合同。**

主要问题不是“缺少 Agent”，而是四个边界没有成为一等公民：

1. **任务状态边界**：run state 还是大 dict，缺硬步数/硬截止；
2. **工具/阶段边界**：外部工具、复合 workflow、提交动作、兼容委派混在一起；
3. **证据/分析边界**：主 Agent 可以通过 `submit_*` 参与交付，阶段强制靠约定；
4. **运行边界**：单进程锁、SQLite、无 HITL、无可回放轨迹。

目标不是“更自主”，而是：

> **Agent 做控制器，工具做能力边界，Evidence/Analysis/Delivery 做强制阶段，Policy 做确定性门禁。**

### 1.1 与《系统修复计划》的关系

本文与 [系统修复计划](2026-11-13-system-repair-plan.md) 是**两份独立文档**，不是一份合并执行计划：

| | 系统修复计划 | 本文 |
|---|---|---|
| 性质 | 验收修复执行计划 | 目标架构设计 |
| 目标 | 当前版本可验收 | 长期可运营 |
| 时间 | 1–2 周 | 1–3 个月 |
| 变更 | 修缺陷、补证据、修报告 | 状态/工具/阶段/审批/评测升级 |

可以等第一份修复计划做完再执行本文，但不建议“完全串行到最后一刻才开始想”：

- **B0（纸面合同/映射）建议在修复计划期间完成**：统一 Run/Task/Step 映射、事件 envelope、工具合同字段、审批接口、`existing_runtime` sunset 条件。
- **B1 之后（真正改运行时）再等修复计划收口**：Gate 0、G01、权限、Office/KB 验收完成，打一个干净 tag 后再动状态机和工具层。
- 如果负责人要求严格串行：先完成 A 并 tag，再按 B0→B1→B2 执行；这也可行，只是后续 SSE/UI/测试可能有少量返工。

**不能等的东西**：如果修复计划继续新增状态、事件或工具而不先定映射，B1 会把它们再改一遍。  
**可以等的东西**：durable execution、领域语义层、HITL 实现、轨迹评测、多租户部署。

---

## 2. 现状核查

### 2.1 已经做对的部分

| 能力 | 当前实现 | 评价 |
|---|---|---|
| 单主 Agent | `create_agent` + `SYSTEM` + tools | 方向正确，避免多 Agent 协调成本 |
| Step loop | LangGraph agent loop + middleware | 有真正的循环，不是一次性 RAG |
| 持久化 | per-run `checkpoint.sqlite` + `state.json` + `events.jsonl` | 有恢复基础，但仍是单进程 |
| 工具治理 | `record_tool`、replay decision、参数校验、预算 | 比多数项目扎实 |
| 任务状态 | `self.state()`、`operations`、`sources`、`tool_calls` | 有状态，但未类型化 |
| 五层合同 | QueryEnvelope / RoutePlan / ToolResult / Evidence / Analysis / Delivery | 合同基础好 |
| 权限/版本 | scope grant、release pin、manifest、CAS | 设计基础好 |
| 长任务 | Office `managed_skill_runs` + `recover_interrupted` | 有任务表，但不是可靠队列 |

### 2.2 需要正视的差距

| 维度 | 当前状态 | 问题 |
|---|---|---|
| 硬步数 | `recursion_limit=sys.maxsize` | 没有真正的 step 上限，主要靠 deadline/取消 |
| 硬截止 | `deadline=None` 是默认值 | 没有统一总超时；可能靠模型/工具预算兜底 |
| 状态合同 | run state 是 dict，`schema_version` 只有字符串 | 字段漂移、难以静态校验、难做迁移 |
| 工具语义 | 12 个左右工具，含 `submit_*`、`existing_runtime` | 外部工具、提交动作、兼容委派混在一起 |
| 业务规则 | 大量规则写在 `SYSTEM`/`ATTACHMENT_GUIDANCE` | prompt 变成 policy，难测试、难复用 |
| 阶段强制 | `submit_*` 后进入核验 | 主 Agent 仍参与“交付提交”，边界靠约定 |
| 运行边界 | 单进程 `RLock`、`JOBS`、SQLite | 多 worker/多实例不支持 |
| 可观测性 | 自定义 progress，LangSmith tracing 关闭 | 缺 step 级 trace、成本、停止原因 |
| HITL | 有权限检查，无审批任务 | 高风险动作没有“人批准才执行” |
| 评测 | 有冻结评测/场景 | 缺轨迹级工具选择/参数/证据评测 |

---

## 3. 主要不合理点

### 3.1 没有硬步数和硬截止，loop 的“停”不够确定

代码里：

- `recursion_limit=sys.maxsize`；
- run state 默认 `deadline=None`；
- 外层 `asyncio.timeout(None)`。

这意味着 loop 主要靠模型预算、工具预算、取消和“无进展”判断来停。对 coding agent 可能够用，对垂类企业 Agent 不够：一个模型可能用很快的工具反复试，直到很晚才停。

**建议**：把 `max_steps`、`max_tool_calls`、`max_model_calls`、`deadline`、`max_cost` 做成统一 `Budget`，每一步先扣预算再执行；`recursion_limit` 用真实上限，不再用 `sys.maxsize`。

### 3.2 run state 是 dict，不是合同

`AgentRunStore.bind()` 里是一个大 dict：

- `payload`、`events`、`model_calls`、`tool_calls`、`operations`、`sources`、`rules`、`files`、`memory_revision`……
- 没有统一的 Pydantic 模型；
- 新增字段靠 `state.setdefault` / `state.update`；
- 迁移/回放/静态检查困难。

**建议**：定义 `AgentRunStateV1`（Pydantic，`extra=forbid`），至少包含：

- identity：run_id、actor、session、request、build_id；
- goal/constraints；
- plan/plan_revision；
- steps[]（StepRecord）；
- tool_calls[]（ToolCallRecord）；
- evidence_refs[]；
- artifacts[]；
- budget；
- approvals[]；
- stop_reason；
- status/phase。

现有 dict 可以作为兼容投影，但**写入路径必须经过类型化 state**。

### 3.3 工具、复合能力、提交动作、兼容委派混在一起

当前工具列表里同时有：

- 原子读取：`read_attachment`、`read_generated_table`；
- 业务查询：`fixed_monthly_query`；
- 复合能力：`search_enterprise_knowledge`、`analyze_attachment`；
- 提交动作：`submit_attachment_analysis`、`submit_knowledge_answer`；
- 兼容委派：`existing_runtime`；
- 恢复：`recover_tool_observation`。

这会让模型面对“12 个长得差不多的选择”，也会让评测很难判断“工具选对没有”。

**建议分四类：**

| 类型 | 例子 | 是否暴露给主 Agent | 说明 |
|---|---|---|---|
| 原子工具 | read、query、calculate | 是 | 只读/小副作用，参数强类型 |
| 复合能力 | knowledge.answer、attachment.analyze | 是 | 内部有自己的证据/核验，主 Agent 只给目标 |
| 长任务 | office.run、report.generate | 是 | 返回 `run_id`，不阻塞 loop |
| 提交动作 | submit_answer、publish | 否，作为 Step/Stage | 不是外部工具，是 loop 的出口/审批点 |
| 兼容委派 | existing_runtime | 临时 | 标记 sunset，不让它永久存在 |

`submit_*` 不是和 `search` 并列的工具，它应该是 **“候选提交/交接”阶段**：loop 产出结构化候选，交给 Evidence/Analysis 校验。否则“工具调用”和“交付阶段”会混在一起。

`existing_runtime` 也不是普通工具，它是**兼容适配器**：要么逐步拆成明确能力，要么至少给它打上 `compat=true`、记录调用量、设退出条件。否则它会变成第二个黑盒主链。

### 3.4 Prompt 承担了太多 policy

`SYSTEM` 和 `ATTACHMENT_GUIDANCE` 很长，且动态注入 capabilities/rules。这里面很多是业务规则：

- 什么时候用哪个工具；
- 查询粒度；
- 附件读取顺序；
- 来源限制；
- 输出格式；
- 拒绝/澄清条件。

Prompt 适合表达“行为风格和判断原则”，不适合承担可测试的业务 policy。规则越长，越容易出现：

- 模型漏读/误解；
- 改一条规则影响另一条；
- 测试只能测最终答案，无法定位是哪条规则失效；
- 不同模型表现差异大。

**建议**：把可确定性判断移到 `PolicyGate` / tool precondition：

- 订单号、时间、KB scope、release pin；
- 工具前置条件；
- 附件是否已读；
- 是否允许生成文件；
- 是否需要审批；
- 输出 schema。

Prompt 只保留：角色、语气、何时澄清、如何解释限制。

### 3.5 单进程运行边界，限制多用户

`AgentRunStore` 顶部明确写了：单进程锁，分布式 ownership 需要共享 lease store。当前：

- `LOCK = RLock()`；
- `JOBS = {}`；
- `SUBMIT_LOCK`；
- per-run SQLite checkpoint；
- API `--no-reload` 单进程。

这对单机桌面完全够用；对多用户 Web 不够。**这不是 bug，是部署形态问题**。需要明确 A/B，不能一边用单机假设，一边承诺多用户。

### 3.6 Evidence/Analysis/Delivery 的强制点不够“结构”

现在有 `submit_knowledge_answer` / `submit_attachment_analysis`，提交后进入核验；这是好的。但主 Agent 仍然可以通过工具参与“交付提交”，阶段边界是流程约定，不是类型合同。

**建议**：loop 的出口不是 `submit_*` 工具，而是：

```text
Loop 产出 Candidate
  -> EvidenceGate（证据是否足够）
  -> AnalysisGate（claim 是否核验）
  -> DeliveryGate（引用/视图/限制）
```

Candidate 是 typed artifact；主 Agent 不能直接写最终答案。这样“主 Agent 提议、系统校验、Delivery 呈现”才是结构化的。

### 3.7 可观测性还停留在“事件 + 日志”

现在有：

- SSE 事件；
- `task_progress`；
- `tool_calls`；
- `model_measurements`；
- 自定义 progress。

但缺：

- step 级 span；
- 每次工具调用的参数摘要/结果 hash；
- prompt 版本；
- token/cost；
- stop reason；
- 可回放的决策链；
- LangSmith tracing 被关闭后的替代。

**建议**：把 `AgentRun` 作为 trace 根，`Step` 作为 span，记录：

`run_id → step_id → tool_name → args_hash → result_hash → evidence_refs → status → elapsed → tokens → cost → stop_reason`

这比“最终答案日志”有用得多。

### 3.8 没有 HITL，长任务/高风险动作靠权限检查

权限检查解决“能不能做”，审批解决“要不要现在做、谁批准、做完怎么回滚”。知识库发布、报告外发、Office 产物交付、未来写操作都需要后者。

**建议**：`ApprovalRequest` 作为 Step 类型：

- `requested_by`、`approver`、`scope`、`payload_hash`；
- `expires_at`；
- `approve/reject`；
- 执行时校验 approval token 与 plan/payload hash；
- 审批记录进入审计。

### 3.9 评测缺“轨迹”

现在评测更多是最终回答/检索结果。垂类 Agent 的失败常在中间：

- 工具选错；
- 参数错；
- 该查 A 表查了 B 表；
- 该拒答却硬答；
- 该澄清却猜；
- 证据不足却生成。

**建议**：轨迹评测至少覆盖：

- route 是否正确；
- plan 是否完整；
- tool selection / args；
- evidence coverage；
- claim grounding；
- refusal/clarification；
- step 数、token、时延、成本。

---

## 4. 目标架构

### 4.1 设计原则

1. **一个控制器**：主 Agent 是唯一决策者，不引入多 Agent 群聊。
2. **粗粒度能力**：主 Agent 看到的是 capability，不是几十个 API。
3. **确定性门禁**：权限、版本、业务槽位、审批由 PolicyGate 决定，模型不能覆盖。
4. **强制阶段**：Evidence/Analysis/Delivery 是合同，不是可选工具。
5. **任务状态一等公民**：typed state + step record + budget + stop reason。
6. **长任务异步化**：`start_task` → `run_id`，不阻塞 loop。
7. **可观测/可评测**：每个 step 有 trace，评测看轨迹。
8. **单一部署形态**：A 单机或 B 多用户，先选一个，不混着承诺。

### 4.2 目标形态

```text
用户
  ↓
Chat API / Session
  ↓
AgentRuntime（单主 Agent）
  ├─ RunState（typed，持久化）
  ├─ Budget / StopPolicy
  ├─ PolicyGate（scope / slot / release / approval）
  ├─ Step Loop（LangGraph create_agent）
  │    ├─ Atomic Tools
  │    │    ├─ knowledge.read
  │    │    ├─ business.query
  │    │    └─ file.read
  │    ├─ Composite Capabilities
  │    │    ├─ knowledge.answer
  │    │    ├─ attachment.analyze
  │    │    └─ report.generate
  │    ├─ Long-running Tasks
  │    │    ├─ office.run
  │    │    └─ kb.publish
  │    └─ Compatibility Adapter（existing_runtime，带 sunset）
  ↓
Candidate（结构化，不是自由文本）
  ↓
EvidenceGate → AnalysisGate → DeliveryGate
  ↓
SSE / Artifact / Report
```

### 4.3 核心合同

#### AgentRunStateV1

```text
run_id, build_id, actor, session, request
goal, constraints
plan, plan_revision
status, phase, stop_reason
steps[]
tool_calls[]
evidence_refs[]
artifacts[]
budget
approvals[]
```

#### StepRecordV1

```text
step_id, ordinal
kind: plan | tool | observation | submission | approval | verification
status
input_ref / args_hash
output_ref / result_hash
evidence_refs[]
started_at / elapsed_ms
error_code
```

#### ToolContractV1

```text
tool_id, version
description, when_to_use, when_not_to_use
input_schema, output_schema
side_effect: read_only | reversible_write | irreversible_write
idempotency: none | keyed
timeout_ms, max_retries
requires_approval
scope_requirements
result_normalizer
trust_level
```

#### BudgetV1

```text
max_steps
max_tool_calls
max_model_calls
max_tokens
max_cost
deadline
```

#### StopReason

```text
completed
partial
refused
needs_clarification
needs_approval
budget_exhausted
no_progress
tool_failure
permission_denied
```

### 4.4 工具分层

| 层 | 例子 | 主 Agent 可见 | 说明 |
|---|---|---|---|
| Atomic | `knowledge.read`、`business.query`、`file.read` | 是 | 只读/小副作用；参数强类型 |
| Composite | `knowledge.answer`、`attachment.analyze` | 是 | 内部有 Evidence/Analysis；主 Agent 只给目标 |
| Task | `office.run`、`report.generate`、`kb.publish` | 是 | 异步 `run_id`；状态由 TaskService 管 |
| Submission | `submit_candidate` | 否 | Loop 出口，进入 Evidence/Analysis |
| Compat | `existing_runtime` | 临时 | 带 metrics/sunset，不 permanent |

**工具数量目标**：主 Agent 可见的 capability 控制在 5–9 个；超过 15 个必须做分组/检索/确定性前置路由。

### 4.5 Step Loop 设计

```text
initialize RunState
  ↓
plan（复用 RoutePlan/ExecutionPlan）
  ↓
while budget not exhausted:
    decide next action
    policy gate（scope/slot/release/approval）
    execute tool or task
    normalize observation
    update state / evidence refs
    check progress / stop conditions
  ↓
candidate submission
  ↓
Evidence → Analysis → Delivery
```

必须有的停止条件：

- `max_steps`；
- `max_tool_calls`；
- `max_model_calls`；
- `deadline`；
- 重复工具 + 相同参数；
- 连续无新证据；
- 权限/版本变化；
- 需要人工审批；
- 需要澄清。

### 4.6 证据/分析/交付强制

- 工具只返回 `Observation`/`ToolResult`，不返回最终答案；
- Loop 产出 `Candidate`（结构化）；
- `EvidenceGate` 检查来源、覆盖、版本、冲突；
- `AnalysisGate` 检查 claim→evidence、数字、限制；
- `DeliveryGate` 只消费已核验结果和 CitationCatalog；
- 主 Agent 不能直接写最终事实文本，只能提交候选。

### 4.7 可观测性

每个 step 一条 span：

```text
agent.run
  ├─ plan
  ├─ policy_gate
  ├─ tool_call
  ├─ observation
  ├─ evidence
  ├─ analysis
  └─ delivery
```

记录：tool name、args_hash、result_hash、evidence_refs、model、prompt version、tokens、cost、elapsed、status、stop_reason。支持按 `run_id` 回放。

### 4.8 评测

| 层级 | 内容 |
|---|---|
| 组件 | parser、retrieval、rerank、SQL、tool schema |
| 轨迹 | route、plan、tool selection、args、evidence coverage、stop reason |
| 任务 | 用户目标、引用、数字、文件、刷新恢复 |
| 线上 | 反馈、转人工、失败分类、回归样本 |

指标：任务成功率、引用正确率、工具参数准确率、拒答正确率、人工接管率、p95、单任务成本。

---

## 5. 与现有代码的映射

| 现有 | 目标角色 | 建议 |
|---|---|---|
| `bounded_chat_agent.py` | Step Loop + tool wiring | 保留 create_agent；拆出 state/budget/policy；减少 prompt policy |
| `bounded_agent_runs.py` | Run Store | 增加 typed state；多进程时换 lease store |
| `bounded_agent_online.py` | Run lifecycle/SSE | 保留；补 step trace/stop reason |
| `managed_skill_run_service.py` | TaskService | 保留；Office 作为 long-running task |
| `QueryEnvelope` / `RoutePlan` | Policy input | 复用；不要另造 plan |
| `ToolResult` / `Evidence` | Evidence contract | 复用；工具结果归一化 |
| `Evidence/Analysis/Delivery` | 强制 stage | 从“工具之后的代码”变成“typed gate” |
| `events.py` / `sseParser.ts` | Event envelope | 保留；补 event id/resume/run terminal |
| `db.py` | Persistence | 单机 SQLite 可接受；多用户需独立决策 |

---

## 6. 迁移路径

### Phase 0：盘点与决策（0.5–1 人日）

- 盘点当前工具：atomic/composite/task/submission/compat；
- 确认主 Agent 可见工具数量；
- 确认 A/B 部署形态；
- 确认 `existing_runtime` 的 sunset 条件。

### Phase 1：Typed State + Budget（2–3 人日）

- 新增 `AgentRunStateV1`、`StepRecordV1`、`BudgetV1`；
- 先做兼容读写，不改变行为；
- 加 `max_steps`/`deadline`/`stop_reason`；
- 回归现有 chat/attachment/knowledge 流程。

### Phase 2：Tool Taxonomy + PolicyGate（3–5 人日）

- 给工具加 `ToolContractV1` 元数据；
- 把 `submit_*` 从工具改为 Stage；
- 把 `existing_runtime` 标记为 compat；
- 把权限/版本/槽位校验集中到 PolicyGate；
- 减少主 Agent 可见工具到 5–9 个。

### Phase 3：Evidence/Analysis/Delivery 强制（3–5 人日）

- Loop 只产出 Candidate；
- EvidenceGate/AnalysisGate/DeliveryGate 成为 typed stage；
- 主 Agent 不能直接写最终事实；
- 引用/限制/拒绝统一由 stage 产出。

### Phase 4：长任务 + HITL（3–5 人日）

- Office/report/KB publish 统一 Task 合同；
- `start_task`/`get_task`/`cancel_task`；
- ApprovalRequest + dry-run + rollback；
- 重启/取消/超时测试。

### Phase 5：Observability + Eval（3–5 人日）

- Step span、trace、token/cost、stop reason；
- 轨迹评测集；
- 失败分类/回归；
- 线上反馈闭环。

### Phase 6：部署形态（按 A/B）

- A 单机：接受 SQLite/单进程，补备份恢复；
- B 多用户：lease store、队列、TLS/反代、租户隔离、并发压测。

---

## 7. 验收标准

| 项 | 标准 |
|---|---|
| 步数/预算 | 每个 run 有硬 `max_steps`/`deadline`；超限有 `stop_reason` |
| 状态 | `AgentRunStateV1` 可校验、可迁移、可回放 |
| 工具 | 每个工具带 side_effect/approval/timeout/idempotency |
| 主 Agent 工具数 | 5–9 个 capability；`existing_runtime` 有 sunset |
| 证据 | Loop 只出 Candidate；Evidence/Analysis/Delivery 强制 |
| 长任务 | `start_task`/`run_id`；重启/取消/超时有证据 |
| HITL | 高风险动作有 approval + payload hash + audit |
| 观测 | 每个 step 可追踪；run 可回放 |
| 评测 | 轨迹级指标；不是只看最终答案 |

---

## 8. 待决策

| 编号 | 决策 | 影响 |
|---|---|---|
| D0 | A 单机桌面 / B 多用户 Web | 决定存储、并发、部署 |
| D1 | `existing_runtime` 保留多久 | 决定兼容适配器 sunset |
| D2 | `submit_*` 是否改为 Stage | 决定 loop 出口和 Evidence 强制 |
| D3 | 主 Agent 可见工具上限 | 决定工具分组/路由 |
| D4 | 是否引入 HITL 审批 | 决定高风险动作范围 |
| D5 | 是否引入 durable execution | 决定长任务恢复语义 |

---

## 9. 结论

你的“单主 Agent + 工具”思路不需要推翻。需要做的是把它从：

> **一个主 Agent + 一堆工具 + 兼容委派**

升级为：

> **一个主 Agent + 少量粗粒度能力 + typed task state + 确定性 policy + 强制 Evidence/Analysis/Delivery + HITL + 轨迹评测。**

这不是多 Agent，也不是重写五层，而是把现有能力收拢到更清晰的合同里。先做 Phase 1/2，收益最大、风险最小；Phase 3 之后再谈 HITL 和 durable execution。
