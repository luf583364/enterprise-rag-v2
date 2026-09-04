# Enterprise Skill Runtime：v0.1 之后的升级路线

> 状态：`PROPOSED / OWNER_REVIEW_REQUIRED`
>
> 日期：2026-09-01
>
> 基线：[DSH 启发的企业 Skill Runtime 设计草案 v0.1](2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md)
>
> 产品边界：[单企业部署边界 V1](../decisions/2026-09-01-single-enterprise-deployment-boundary-v1.md)
>
> 本文只规划 v0.1 完成后的升级，不修改、不替代、不扩写 v0.1 草案，也不授权任何运行时接线或生产切流。

## 0. 本文回答什么

v0.1 负责把核心概念、边界和首期 E0 方向设计清楚。本文只回答三个后续问题：

1. v0.1 之后还需要升级几次；
2. 每次升级具体优化什么、交付什么、暂时不做什么；
3. 经过这些升级后，系统最终达到什么效果。

建议在 v0.1 之后进行 **6 次产品级升级**：

```text
v0.1 设计与领域地基
  -> v0.2 受治理 Catalog
  -> v0.3 单 Skill E0 自主执行
  -> v0.4 复合 E0 + 真实任务进度 + 企业只读 GA
  -> v0.5 受治理写操作
  -> v0.6 跨会话长期任务
  -> v1.0 单企业 Agent 能力平台
```

工程实现可以在每个版本内部继续拆成小批次，但产品路线只保留这 6 次升级，避免版本过碎。

---

## 1. v0.1 是不可被后续路线改写的基线

后续所有版本继续遵守：

- 唯一主链：`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；
- 唯一可执行 DAG：`ExecutionPlan`；
- 唯一 capability 调度器：`PlanExecutor`；
- 模型只提出 Skill 候选，服务端拥有最终裁决权；
- Skill、Capability、Tool、Goal、Task Progress 互不混用；
- Skill 不能授予权限、持有凭据、直接执行 Tool 或生成最终答案；
- 所有结果必须经过 Evidence、Analysis 和 Delivery；
- Todo/任务进度不能成为第二套执行状态；
- 第一条生产路线只支持内置 `E0_READ_ONLY` Skill；
- 任何新版本都必须可关闭、可回滚、可审计。

后续升级是在这些边界内补齐能力，不重新设计 Harness 主干。

---

## 2. 六次升级总览

| 版本 | 核心主题 | 用户得到什么 | 企业得到什么 | 版本终点 |
|---|---|---|---|---|
| `v0.2` | 受治理 Skill Catalog | 暂无新执行行为 | 能发布、授权过滤、查看和撤销内置 Skill | Catalog 基础可用 |
| `v0.3` | 单 Skill E0 自主执行 | 模型可安全选择一个只读 Skill 完成请求 | 第一次证明 Skill 走通现有五层主链 | E0 Canary 可用 |
| `v0.4` | 复合 E0、Task Progress、生产加固 | 能完成多步骤只读任务并显示真实进度 | 具备审计、灰度、告警、回滚与容量门禁 | **企业只读 Agent GA** |
| `v0.5` | 受治理写操作 | 可执行有限的创建、更新、发送等操作 | 审批、幂等、Outbox、补偿和对账完整 | E1/E2 自动化可用 |
| `v0.6` | Durable Objective | 可运行跨会话、跨进程的长期任务 | 具备 Job、Worker、Lease、恢复和重新授权 | 长任务可用 |
| `v1.0` | 单企业能力平台与受控 Provider 生态 | 企业内部各角色可使用批准的 Skill/Provider | 统一治理、供应链、凭据和网络控制完整 | **单企业 Agent 平台完成** |

其中：

- `v0.4` 是当前最重要、最值得优先投入的产品终点；
- `v1.0` 是长期平台终点；
- `v0.5`～`v1.0` 不应反向拖慢 `v0.2`～`v0.4`。

---

## 3. 后续全部优化项与版本归属

### 3.1 Catalog 与合同

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `C-01` | 把 `required_input_names` 与精确 Input Schema/Hash 绑定 | 防止模型看到的参数与执行 Schema 漂移 | `v0.2` |
| `C-02` | 分离 Catalog 闭包、执行授权闭包和 Plan 校验 | 让失败原因、责任边界和回放更清晰 | `v0.2`～`v0.3` |
| `C-03` | Catalog Release 与 Activation Record 分离 | 内容不可变，启停和灰度可独立审计 | `v0.2` |
| `C-04` | 增加 Application/Schema/Tool/Policy 兼容矩阵 | 禁止运行中解析 `latest` 或静默升级 | `v0.2` |
| `C-05` | 定义 Catalog Provider 与 Manifest Resolver Protocol | 未来替换存储不影响 Resolver | `v0.2` |
| `C-06` | 定义声明式 Plan Template V1 | Skill 组合可审核，禁止脚本、循环和任意 ToolName | `v0.2` |

### 3.2 授权与模型选择

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `A-01` | 实现权威 Authorized Skill Snapshot Builder | Skill 可见集合必须是权限与资源范围的交集 | `v0.2` |
| `A-02` | 明确功能权限、Execution Capability、Source Capability、Skill ID 映射 | 防止 Catalog 成为新授权事实源 | `v0.2` |
| `A-03` | admin 与角色显式获得新增权限 | 禁止 `is_admin` 特判和隐式提权 | `v0.2` |
| `A-04` | 编译前、节点执行前重验 ScopeGrant | 防止使用过期 Snapshot 或恢复旧权限 | `v0.3` |
| `R-01` | Skill 摘要与完整定义渐进披露 | 降低 Token、注入面和目录泄漏 | `v0.3` |
| `R-02` | 离线评测、测试环境与管理员 Canary | 首次建立选择基线时先验证再小流量上线；允许独立被动 Resolver Shadow，但不建设替代 Primary 的执行 Shadow | `v0.3` |
| `R-03` | 冻结选择、澄清、拒绝、越权和注入评测集 | 切主前必须有可重复证据 | `v0.3` |

### 3.3 编译、执行与证据

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `E-01` | 确定性 SkillPlanCompiler | 模型候选只能被编译为现有 ExecutionPlan | `v0.3` |
| `E-02` | Skill Provider 适配 AgentToolV2 | 不引入第二套 Tool/Result 协议 | `v0.3` |
| `E-03` | 固定 Skill、Catalog、Template、Tool、Policy、模型与数据 Release | 保证审计和回放可复现 | `v0.3` |
| `E-04` | 增加节点、深度、并发、Token、Rows、Bytes、Provider Calls 和 Cost 预算 | 防止复合任务无限扇出 | `v0.3`～`v0.4` |
| `E-05` | Skill/Catalog Provenance 贯通 ToolResult 与 Evidence | 每个结论都能追溯到精确版本 | `v0.3` |
| `E-06` | 多 Skill 组合编译为同一 DAG | 支持复杂任务但不创建第二 Scheduler | `v0.4` |
| `E-07` | 依赖失败、取消、超时、部分成功和 bounded delta | 让复合任务具备可预测失败语义 | `v0.4` |

### 3.4 Task Progress 与前端

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `P-01` | TaskProgressView 从 ExecutionPlan、ResultBatch、AgentRunState 投影 | Todo 必须反映真实执行，不由模型编写 | `v0.4` |
| `P-02` | Progress Hydration API | 页面刷新和断线后能恢复权威状态 | `v0.4` |
| `P-03` | 版本化 SSE 完整事件或 Patch | 前端不能根据文本猜状态 | `v0.4` |
| `P-04` | 对话内任务进度卡片 | 用户能理解当前步骤、等待、失败和取消 | `v0.4` |
| `P-05` | 管理端 Skill Catalog 页面 | 管理员能查看发布、激活、健康和权限依赖 | `v0.2` |
| `P-06` | 分开 Release、Activation、Provider Health、Actor Availability | 避免一个“状态”字段混淆发布、授权和故障 | `v0.2`～`v0.4` |

### 3.5 发布、运维和安全

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `O-01` | 组件级 Feature Flag | Catalog、Resolver、Execution、Progress 可独立回滚 | `v0.2`～`v0.4` |
| `O-02` | Skill 级 Canary、Activation、Revoke、Kill Switch | 单 Skill 问题不影响全部能力 | `v0.2`～`v0.4` |
| `O-03` | 审计、指标、Trace、告警与 Runbook | 上线后能够定位、处置和复盘 | `v0.3`～`v0.4` |
| `O-04` | p50/p95/p99、容量、Token 和成本基线 | 以数据决定是否扩大流量 | `v0.3`～`v0.4` |
| `O-05` | 日志、错误与 Trace 脱敏 | 禁止 SQL、凭据、原始行和内部 Policy 泄漏 | `v0.3`～`v0.4` |
| `O-06` | Prompt/附件/知识/Tool Output 注入测试 | 外部内容永远只能是数据，不能获得新权限 | `v0.3`～`v0.4` |
| `O-07` | Disabled、Provider 故障、Catalog 回滚和安全 Revoke 演练 | 回滚能力必须被真实验证 | `v0.4` |
| `O-08` | Skill 开发模板、Contract Test Kit、离线模拟器和发布清单 | 新增 Skill 不修改核心编排代码 | `v0.2`～`v1.0` |
| `O-09` | 可选升级对比模式（Shadow） | 已有稳定基线后，比较新模型、Resolver、Prompt、Provider 或 Skill 版本且不影响用户；区别于 v0.3 的被动 Resolver 校验记录 | `v0.4` 以后按需启用 |

### 3.6 写操作、长期任务和生态

| ID | 后续优化 | 为什么需要 | 计划版本 |
|---|---|---|---|
| `W-01` | E1/E2 Effect Class | 区分用户自有可逆写入与共享/外部写入 | `v0.5` |
| `W-02` | 一次性 Approval Receipt | 审批绑定精确 Plan、参数、目标、Scope、版本和有效期 | `v0.5` |
| `W-03` | Durable Command、幂等、Outbox/Inbox | 防止超时、重试和崩溃造成重复写入 | `v0.5` |
| `W-04` | 补偿与 Reconciler | 不确定结果进入对账，不允许盲重试 | `v0.5` |
| `W-05` | Business Todo 独立于 Agent Progress | 业务待办是 E1 数据，不是执行状态 | `v0.5` |
| `D-01` | Job Store、Worker、Lease、Heartbeat、Scheduler | 支持跨进程长期任务 | `v0.6` |
| `D-02` | Checkpoint、重新授权、恢复和通知 | 长任务恢复不能沿用过期权限 | `v0.6` |
| `G-01` | 单企业组织与资源治理视图 | 统一部门、角色、用户、KB、Source、Entity 和行列权限的可观测关系 | `v1.0` |
| `G-02` | 企业级 Catalog、Secret、Policy、Quota、Audit 管理 | 在一个企业边界内集中治理能力、成本和审计 | `v1.0` |
| `G-03` | Publisher、签名、SBOM、SAST/SCA、依赖锁和许可证检查 | 防止内部或外部 Provider 供应链攻击 | `v1.0` |
| `G-04` | Egress Allowlist、Credential Broker、Quarantine/Revoke | 企业批准 Provider 的网络与凭据可控 | `v1.0` |

---

## 4. 第一次升级：v0.2 受治理 Catalog

### 4.1 目标

把 v0.1 的领域合同升级成真正可发布、可查看、可授权过滤、可撤销，但仍不能被模型执行的 Catalog 基础。

### 4.2 主要交付

- 完成 Input Schema 与安全参数名称绑定；
- 冻结三段式 Validator 接口；
- Catalog Release、Activation、Compatibility 合同；
- Built-in Catalog Provider 与 Manifest Resolver；
- Authorized Skill Snapshot Builder；
- Plan Template V1；
- 管理端只读 Catalog API/页面；
- 四维状态：Release、Activation、Provider Health、Actor Availability；
- `FF_V2_SKILL_CATALOG_V1`；
- 组件配置、审计、合同测试和回滚测试。

### 4.3 暂时不做

- 不调用模型选择 Skill；
- 不编译 ExecutionPlan；
- 不调用 Tool；
- 不显示用户任务进度；
- 不开放第三方安装。

### 4.4 验收结果

管理员能够准确回答：

- 系统有哪些内置 Skill；
- 当前发布的是哪个不可变版本；
- 哪些 Skill 处于 disabled/canary/active/deprecated/revoked；
- Provider 是否健康；
- 当前角色是否有资格使用；
- 某个版本如何被撤销和回滚。

未授权用户不能枚举隐藏 Skill，admin 未显式获得权限时也不能自动使用。

---

## 5. 第二次升级：v0.3 单 Skill E0 自主执行

### 5.1 目标

证明模型可以在授权目录中自主选择一个内置只读 Skill，并安全走通当前五层主链。

### 5.2 推进顺序

```text
冻结离线评测
  -> 测试环境验证
  -> SkillPlanCompiler
  -> 管理员小流量 Canary
  -> Owner Gate
```

### 5.3 主要交付

- Model-safe Skill 摘要与渐进披露；
- Resolver Provider、离线评测与测试环境验证；
- 冻结选择/澄清/拒绝/注入/越权评测；
- 确定性 SkillPlanCompiler；
- 一个已有 Capability/ToolName 的 E0 Skill；
- 每次执行的版本与 Scope 闭包；
- AgentToolV2 / ToolResultEnvelopeV2 接线；
- Skill Provenance 进入 Evidence；
- `FF_V2_SKILL_RESOLVER_V1`；
- `FF_V2_SKILL_EXECUTION_V1`；
- 单 Skill Canary 与旧路径回滚。

### 5.4 验收结果

- 模型选择失败或越权时零 Tool 调用；
- E0 成功路径只产生现有 ExecutionPlan；
- Scope、预算和版本只能缩窄，不能扩大；
- 结果继续经过 Evidence、Analysis 和 Delivery；
- 引用仍然只有一个端到端事实源；
- Flag 关闭后旧行为完全保留。

---

## 6. 第三次升级：v0.4 复合 E0 与企业只读 GA

### 6.1 目标

让系统完成多步骤只读企业任务，用户能看到真实进度，并达到可运营、可审计、可回滚的生产质量。

这是后续路线的第一个正式产品终点。

### 6.2 主要交付

- 多 Skill 组合编译到同一 ExecutionPlan；
- 依赖、并发、预算、取消、超时、部分失败和 bounded delta；
- TaskProgressView 与安全 Projector；
- Hydration API、版本化 SSE 和进度卡片；
- 授权 Enforce Gate；
- 指标、Trace、告警、Runbook、容量和成本看板；
- 性能、负载、故障注入、回放和安全测试；
- Skill 级 Canary、Revoke、Kill Switch 和回滚演练；
- 面向后续模型、Resolver、Prompt、Provider 或 Skill 版本升级的可选 Shadow 对比模式，默认关闭；v0.3 的被动 Resolver Shadow 只记录既有候选与服务端校验，不属于该升级对比模式；
- `FF_V2_TASK_PROGRESS_VIEW_V1`；
- Owner 冻结生产阈值。

### 6.3 暂时不做

- 不写业务系统；
- 不创建长期任务；
- 不开放第三方 Skill；
- 产品始终按单企业部署，不引入多租户语义；
- 不允许 E3 高危自治。

### 6.4 验收结果

用户可以提出复合只读任务，例如“检索制度、查询业务数据、做描述分析并生成报告”，系统能够：

1. 自动选择已授权 Skill；
2. 生成一个受控 DAG；
3. 展示真实任务进度；
4. 输出有证据、有引用、有局限说明的结果；
5. 在任何异常下明确失败或降级；
6. 被管理员按 Skill 或组件独立关闭。

达到该版本后，项目已经适合多数企业内部知识、查询、分析和报告场景。

---

## 7. 第四次升级：v0.5 受治理写操作

### 7.1 目标

在只读 Agent 稳定后，逐步开放有限的业务写操作。

### 7.2 风险顺序

| 等级 | 行为 | v0.5 策略 |
|---|---|---|
| `E0` | 只读 | 保持自动执行 |
| `E1` | 用户自有、可逆写入 | 先开放，要求明确请求、策略允许、完整幂等 |
| `E2` | 共享或外部写入 | E1 稳定后开放；精确预览 + 一次性审批 |
| `E3` | 权限、Grant、Release、删除、财务等 | 继续禁止模型完全自治 |

### 7.3 主要交付

- Effect Manifest 与风险策略；
- Approval Receipt 与审批 UI；
- Durable Command/Effect Store；
- 唯一幂等键和数据库约束；
- Transactional Outbox/Inbox；
- Provider 状态查询；
- 补偿、Reconciler 和人工对账；
- Business Todo 作为独立 E1 Capability；
- E1/E2 分开 Flag、Canary 和回滚。

### 7.4 验收结果

- 审批只允许已经授权的精确动作；
- Plan、参数、目标、Scope、版本或成本变化后审批失效；
- 超时和重试不会重复写入；
- 不确定结果进入对账，不能假装成功或失败；
- 已提交副作用不能被伪装成“回滚完成”；
- E3 继续由人工或双人复核控制。

### 7.5 当前实施状态（2026-09-03）

`P4-A1 = IMPLEMENTED / FOCUSED_GATE_GREEN / REPOSITORY_GATE_GREEN / NO EFFECT TRAFFIC`。

P4-A1 已增加不可变、Hash 封闭的 Effect Intent、Target Binding、Approval
Request/Receipt、Durable Effect Record DTO，以及纯准入校验器。它复用精确
RequestRef、PlanRef、ScopeGrantRef 和 RuntimeLineageRef，覆盖 E1 所有权、E2
一次性审批、过期、重放、版本、预算和幂等冲突的稳定拒绝原因码。

当前仍未实现：

- `P4-A2`：数据库唯一约束、Durable Store、原子 Receipt 消费、Transactional
  Outbox/Inbox；已有待 Owner 审查的合同与 ADR 提案，尚未实现 DTO、迁移或 Store；
- `P4-A3`：Provider 状态查询、补偿、Reconciler、人工对账和持久审计；
- `P4-B`：任何具体 E1/E2 Capability、Skill Manifest 扩展、PlanExecutor 写节点、
  API/SSE/审批 UI、Feature Flag 或真实写流量。

因此本节 7.4 的 v0.5 验收门禁仍为红色，现有 Skill Catalog 继续只接受
`E0_READ_ONLY`，Todo 业务语义仍待 Owner 单独批准。Analysis handoff 的确定性
ID 已在对照 clean HEAD 的组件哈希后完成治理 lineage 基线同步；稳定工作树的后端
全量测试已 100% 通过。该结果只使 P4-A1 仓库门禁转绿，不代表 P4-A2 或写流量可用。

---

## 8. 第五次升级：v0.6 跨会话长期任务

### 8.1 目标

把一次请求内的 AgentRun 升级为可暂停、可恢复、可通知的长期企业任务，但不把聊天 Session 冒充 Job 系统。

### 8.2 主要交付

- Durable Job/Objective 合同；
- Job Store；
- Worker、Lease、Heartbeat；
- Scheduler；
- Checkpoint 与 Artifact 持久化；
- Crash Recovery 和 Reconciler；
- 用户重新授权与 Scope 重验证；
- 跨版本恢复策略；
- 通知和人工恢复入口；
- Durable Objective Flag 与运行手册。

### 8.3 验收结果

- 服务重启或 Worker 丢失后任务不会丢失；
- 同一任务不会被多个 Worker 重复执行；
- 权限、Policy、Skill 或数据 Release 变化时安全停止；
- 恢复后默认不自动激活，需要策略或人工重新授权；
- 已产生的 Effect 进入对账，不因恢复而盲目重放。

---

## 9. 第六次升级：v1.0 单企业 Agent 能力平台

### 9.1 目标

在单一企业边界内，把内置 Skill、业务写操作、长期任务和企业批准的 Provider 统一治理，形成完整的单企业 Agent 能力平台。

该版本不建设多租户 SaaS，不新增 `tenant_id`，也不为假设中的跨租户场景预埋运行时分支。

### 9.2 主要交付

- 单企业组织与资源治理视图；
- 部门、角色、用户、KB、Source、Entity、Document、Row/Field Policy 的统一授权关系；
- 企业级 Catalog、Activation、Quota、Policy 和 Feature Flag；
- Publisher Identity 和签名发布包；
- SBOM、SAST/SCA、许可证、Secret Scan 和依赖锁；
- Egress Allowlist；
- Credential Broker；
- Provider Certification；
- Quarantine、Revoke 和企业级 Kill Switch；
- 第三方 Provider/Skill 管理台。

### 9.3 验收结果

- 企业内部用户、部门、角色与数据资源范围严格按现有控制面隔离；
- 未签名或被撤销的 Provider 无法运行；
- 单个 Skill/Provider 的故障、Canary 或 Revoke 不影响其他能力；
- 第三方 Provider 仍只能通过 AgentToolV2 返回标准 ToolResult；
- 外部扩展仍然必须经过 Execution、Evidence、Analysis 和 Delivery；
- 平台可以扩展，但不存在任意代码、任意 Shell 或任意网络权限。

---

## 10. 最终效果

完成 v1.0 后，系统达到以下最终形态：

### 10.1 对普通用户

- 只需描述业务目标，不需要选择模型、表、工具或 Skill；
- Agent 自动选择当前授权范围内最合适的能力；
- 复杂任务被拆成清晰步骤并展示真实进度；
- 结果包含证据、引用、计算依据和限制；
- 写操作先展示准确预览，再按风险审批；
- 长期任务可以暂停、恢复和通知。

### 10.2 对管理员

- 能看到 Skill 的版本、发布、激活、健康、权限依赖和使用情况；
- 能独立 Canary、暂停、撤销和回滚某个 Skill；稳定能力升级时可按需启用 Shadow 对比；
- 能审计一次任务使用了哪些 Skill、Tool、Policy、数据 Release 和证据；
- 能控制部门、角色、数据源、知识库、行列和外部连接；
- 能在安全事件发生时快速 Revoke，而不需要关闭整个系统。

### 10.3 对开发团队

- 新增 Skill 主要增加 Manifest、Schema、Plan Template、AgentTool Adapter 和测试；
- 不修改核心 Agent Loop，不创建新 Scheduler，不复制授权和引用逻辑；
- Provider 可以替换，模型可以评测，策略可以灰度；
- 每个版本都有明确合同、测试、Flag、回滚和运行手册。

### 10.4 对企业

- Agent 的自主性被限制在明确授权、预算和风险边界内；
- 所有执行可追溯、可复现、可审计、可停止；
- 敏感数据、权限和企业内部资源隔离不依赖模型自觉；
- 系统既能扩展，又不会演变成不可控的插件和脚本平台。

---

## 11. 每次升级都必须遵守的统一门禁

1. Owner 已接受本版本涉及的业务边界；
2. 合同、ADR、Feature Flag、`.env`/example/YAML 镜像同批完成；
3. Enabled、disabled、失败、超时、取消和回滚路径都有测试；
4. 受影响的 `pytest`、`vitest` 和冻结评测全部通过；
5. SSE/DTO 变更同时更新服务端、共享类型、Web 类型、解析器和回归；
6. 权限、Scope、Evidence、Citation 和只读控制不可被 Flag 绕过；
7. 不记录思维链、凭据、SQL、内部 Policy 或客户原始行；
8. 首次上线先通过离线评测和测试环境，再做管理员 Canary；被动 Resolver Shadow 不影响 Primary，已有稳定能力升级时才可选完整 Shadow 对比；
9. 任一 Gate 未绿，不进入下一版本；
10. 发现授权旁路、Scope 扩大、敏感泄漏、引用错配、重复副作用或无法安全 Revoke 时立即回滚。

---

## 12. 建议的投入优先级

```text
最高优先：v0.2 -> v0.3 -> v0.4
条件优先：v0.5（有明确写操作业务价值时）
后续优先：v0.6（出现跨天任务需求时）
平台优先：v1.0（需要统一治理内部/外部 Provider 生态时）
```

最合理的当前路线是先把 `v0.4 企业只读 Agent GA` 做扎实，再根据真实业务需求决定是否进入写操作、长期任务和开放生态。
