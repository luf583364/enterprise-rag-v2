# DSH 启发的企业 Skill Runtime 设计草案 v0.1

> 状态：`ACCEPTED / IMPLEMENTATION_GATED`；`D-01` 至 `D-12` 均已接受。本文不表示任何运行时能力已经接线或获准切流。
>
> 日期：2026-09-01
>
> 适用仓库：`enterprise-rag-v2`
>
> 本文只形成设计，不授权运行时接线、数据库迁移、Feature Flag 启用、第三方插件安装或生产切流。

## 0. 如何逐项审查本文

本文把关键选择编号为 `D-01` 至 `D-12`。Owner 可以按章节逐项回复：

- `接受 D-xx`
- `修改 D-xx：……`
- `暂缓 D-xx`
- `拒绝 D-xx：……`

全部关键决策已确认并分别形成范围受限 ADR。后续仍须逐批通过合同、配置、测试、Owner Gate 和回滚检查，才能进入对应实施批次；设计接受不等于运行时接线、启用或生产切流。

### 状态标签

| 标签 | 含义 |
|---|---|
| `CURRENT_PRIMARY` | 已在特定正式路径中作为当前权威行为 |
| `FOUNDATION_AVAILABLE` | 合同或基础实现已存在，但不代表所有聊天路径均已切流 |
| `PROPOSED` | 本文建议，尚未实现或启用 |
| `DEFERRED` | 有价值，但当前阶段明确延期 |
| `OUT_OF_SCOPE` | 本设计明确不做 |

---

## 1. 执行摘要

### 1.1 建议结论

本项目可以参考 DeepSeek Harness（下称 DSH），但采用的是“结构原则适配”，不是引入 DSH Runtime。

建议借鉴：

- Service Definition / Provider / Consumer 分离；
- 作用域感知的 Skill Catalog；
- Skill 摘要与完整定义的渐进式披露；
- 类型化 Tool 输入输出和统一执行管道；
- Todo、Goal、Tool、Skill 相互分离；
- 追加式审计事实、CAS Revision、限次执行；
- 一次性、封闭结果、Fail Closed 的审批机制。

必须保留：

- 唯一五层主链：`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；
- `ExecutionPlan` 作为唯一工具 DAG；
- `PlanExecutor` 作为唯一 capability Micro DAG 调度器；
- `ScopeGrant`、Capability Allowlist、Source/Entity、Row/Field Policy、只读执行、预算、审计和 Release Provenance；
- 所有工具结果必须先进入 Evidence，不能从 Skill 直达 Analysis 或 Delivery；
- Frontend 不拥有执行事实：回答/报告只消费 Delivery 视图，实时进度只消费独立的 AgentRun 安全只读投影。

### 1.2 一句话定位

> 企业 Skill 是“经发布、经授权、可被模型提议、只能由服务端裁决并编译为现有 ExecutionPlan 的版本化声明”，不是 Markdown 脚本、动态插件代码或第二套 Agent Loop。

### 1.3 第一阶段产品范围

第一阶段只建议支持内置、只读、无副作用的 `E0` Skill，例如：

- 授权知识库检索；
- 精确业务查询；
- 已批准口径的描述性分析；
- 基于已验证证据的报告请求。

写操作、跨会话长期任务和第三方 Skill 市场均不属于第一阶段。

本项目产品边界固定为**单企业内部部署和使用**。多租户 SaaS 不是延期项，而是 `OUT_OF_SCOPE`。

---

## 2. 背景与问题定义

用户希望系统能够：

1. 根据自然语言目标自主选择合适的 Skill；
2. 组合多个 Skill 完成复杂任务；
3. 用 Todo/任务进度展示 Agent 正在做什么；
4. 后续扩展更多企业能力，而不持续修改聊天主流程；
5. 保持企业需要的权限、审批、审计、数据隔离和回滚能力。

如果直接实现“LLM 看到所有 Skill 后自由调用”，会产生以下结构性风险：

- 模型输出变成授权决定；
- Skill 自己建立工具循环或重试，形成第二 DAG；
- Todo 与真实执行状态漂移；
- Skill 直接访问数据库、向量库或外部网络，绕过 ScopeGrant；
- 多个 Skill 分别生成 Evidence、Citation 或最终答案；
- 动态插件和文件型 `SKILL.md` 进入生产供应链；
- 写操作超时后被重复执行；
- 运行中解析 `latest` Skill，导致恢复和审计无法复现。

因此，本设计要解决的不是“增加一个 TodoList 页面”，而是建立一个受治理的 Skill 发现、选择、编译、执行和进度投影接缝。

---

## 3. 当前项目事实与约束

### 3.1 不可改变的架构权威

当前权威运行时是：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

来源：

- [五层运行时与独立 Delivery 边界](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [系统运行手册](../architecture/system_operating_guide.md)
- [LangGraph-ready Runtime Foundation](../decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md)

Skill 能力不得新增第二条顶层编排链，也不得跨层读写基础设施。

### 3.2 已有可复用基础

| 现有能力 | 当前作用 | 本设计如何复用 |
|---|---|---|
| `GoalRouting / RoutePlan` | 识别业务目标、澄清和请求范围 | 继续决定“要完成什么”，不直接选工具 |
| `AuthorizedScopeGrant` | 固定请求级授权边界 | Skill 候选、编译和执行只能缩窄该范围 |
| `AgentRunRegistry` | 角色、Capability、Source、Entity 注册 | 保持授权事实源，不塞入 Skill 正文 |
| `ExecutionPlan` | 单步/复合 DAG、依赖、预算、Evidence 要求 | 作为所有 Skill 执行的唯一编译目标 |
| `ExecutionScopeBinding` | 固定 actor、role、scope、runtime 和数据策略 | Skill Selection 必须与其形成闭包 |
| `PlanExecutor` | 依赖、预算、取消、超时、授权和结果校验 | 继续作为唯一 Micro DAG 调度器 |
| `AgentRunState V2/V3/V4` | Revision、Lifecycle、Next Action、安全错误和 Artifact Ref | 作为任务进度的事实来源 |
| `ToolResultEnvelope` | 统一工具结果与 Provenance | Skill 结果必须使用该路径进入 Evidence |
| `OrchestrationGraphView` | 管理/观测用执行图 | 可提供投影思路，但不能直接暴露给普通用户 |

### 3.3 当前状态不能被设计稿夸大

- 文档 RAG 和部分受治理分析已有完整五层闭环；
- 通用 business/db/hybrid 的统一运行时仍存在 `CONTROL_PLANE_ONLY` 或兼容路径；
- AgentRun 的版本化合同和调度基础已经存在，但不能宣称所有能力都已统一切流；
- AgentRunState 尚未成为所有主聊天流量的统一事实源，当前 request-scoped Artifact Resolver 仍是内存 TTL/容量容器；
- 当前 Artifact/恢复能力不能自动等同于跨进程、跨天的企业任务调度；
- 私有资源授权 V2 仍有 Shadow 路径，不能在 Skill 设计中宣称已全面 Enforce；
- admin 的功能权限是冻结快照；新增 Skill 或权限不会、也不应自动赋予 admin；
- 本项目不引入 `tenant_id` 或多租户隔离体系；`workspace` 只保留其现有业务语义，不承担租户职责；
- 生产级写操作审批、Effect Outbox、补偿和第三方插件治理尚未完成。

---

## 4. DSH 官方基线与采纳矩阵

### 4.1 官方状态

截至本文审查日期，DSH 官方仍标识为 Developer Preview，并明确说明尚未经过安全审计，不应视为安全或生产就绪。其 Sandbox、审批和权限机制只能降低风险，不能保证隔离。

官方资料：

- [DeepSeek Harness 官方仓库](https://github.com/deepseek-ai/deepseek-harness)
- [官方架构](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)
- [官方安全声明](https://github.com/deepseek-ai/deepseek-harness/blob/master/SAFETY.md)

因此，本项目不把 DSH 包、Alpha API、磁盘格式或 Agent Loop 引入生产依赖。

### 4.2 采纳/改造/拒绝

| DSH 结构 | DSH 定位 | 本项目决策 |
|---|---|---|
| Everything is a Plugin | 全部组件可组合、可替换 | `改造`：只在声明式 extension point 内替换实现 |
| Service / Provider / Consumer | 接口、实现、消费方分离 | `采纳` |
| Skill Registry | 可选模型说明和指导 | `采纳`其 Catalog/渐进披露；不当执行器 |
| Tool Registry | 类型化真实动作入口 | `映射`到现有 AgentTool/Capability/PlanExecutor |
| Todo | Session 内三态列表、整表覆盖 | `仅借鉴交互`；真实状态由后端投影 |
| Goal | 同 Session、Revision、限轮次目标 | `借鉴原则`；不冒充跨天 Job 系统 |
| Session Event Log | Agent 交互的追加式事实源 | `局部采纳`到 AgentRun 审计，不全面改造成 Event Sourcing |
| Approval | 单次动作批准、Fail Closed | `采纳并增强`，必须绑定授权与计划 Hash |
| Sandbox | 文件效果隔离 | `补充措施`，不能替代数据权限和网络控制 |
| Subagent | 多 Provider、深度和能力限制 | `延期`；未来必须继承 ScopeGrant 严格子集 |
| Workflow | 模型编写 JavaScript 编排 | `拒绝` |
| 动态插件/热加载 | 运行时扩展和替换 | `第一阶段拒绝`，采用发布后不可变版本 |

官方子系统参考：

- [Skills](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/skills.md)
- [Tools](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/tools.md)
- [Todo](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/todo.md)
- [Goal](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/goal.md)
- [Session](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/session.md)
- [Approval](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/approval.md)
- [Sandbox](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/sandbox.md)

---

## 5. 领域词汇与所有权

### 5.1 统一定义

| 概念 | 定义 | 唯一所有者 |
|---|---|---|
| `GoalSpec` | 本次请求要完成的业务语义目标 | Query Routing |
| `Capability` | 系统授权原语，例如知识检索、只读查询 | Control Plane / Registry |
| `Tool` | 一个 Capability 的受控执行适配器 | Execution |
| `Enterprise Skill` | 版本化、无凭据、声明式的能力使用/组合合同 | Execution extension point |
| `Skill Summary` | 可向模型披露的安全名称和用途摘要 | Skill Catalog |
| `Skill Selection` | 模型提出、服务端裁决后的精确 Skill 引用 | Execution planning |
| `ExecutionPlan` | 唯一可执行 DAG | Execution |
| `Task Progress` | 从执行事实派生的用户安全进度视图 | AgentRun orchestration read model（跨层只读观测，不是第六运行层） |
| `Durable Objective` | 跨轮次/跨进程的长期目标 | `DEFERRED` 独立 Job 边界 |
| `Business Todo` | 用户真实创建、修改、完成的业务待办 | 独立 E1 业务 Capability |

### 5.2 四类 ID 的明确映射

当前项目已经存在三类不同 ID；新增 `skill_id` 后必须保持四者分离：

| ID 类型 | 示例 | 用途 |
|---|---|---|
| Functional Permission ID | `knowledge.query.execute` | 用户/角色是否拥有某项产品功能权限 |
| Execution Capability ID | `knowledge_search` | ExecutionPlan 可以调度的受控能力 |
| Source Capability ID | `knowledge_text_search` | 特定数据源实际支持的细粒度操作 |
| Skill ID | `knowledge.answer-policy` | 对能力使用或组合方式的版本化声明 |

关系固定为：

```text
skill_id
  -> requires functional_permission_id
  -> references execution_capability_id
  -> may require source_capability_id
  -> resolves to an exact adapter/provider contract version
  -> remains constrained by ScopeGrant
```

Skill Catalog 不能成为第四套授权事实源；admin 身份也不能跳过这组映射或自动获得新增权限。

### 5.3 明确禁止的混用

- Skill 不是 Capability：Skill 不能授予权限；
- Skill 不是 Tool：Skill 本身不持有连接、凭据或执行函数；
- Skill 不是 ExecutionPlan：Skill 只有经过授权和编译后才能执行；
- Task Progress 不是 Todo 数据库：它不能被前端随意修改；
- `GoalSpec` 不是长期 Job：它只表达本次请求的业务目标；
- 审批不是授权：用户同意不能扩大原有 ScopeGrant。

---

## 6. 方案比较

### 方案 A：直接引入 DSH Runtime

优点：能力丰富、插件机制完整、开发体验快。

缺点：

- 与现有 FiveLayerRuntime 和 PlanExecutor 重叠；
- DSH 当前为 Developer Preview；
- 动态插件、模型脚本、Shell 和通用 Agent Loop 与企业数据治理冲突；
- 会引入第二 Session/Tool/Retry/Workflow 权威。

结论：拒绝。

### 方案 B：适配 DSH 结构原则到现有运行时

优点：

- 最大限度复用现有合同和安全控制；
- Skill 可模块化扩展；
- 不引入第二 DAG；
- 首版 Primary 按固定版本独立 Owner Gate、Canary 和回滚；可使用独立、被动的 Resolver Shadow 记录安全候选与服务端校验，但模型/版本升级对比 Shadow 仍延期；
- 对未来 Provider、审批和长期任务保留扩展点。

缺点：需要自己定义企业合同和管理发布流程，不能直接享用 DSH 全部插件。

结论：推荐。

### 方案 C：只增加 TodoList，不建设 Skill Catalog

优点：实现简单、前端很快可见。

缺点：只能展示模型写出的计划，不能解决授权选择、版本、执行、审计和扩展问题。

结论：只能作为临时 UI，不满足目标。

---

## 7. 目标架构

### 7.1 高层结构

```mermaid
flowchart LR
    U[用户请求] --> QR[Query Routing\nGoalSpec / RoutePlan]
    QR --> SG[Authorized ScopeGrant]
    SG --> AS[Authorized Skill Snapshot]
    AS --> SR[Skill Resolver\n模型只提出 Candidate]
    SR --> SV[Selection Validator\n确定性裁决]
    SV --> SC[Skill Plan Compiler]
    SC --> EP[ExecutionPlan\n唯一 Micro DAG]
    EP --> PE[PlanExecutor]
    PE --> TR[ToolResultEnvelope]
    TR --> EV[Evidence]
    EV --> AN[Analysis]
    AN --> DE[Delivery]
    DE --> UI[回答 / 报告]

    EP -.只读事实.-> TP[AgentRun Progress Projector]
    PE -.只读事实.-> TP
    RS[AgentRunState] -.只读事实.-> TP
    TP --> UI2[TaskProgressView]

    CP[不可绕过控制面\nRBAC / Capability / Scope / Policy\nBudget / Audit / Release] -.约束.-> AS
    CP -.约束.-> SV
    CP -.约束.-> PE
    CP -.脱敏约束.-> TP
```

### 7.2 DSH 三角色在本项目中的映射

```text
Service Definition
  SkillCatalogProvider / SkillResolver / SkillPlanCompiler Protocol

Provider
  BuiltInSkillCatalogProvider（第一阶段唯一 Provider）
  PublishedSkillCatalogProvider（后续受控发布）

Consumer
  Execution Planner 使用的 Authorized Skill Snapshot
  管理端只读 Skill Catalog
  AgentRun orchestration read model 产生的 Task Progress View
```

Provider 与 Consumer 只依赖稳定 Protocol 和 DTO，不相互导入具体实现。

### 7.3 关键边界

1. Query Routing 只产生 Goal、语义依赖和请求范围，不选择工具；
2. Skill Resolver 位于 Execution planning 边界；
3. 模型输出永远是 `SkillSelectionCandidate`，不是执行命令；
4. 服务端固定 Catalog Release、Skill Version 和 Digest；
5. Skill Plan Compiler 只能实例化已发布的计划模板；
6. 所有节点进入现有 ExecutionPlan；
7. PlanExecutor 再次校验每个节点的 Capability 和 Scope；
8. ToolResult 必须经过 Evidence；
9. Task Progress 由独立的 AgentRun orchestration read model 只读投影，不属于新的运行层，也不反向驱动执行。

---

## 8. 组件设计

### 8.1 `SkillDefinitionV1`

一个生产 Skill 是不可变声明，不含代码、SQL、DSN、Token、连接串或客户数据。

建议字段：

```text
schema_version
skill_id                  # 必须带命名空间，如 knowledge.answer-policy
skill_version             # 精确版本，不允许运行中解析 latest
content_digest
display_name
safe_description
owning_layer              # 第一阶段固定 execution
supported_goal_ids
effect_class              # E0/E1/E2/E3
required_functional_permission_ids
required_execution_capability_ids
required_source_capability_ids
tool_contract_refs
input_schema_ref
output_contract_ref
instruction_artifact_ref  # 可选、经发布的模型说明
plan_template_ref          # 受限声明式模板
budget_ceiling
timeout_policy_ref
compatibility_refs
feature_flag
status                    # draft/validated/published/deprecated/revoked
publisher_ref
created_at
```

规则：

- `extra=forbid`；
- 内容 Hash 和版本不可变；
- `skill_id` 同名不能通过“更近 Scope”覆盖；必须用命名空间和显式版本；
- deprecated 只阻止新 Run；revoked 可阻止尚未产生副作用的旧 Run；
- Skill 只引用 Capability 和模板，不引用具体数据库实现。
- Provider 最终必须适配现有 `AgentToolV2`，并输出 `ToolResultEnvelopeV2`；不得定义第二套工具结果。
- 当前静态 ToolName 的任何扩展都必须通过版本化合同和兼容性测试，不能由 Skill Manifest 暗中新增。

### 8.2 `SkillCatalogReleaseV1`

Skill Catalog 必须使用发布模型，而不是扫描目录后即时生效。

```text
catalog_release_id
revision
content_hash
skill_refs[]
application_release_id
policy_revision
published_by
published_at
status: candidate/active/retired/revoked
```

第一阶段只有仓库内审核过的 Built-in Skill 可以进入 Catalog。远程、用户目录、第三方 Plugin、MCP 自动导入均不进入该版本。

### 8.3 `AuthorizedSkillSnapshotV1`

这是请求级、经过授权过滤、可向模型披露的 Skill 目录。

候选集合必须满足：

```text
active catalog skills
∩ RoutePlan supported goals
∩ actor effective functional permissions
∩ Execution/Source capabilities
∩ ScopeGrant authorized capabilities/resources
∩ runtime allowlist
∩ enabled Feature Flags
∩ compatible release/schema versions
```

向模型只披露：

- 精确 `skill_id` 和 `skill_version`；
- 安全名称和短描述；
- 支持的 Goal；
- 风险等级；
- 必填的业务参数名称。

不披露：

- 被拒绝或不可见 Skill 是否存在；
- SQL、物理表、索引、内部 Policy；
- Tool 实现名、凭据和连接信息；
- 其他用户、部门或组织资源；
- 内部评分和安全规则细节。

### 8.4 `SkillResolver`

Resolver 可以使用 LLM，但只负责生成不可信候选：

```text
SkillSelectionCandidateV1
  request_ref
  route_plan_ref
  authorized_catalog_snapshot_ref
  selected_skill_refs[]
  proposed_bindings
  confidence
  unresolved_inputs[]
```

模型不得输出：

- Tool Name；
- SQL 或查询脚本；
- 任意 Resource ID；
- 权限、角色或 Policy；
- 自定义重试、循环、并行数量；
- 未出现在 Authorized Snapshot 中的 Skill。

### 8.5 `SkillSelectionValidator`

确定性裁决器负责：

- Skill 必须来自当前 Authorized Snapshot；
- 版本、Digest、Catalog Release 必须精确匹配；
- Goal 与 Skill 支持范围闭合；
- 参数经过类型和确定性业务槽校验；
- Scope 只能缩窄，不能扩大；
- Effect Class 与当前阶段策略一致；
- 预算取用户、组织、Skill、RoutePlan 和系统上限的最小值；
- 复合 Skill 依赖无环且在现有节点上限内；
- 任一不确定项返回澄清、拒绝或安全降级，不静默换 Skill。

输出 `ValidatedSkillSelectionV1`，仍不是执行结果。

### 8.6 `SkillPlanCompiler`

Compiler 只能将已验证选择投影为现有 `ExecutionPlan`：

```text
ValidatedSkillSelectionV1
  + immutable plan template
  + ScopeGrant / ExecutionScopeBinding
  + Runtime Snapshot
  -> ExecutionPlan
```

禁止：

- Skill 内嵌另一个 Agent Loop；
- Skill 在执行时继续发现新 Skill；
- Skill 自己调用 Tool、数据库、向量库或网络；
- Skill 自己拥有 Retry、Delta 或 Compensation；
- Skill 绕过 PlanValidator 或直接生成 Evidence/Answer。

### 8.7 `TaskProgressProjector`

用户看到的“Todo”正式命名建议为 `TaskProgressViewV1`，只从以下事实派生：

```text
ExecutionPlan
+ ExecutionResultBatch
+ AgentRunState
+ 安全 Presentation Metadata
```

该 Projector 归属应用编排的只读模型，不归 Skill Catalog，也不属于 Delivery 运行层。Delivery 可以决定最终回答的展示结构，但不能读取 ExecutionPlan 来改写任务状态；Projector 也不能生成任何答案、结论或引用。

建议结构：

```text
agent_run_id
state_revision
overall_status
updated_at
items[]
  task_id              # 使用稳定 node_id 或安全派生 ID
  title                # 服务端发布的安全名称
  status               # pending/running/succeeded/empty/denied/
                       # failed/timeout/cancelled/skipped/waiting_user
  depends_on[]
  started_at?
  completed_at?
  duration_ms?
  attempt
  safe_reason_code?
  retryable
```

前端不得：

- 直接修改 item 状态；
- 把 Todo 完成当成 Tool 成功；
- 展示原始 Tool 参数、SQL、Prompt 或内部错误；
- 根据文本猜测依赖；
- 自行计算执行结果或重新触发节点。

已有 `OrchestrationGraphView` 可作为管理观测参考，但普通用户 DTO 必须是独立、最小化的 AgentRun 安全投影。它是跨层只读观测面，不参与五层业务结果流，也不能把未验证 Tool Payload 伪装成答案事实。

### 8.8 `DurableObjective`（延期）

DSH Goal 的 Revision、Paused/Blocked/Complete、限轮次和恢复后默认不自动激活值得借鉴，但本项目不能把当前 request-scoped AgentRun State 当成跨天任务系统。

当前 clarification 通常结束本次 Run；用户补充信息后会形成新的授权请求/Run。长期任务设计不能假设旧 Run 可以原地无限续跑。

未来若实施，至少需要：

- Durable Store；
- Worker、Lease 和 Heartbeat；
- Scheduler；
- Inbox/Outbox；
- Crash Recovery 和 Reconciler；
- 用户重新授权与 Scope 重验证；
- 通知策略；
- 跨版本 Resume 规则；
- 单独 ADR、Feature Flag 和 Owner Gate。

在上述基础完成前，长期 Goal 标记为 `DEFERRED`。

---

## 9. Skill 选择与执行时序

```mermaid
sequenceDiagram
    actor User as 用户
    participant QR as Query Routing
    participant Catalog as Skill Catalog
    participant Resolver as Skill Resolver
    participant Validator as Selection Validator
    participant Compiler as Plan Compiler
    participant Executor as PlanExecutor
    participant Progress as AgentRun Progress Projection
    participant Evidence as Evidence
    participant Analysis as Analysis
    participant Delivery as Delivery

    User->>QR: 自然语言请求
    QR->>QR: Goal/槽位/澄清/Scope 请求
    QR-->>Catalog: RoutePlan + ScopeGrant
    Catalog-->>Resolver: AuthorizedSkillSnapshot（摘要）
    Resolver->>Catalog: 加载选中 Skill 的精确定义
    Catalog-->>Resolver: Version + Digest + Published Definition
    Resolver-->>Validator: 不可信 Selection Candidate
    Validator->>Validator: Goal/Capability/Scope/参数/预算/风险校验
    alt 需要澄清或拒绝
        Validator-->>Delivery: typed clarify/refuse
        Delivery-->>User: 安全说明
    else 验证通过
        Validator-->>Compiler: Validated Selection
        Compiler-->>Executor: ExecutionPlan
        Compiler-->>Progress: Plan ref + 安全节点元数据
        Executor->>Executor: 每节点重新授权、预算、超时、取消
        Executor-->>Progress: AgentRunState + Result facts
        Progress-->>User: TaskProgressView（只读）
        Executor-->>Evidence: ToolResultEnvelope[]
        Evidence-->>Analysis: EvidenceBundle + Sufficiency
        Analysis-->>Delivery: VerifiedAnalysisResult
        Delivery-->>User: Answer / Report
    end
```

### 9.1 渐进式披露

参考 DSH，但增加企业约束：

1. 模型先看到授权目录中的摘要；
2. 只能加载目录中精确 Skill 的完整定义；
3. 完整定义必须与 Snapshot 中的 Version/Digest 一致；
4. 模型选择后，服务端重新校验；
5. 运行期间不重新解析 `latest`；
6. Catalog 发生变化只影响新请求，安全 revoke 除外。

---

## 10. 副作用与审批模型

### 10.1 Effect Class

| 等级 | 定义 | 第一阶段策略 |
|---|---|---|
| `E0_READ_ONLY` | 不改变业务或外部状态 | 授权范围内可自动执行 |
| `E1_REVERSIBLE_USER_WRITE` | 用户自有且可逆的写入 | `DEFERRED`；需明确请求、幂等和撤销 |
| `E2_SHARED_OR_EXTERNAL_WRITE` | 修改共享状态或向外发送 | `DEFERRED`；精确预览 + 单次审批 |
| `E3_PRIVILEGED_OR_IRREVERSIBLE` | 权限、Grant、Release、删除、财务等 | v1 禁止模型自治，至少双人复核 |

### 10.2 审批不等于授权

审批发生在计划验证之后、Effect 执行之前。`ApprovalReceiptV1` 至少应绑定：

- actor 和组织授权上下文；
- request / agent_run；
- ExecutionPlan ID、Revision 和 Hash；
- 精确 Skill、Tool、Capability Version；
- 规范化参数和目标资源摘要；
- ScopeGrant Ref/Hash 和 Revalidate 时间；
- Effect Class 和安全预览 Hash；
- 成本上限；
- Expiry；
- Nonce 和 Idempotency Key；
- 决策：`allowed_once/rejected/cancelled/unavailable`。

任一绑定发生变化，原审批失效。审批不能补足缺失 Capability，也不能扩大知识库、实体、行或字段范围。

### 10.3 写操作的持久化要求

开放 E1/E2 前必须具备：

- Durable Command / Effect 记录；
- 数据库唯一幂等约束；
- Transactional Outbox/Inbox；
- Provider 原生幂等键或明确的状态查询；
- Ambiguous Timeout 时禁止盲目重试；
- 由服务端预声明和实现的 Compensation；
- 取消、部分成功和恢复后的 Reconciliation。

模型不得动态生成补偿动作。

---

## 11. 安全与企业治理

### 11.1 授权交集

```text
可见 Skill
= Active Catalog
∩ Actor Effective Capability
∩ Resource Grant
∩ Goal Compatibility
∩ Runtime Allowlist
∩ Feature Flag
∩ Release Compatibility
```

任何后置 Hook、Provider、租户配置或审批都只能继续缩窄，不能把 Deny 变成 Allow。

### 11.2 Prompt/Skill/Tool Output 注入

- 只有服务端发布并固定 Digest 的 Instruction Artifact 能成为 Skill 指令；
- Knowledge Chunk、附件、网页和 Tool Output 永远是数据，不是系统指令；
- 模型输出只进入 Candidate DTO；
- Tool Output 只进入 ToolResult/Evidence；
- 不保存或审计模型思维链；
- 失败使用稳定 Reason Code，不把内部 Policy 细节返回前端。

### 11.3 供应链

第一阶段仅允许内置、审查过的 Adapter。未来第三方 Skill 至少需要：

- Publisher Identity；
- 签名和内容摘要；
- 不可变制品；
- SBOM、SAST/SCA、许可证和 Secret Scan；
- 依赖锁；
- Egress 域名、方法和协议白名单；
- Credential Broker，Skill 不直接持有密钥；
- Quarantine、Revoke 和 Kill Switch；
- 每个 Skill 独立 Shadow/Canary/Owner Gate。

未完成这些控制前，不建设开放 Skill/MCP 市场。

### 11.4 单企业部署边界

Owner 已确认本项目只在一个企业内部部署和使用，不建设多租户 SaaS。因此：

- 不新增权威 `tenant_id`；
- 不建设租户级 Catalog、Quota、Secret、Policy、缓存、索引或对象存储隔离；
- 不把 `workspace`、部门或角色重新解释为租户；
- 不为假设中的跨租户迁移提前增加表字段、唯一键或运行时分支；
- 不宣称具备 SaaS 多租户能力。

单企业不等于没有数据隔离。以下企业内部边界继续强制执行：

- 用户、部门、角色与功能权限；
- Knowledge Base、Source、Entity、Document 和 Attachment 授权；
- Row/Field Policy；
- Connector Credential、Egress 和只读数据访问；
- 审计、预算、发布与安全 Revoke。

如果未来商业模式发生根本变化，需要另立 ADR、数据迁移和全链路隔离方案；该变化不属于本设计或当前升级路线。

### 11.5 Sandbox 的定位

Sandbox 只是纵深防御。它不能替代：

- RBAC/ABAC；
- ScopeGrant；
- 数据库只读连接；
- 行列权限；
- 网络出口策略；
- 凭据代理；
- 容器或远端执行隔离；
- Plugin 供应链审查。

### 11.6 开发期 Skill 与生产 Skill 的边界

仓库现有 `.agents/skills/*/SKILL.md` 用于 Codex/人工开发流程、能力孵化和验收规范，不是生产运行时插件。第一阶段明确禁止服务端动态扫描或执行这些文件。

可以复用：

- 行为规范与提示模板；
- 合同提炼输入；
- 评估 fixture 和回归样例；
- 人工审核清单。

不能复用为：

- 生产 `SkillDefinitionV1` 的自动来源；
- 可执行脚本或 Tool Provider；
- 授权、安装或启用事实；
- 绕过正式 Catalog Release 的热加载目录。

---

## 12. 版本、状态与恢复

### 12.1 每次 Run 必须固定的版本

- application `release_id`；
- model/provider、prompt 和理解器版本；
- QueryEnvelope、Goal、RoutePlan Schema；
- Skill Catalog Release；
- 精确 Skill Version 和 Digest；
- Tool Adapter / Capability Version；
- input/output schema；
- Policy/RBAC Revision 和 Revalidate 时间；
- Runtime Data Profile、Source Binding；
- Knowledge Base Release 和 Index Version；
- Feature Flag / Config Hash。

执行期间禁止重新解析 `latest`。

### 12.2 生命周期

Skill 生命周期建议：

```text
draft -> validated -> published -> deprecated -> retired
                             \-> revoked
```

- `deprecated`：现有固定版本 Run 可继续，新 Run 不再选择；
- `retired`：正常结束生命周期；
- `revoked`：安全事件优先，未产生副作用的运行 Fail Closed；
- 已产生副作用的运行进入 Reconcile，不能伪造为回滚成功。

### 12.3 恢复原则

- 相同 Release/Schema/Skill/Policy 可验证恢复；
- 任一关键 Ref/Hash 不一致则拒绝恢复；
- 权限过期时必须重新授权；
- 安全 Revoke 优先于“完全复现旧版本”；
- 跨版本迁移必须显式 Adapter 和测试，禁止静默转换；
- 第一阶段不承诺跨进程长期恢复。

---

## 13. API、SSE 与前端设计边界

以下只是候选接口，不是本批授权的新 API：

```text
GET /api/skills/available
  -> 当前 actor 的安全 Skill Summary

GET /api/agent-runs/{agent_run_id}/progress
  -> TaskProgressViewV1

GET /api/console/skill-catalog
  -> 管理员只读 Catalog/Release/Health
```

第一阶段不提供普通用户安装 Skill、上传 `SKILL.md`、编辑 Tool、动态加载代码的接口。

### 13.1 前端表面

建议两个表面：

1. 对话内“任务进度”折叠卡片：只展示当前请求的安全步骤；
2. 管理端“Skill 目录”只读页：展示发布状态、版本、风险级别、依赖 Capability 和健康状态。

不建议第一阶段建设独立的个人 Todo 应用。

### 13.2 SSE

当前聊天 SSE 没有通用 AgentRun task/plan-node/skill-selection/approval 进度事件；现有管理员 Operation Snapshot 受审计权限保护，也不能直接复用为普通用户任务视图。

如果需要实时进度，新增事件必须是版本化 `TaskProgressViewV1` 的完整或明确 Patch，不允许前端自行拼状态。任何 SSE 变更必须同批更新：

- `apps/api/app/schemas/events.py`
- `packages/shared-types/`
- `apps/web/src/types/events.ts`
- `apps/web/src/utils/sseParser.ts`
- 对应回归用例

这属于后续实施批次，不在本文档批次修改。

---

## 14. 失败语义

| 场景 | 行为 |
|---|---|
| 无可用 Skill | 明确 `CAPABILITY_NOT_AVAILABLE`，不暴露被拒 Skill |
| 模型选择目录外 Skill | 拒绝 Candidate，零工具调用 |
| Skill Digest/Version 不一致 | `SKILL_VERSION_MISMATCH`，Fail Closed |
| ScopeGrant 过期或不一致 | 重新授权或拒绝，不能沿用旧 Scope |
| 参数缺失 | 有界澄清，不猜测高风险参数 |
| 计划有环/超预算 | 编译拒绝，零工具调用 |
| Tool 不可用 | Typed failure；不静默换 Tool |
| Tool 超时 | E0 可按既有策略处理；写操作 Ambiguous Timeout 禁止盲重试 |
| 部分 DAG 失败 | 依赖节点 skipped/blocked，保留已完成结果和限制 |
| Evidence 不充分 | 仅允许现有有界 Delta；不得扩大 Scope |
| 用户取消 | 阻止后续节点；已提交 Effect 进入 Reconcile |
| Approval 无响应 | `unavailable`，Fail Closed |
| Skill 被安全撤销 | 未执行部分终止；已产生副作用的进入审计和对账 |
| 进度投影失败 | 回答事实不改变；显示受控“进度暂不可用” |

静默 fallback 全部禁止。

---

## 15. 非功能要求

本文不擅自确定业务 SLA 数值，但实施前必须由 Owner 确认以下可量化目标：

| 类别 | 必须确定的指标 |
|---|---|
| 性能 | Catalog Snapshot、Resolver、Plan Compile 的 p50/p95/p99 |
| 容量 | 每目录 Skill 数、每请求候选数、摘要 Token、节点/深度/并发上限 |
| 成本 | 每请求 Token、Provider Calls、Rows、Bytes、Egress 和金额上限 |
| 可用性 | Catalog、Resolver、Approval、Progress Projection 的降级策略 |
| 可靠性 | RPO/RTO、Effect Outbox 恢复、重复执行率、Reconcile 时限 |
| 安全 | 授权拒绝正确率、跨 Scope 泄漏为零、Secret/Raw Row 泄漏为零 |
| 可观测性 | 每 Skill 成功率、拒绝率、审批率、超时率、取消率、p95 和成本 |
| 可维护性 | 每个 Skill 独立发布、禁用、回滚和兼容测试 |

现有 `ExecutionPlan` 的 64 节点硬上限继续生效。其余阈值在 Owner 审查和冻结评测后确定，不在设计稿中随意发明。

---

## 16. 测试与验收门禁

### 16.1 合同测试

- `extra=forbid`、不可变、Hash、Version、Revision；
- Catalog Release 与 Skill Ref 一致；
- Candidate 不能携带执行字段；
- Compiler 只输出现有 ExecutionPlan；
- TaskProgressView 不含内部 Tool 参数或敏感载荷。

### 16.2 授权与安全测试

- 未授权 Skill 不可见且不可猜测存在；
- 目录外、禁用、过期、撤销 Skill 必须拒绝；
- Skill、知识文档、附件和 Tool Output 注入不能触发新调用；
- ScopeGrant、Source、Entity、KB、Document、Row、Field 逐层缩窄；
- Approval 不能授权缺失 Capability；
- 直接调用和嵌套旁路均被阻断；
- 日志不得包含 SQL、Prompt、凭据、客户原始行或思维链。

### 16.3 计划与预算测试

- 环、未知依赖、超节点、超深度、超扇出；
- max calls、elapsed、token、row、byte、provider 和 cost ceiling；
- bounded replan 不得扩大预算或 Scope；
- 并发、取消、超时和依赖失败。

### 16.4 Effect/审批测试（开放 E1/E2 前）

- 参数或 Plan Hash 变化使审批失效；
- 过期、重放、重复点击和并发审批；
- Crash before/after Effect Commit；
- Outbox 重放；
- Ambiguous Timeout；
- 部分成功、补偿失败、取消竞态；
- Maker-Checker。

### 16.5 产品与回归测试

- 冻结 Skill 选择评测：正确选择、错误选择、应拒绝、应澄清；
- 现有知识、DB、分析、报告路径行为不变；
- Task Progress 与真实执行状态一致；
- disabled rollback 返回既有路径；
- `pytest`、`vitest` 和受影响 `tests/evaluation/` 全绿；
- SSE/DTO 变化满足铁律 #10。

---

## 17. Feature Flag 与回滚

建议按运行时组件拆分，最终名称需在实施计划中确认：

| 建议开关 | 作用 | 安全默认 |
|---|---|---|
| `FF_V2_SKILL_CATALOG_V1` | 发布并读取内置 Skill Catalog | `false` |
| `FF_V2_SKILL_RESOLVER_SHADOW_V1` | 独立被动观察：记录既有模型候选、服务端校验和安全拒绝原因；不改变 Primary、不执行 | `false` |
| `FF_V2_SKILL_FIXED_E0_COMPILATION_V1` | P2：仅允许固定 Pin 通过既有校验编译为 `ExecutionPlan`；不执行 | `false` |
| `FF_V2_SKILL_EXECUTION_V1` | P3 预留：允许已审批的现有执行器消费该 Plan；当前不实现 | `false` |
| `FF_V2_TASK_PROGRESS_VIEW_V1` | 输出用户安全进度视图 | `false` |
| `FF_V2_SKILL_EFFECT_APPROVAL_V1` | E1/E2 Effect 审批 | `false`，延期 |
| `FF_V2_DURABLE_OBJECTIVE_V1` | 跨会话长期目标 | `false`，延期 |

每个开关都必须：

- 进入 `FeatureFlags`；
- 同步根 `.env`、`.env.example`、local/example YAML；
- 在真实行为边界上生效；
- 覆盖 default-off、local-on、enabled、disabled rollback；
- 关闭后保留旧路径、日志、SSE 和数据控制；
- 修改 `.env` 后重启 API；
- 不能绕过任何授权或 Evidence 控制。

组件级 Feature Flag 与 Skill 级发布控制不是一回事。首版每个 Skill 仍以不可变的固定 Catalog Release、Owner Gate、Canary 和回滚受控发布。2026-09-02 业主单独批准了被动 Resolver Shadow：它只观察既有安全 Candidate 并复用服务端校验，不参与 Primary 选择、编译或执行。未来模型、Prompt、Provider 或多版本比较的升级 Shadow 仍延期。只有当某个 Skill 引入新的运行时 capability 时，才为该 capability 增加独立的 `FF_V2_*` 开关。

### 回滚顺序

```text
Task Progress View OFF
-> Skill Execution OFF
-> Skill Catalog OFF
```

回滚不会关闭 RBAC、ScopeGrant、Evidence 验证或审计。

---

## 18. 分阶段实施路线

### P0：合同与 ADR

- Owner 审查本文；
- 冻结词汇、边界和非目标；
- 发布 Skill Manifest、Catalog、Authorized Snapshot、Selection 和 Progress DTO；
- 不接主链、不新增流量。

### P1：内置 E0 Catalog

- 仅内置只读 Skill；
- 管理端只读目录；
- Immutable Release；
- 不让模型选择、不执行。

实施状态（2026-09-01）：已进入实现与验证。P1 只发布代码内固定的
`builtin-e0-skill-catalog`，管理读取使用既有 `system.runtime.read` 能力和
`FF_V2_SKILL_CATALOG_V1` 组件开关；它不是用户可用 Skill 投影，也不是
Skill 生命周期、选择、Plan 编译或执行入口。

### P2：固定版本 E0 直连预备（Primary 不依赖 Shadow）

实施状态（2026-09-01）：已完成隔离实现与合同验证，尚未接入 P3 执行。

- 一个 Owner 已批准的精确 Skill Pin 只可映射到既有签名模板：
  `knowledge.answer-policy@1.0.0` → `knowledge.question_answer` →
  `knowledge_search`；
- Primary 不引入模型 Candidate、Resolver 或比较链路；独立被动 Resolver Shadow 不向本链路回写任何结果；
- 编译前完整校验 Catalog Release、功能权限、Execution Capability、
  Source Capability、ScopeGrant 时效、Runtime 版本、预算和既有
  `PlanValidator`，并经既有 `ExecutionScopeBinding` 绑定；
- 编译结果只能是一个现有、已绑定的 `ExecutionPlan`；P2 不创建 Tool
  Context、不调用 `PlanExecutor`，也不构成用户可用执行入口；
- `FF_V2_SKILL_FIXED_E0_COMPILATION_V1` 是默认关闭的 P2 kill switch；
  关闭时在构造 Plan 前稳定拒绝。P3 前冻结该固定版本的验收与安全拒绝集。

### P3：E0 Primary + Task Progress

实施状态（2026-09-02）：D-13 已接受，真实 `CurrentOrchestrationRuntime -> PlanExecutor`
合同测试、治理回放断言、后端全量与受影响冻结回归均已通过，P3 内部技术门禁为绿色；
这不是聊天接线或生产切流。P3 只增加内部、默认关闭的
`ExecutionBatch-first` 适配器：P2 的精确绑定 `ExecutionPlan` 通过既有
`CurrentFiveLayerRuntime` 和唯一 `PlanExecutor` 产生一份
`ExecutionResultBatch`，后续仅消费该批次。证据不足不再检索、不生成 Delta，
P3.5 才能讨论受控的只读修订。TaskProgress 只投影
`ExecutionPlan + ExecutionResultBatch + AgentRunState`，本批不增加 API 或 SSE。

P3.5 所需的真实系统性 Bad Case 三段证据当前为零，故 P3.5 进入门禁仍为红色。

- 通过 Owner Gate 的单个 Skill 编译进入现有 ExecutionPlan；
- PlanExecutor 执行；
- 结果进入 Evidence；
- 上线 TaskProgressView；
- 每个 Skill 独立 Canary 和回滚。

### P4：E1/E2 Effect

- 前置条件：Approval Receipt、Durable Effect、Outbox/Inbox、幂等、补偿和 Reconcile 全部完成；
- 先 E1，再 E2；
- E3 继续禁止自治。

2026-09-03 状态：Owner 已批准从 `P4-A` 治理基础开始，已完成并通过仓库门禁的
`P4-A1` 不可变合同和纯准入校验。`P4-A2` 已形成持久化/Outbox/Inbox 的待审
合同、ADR 和实施计划，但尚未实现 DTO、数据库或 Store；`P4-A3` 的补偿/
Reconcile/审计以及 `P4-B` 的具体业务写能力均未开始。
P4-A1 不接入路由、聊天、SSE、数据库、Tool 或执行器，不改变 E0-only Skill
Manifest，也不使 P4 总门禁转绿。详见
`docs/decisions/2026-09-03-governed-effect-foundation-p4-a-v1.md`。
P4-A2 提案见
`docs/decisions/2026-09-03-governed-effect-durable-store-p4-a2-proposed-v1.md`。

### P5：Durable Objective

- 前置条件：持久 Store、Worker、Lease、Scheduler、恢复、重新授权和通知完成；
- 单独 ADR；
- 恢复后默认不自动激活。

### P6：单企业受控 Provider 生态

- 前置条件：Skill 供应链和生产发布控制面完成；
- 只允许企业批准的内部或外部 Provider；
- 不建设 Tenant Authority 或多租户市场。

任一 Phase Gate 未绿，不进入下一阶段。

---

## 19. 建议代码归属（仅规划，不创建）

```text
apps/api/app/domain/skill_runtime/
  manifest.py
  catalog.py
  selection.py
  effects.py                 # 延期

apps/api/app/domain/agent_run/
  progress.py                # 只读安全投影合同

apps/api/app/application/
  skill_catalog_provider.py
  authorized_skill_snapshot_service.py
  skill_resolver.py
  skill_selection_validator.py
  skill_plan_compiler.py
  agent_run_progress_projector.py

apps/api/app/infrastructure/
  skill_catalog/             # 首版仅内置、受审查 Provider

packages/shared-types/src/
  skill-runtime.ts
  task-progress.ts

apps/web/src/
  components/task-progress/
  modules/console/pages/SkillCatalogPage.vue
```

约束：

- Domain 不导入 FastAPI、SQLAlchemy、Vue、LLM SDK 或 DSH；
- Provider 通过 Protocol 注入；
- Planner/Compiler 不直接访问数据库；
- Tool 实现继续位于现有 Execution 接缝；
- 若某一 Skill 要修改两个相邻层合同，必须独立 ADR 和 Owner Review。

---

## 20. Owner 决策清单

| ID | 待确认决策 | 本文建议 | Owner 结论 |
|---|---|---|---|
| `D-01` | 是否直接依赖 DSH Runtime | 否，只参考结构原则 | 已接受（2026-09-01） |
| `D-02` | Skill/Capability/Tool 是否分离 | 是，三者职责不可混用 | 已接受（2026-09-01） |
| `D-03` | 模型是否拥有最终 Skill 执行权 | 否，模型只提议，服务端裁决 | 已接受（2026-09-01） |
| `D-04` | 第一阶段 Skill 范围 | 仅内置 E0 只读 Skill | 已接受（2026-09-01） |
| `D-05` | Skill 最终执行入口 | 只能编译为现有 ExecutionPlan | 已接受（2026-09-01） |
| `D-06` | Todo 的事实来源 | ExecutionPlan + ResultBatch + AgentRunState 投影 | 已接受（2026-09-01） |
| `D-07` | 是否同时做个人业务 Todo | 否，后续作为独立 E1 Capability | 已接受（2026-09-01） |
| `D-08` | 是否现在做跨会话长期 Goal | 否，等 Durable Job 基础完成 | 已接受（2026-09-01） |
| `D-09` | 写操作风险边界 | E0 自动；E1/E2 延期并审批；E3 禁止自治 | 已接受（2026-09-01） |
| `D-10` | 是否现在开放第三方 Skill/MCP 市场 | 否，完成供应链控制后再议 | 已接受（2026-09-01） |
| `D-11` | 是否建设多租户企业 SaaS | 否，产品固定单企业内部部署；多租户 `OUT_OF_SCOPE` | [已接受（2026-09-01）](../decisions/2026-09-01-single-enterprise-deployment-boundary-v1.md) |
| `D-12` | 发布策略 | 首版组件级 Flag + Skill 级固定不可变发布、Canary、Owner Gate；升级对比 Shadow 延期；被动 Resolver Shadow 后经业主独立批准 | 已接受（2026-09-01），局部表述由 2026-09-02 Resolver Shadow ADR 修订 |

---

## 21. ADR 候选决策文本

> enterprise-rag-v2 采用 DeepSeek Harness 的 Capability Seam、Service Definition / Provider / Consumer 分离、Skill 渐进式披露、类型化 Tool Pipeline、Todo/Goal 分离、追加式审计和 Fail-Closed Approval 等结构原则；不引入或复制 DeepSeek Harness Agent Loop、模型脚本 Workflow、动态插件安全模型或当前预发布运行时。所有 Enterprise Skill 执行必须先经过请求级授权过滤、版本固定和确定性校验，再编译进入现有唯一 ExecutionPlan，并继续遵守 Query Routing → Execution → Evidence → Analysis → Delivery 五层主链及不可绕过的数据控制面。

DSH 依赖边界的 `D-01`、Skill/Capability/Tool 分离的 `D-02`、“模型提议、服务端裁决”的 `D-03`、首期 E0 范围的 `D-04`、唯一执行入口的 `D-05`、任务进度只读投影的 `D-06`、业务 Todo 延期至独立 E1 Capability 的 `D-07`、Durable Objective 延期至 Durable Job 基础的 `D-08`、Effect Class 边界的 `D-09`、第三方 Skill/MCP 市场延期的 `D-10`、单企业部署边界的 `D-11` 与发布治理的 `D-12` 均已固化为范围受限 ADR。每一项运行时实施仍需单独 Owner Gate，不得把设计接受解释为已启用能力。

---

## 22. 验收定义

设计阶段完成的标准：

- Owner 已逐项审查 `D-01` 至 `D-12`；
- 术语、第一阶段范围和明确延期项无歧义；
- DSH 采纳/拒绝矩阵得到确认；
- 不存在第二 Agent Loop、第二 DAG 或授权旁路；
- Skill、Capability、Tool、Goal、Task Progress 边界明确；
- 安全、审批、版本、恢复、测试和回滚均有明确 Gate；
- 形成 Accepted ADR 后再进入实施计划。

本设计稿的形成不表示运行时能力已完成，也不表示可以切换生产流量。
