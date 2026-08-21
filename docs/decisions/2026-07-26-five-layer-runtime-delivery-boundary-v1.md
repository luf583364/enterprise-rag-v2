# ADR：五层运行时与独立 Delivery 边界 v1

## 状态

`CURRENT_PRIMARY` 架构权威。2026-07-26 Accepted for contract design，经 owner
明确批准；2026-08-15 Owner 再次确认五层 ADR 为正式主链。

本 ADR 是当前“运行时层数、Analysis/Delivery 归属、相邻层方向”的单一权威来源。
各能力是否已经完成 Primary 切流，应以
[`system_operating_guide.md`](../architecture/system_operating_guide.md) 的真实接线与状态标签
为准，不能把能力尚处于兼容/关闭状态误读为架构仍是四层。

本决策冻结目标运行时层级、相邻层接口方向和 LangGraph-ready 约束。它不在本批次
接入真实聊天主链、不引入 LangGraph、不修改 SSE/Frontend，也不授予任何新增数据访问
能力。后续每一条接口和运行时接线仍需按独立批次审批。

## 背景

2026-07-20 的四层决策把 Analysis 与 Delivery 合并为一个层：

```text
Query Routing -> Execution -> Evidence -> Analysis/Delivery
```

随后 Evidence → Analysis 合同已经能够表达受治理证据、充分性、候选 Claim、计算、
比较矩阵和限制；2026-07-25 的 Delivery 设计也已经识别出结构化阅读顺序、表格、图表、
报告、引用展示和 Frontend View Model 需要独立合同。

如果仍把 Delivery 视为 Analysis 内部实现，会留下四个长期问题：

1. Analysis 同时拥有“事实是否成立”和“用户如何阅读”两类变化频率不同的职责；
2. Chat、Artifact、Report 和 Export 容易各自复制排序、格式化、引用和降级规则；
3. Frontend 容易继续从 Markdown 或旧 DTO 推断结构；
4. 迁移 LangGraph 时，分析节点、交付节点和持久化/发送副作用无法形成清晰的状态边界。

因此，Delivery 升级为主链的正式第五层。Frontend 仍是系统消费端，不是第六个业务层。

## 决策

采用唯一五层运行时主链：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

五层共享同一个不可绕过的数据控制面：

```text
Authentication / RBAC / Capability Allowlist / ScopeGrant
Source-Entity Binding / Row Policy / Field Policy / Read-only Enforcement
Budget / Audit / Trace / Runtime Data Profile / Release & Artifact Provenance
```

RAG、业务查询、描述性分析、复合分析和报告生成继续通过这一条主链加入，不得新增第二条
顶层编排链。

## 层级职责

### 1. Query Routing

负责请求规范化、单次短期记忆读取、语义理解、确定性槽位解析、澄清、Goal 和授权请求范围。
输出版本化 Route Plan，不检索、不执行工具、不组装证据、不生成最终答案。

### 2. Execution

负责单步/复合计划、DAG 依赖、能力注册表、预算、调度、超时、重试、取消和已授权工具调用。
输出类型化 Tool Result，不组装最终叙述，不生成 Citation。

### 3. Evidence

负责准入、规范化、来源和版本绑定、去重、冲突、覆盖率、充分性、限制及唯一 Citation
Locator。输出不可变 Evidence Bundle 和 Sufficiency Decision，不做管理解读，不直接调用工具。

### 4. Analysis

负责在已批准 Evidence 上执行：

- 分析策略选择；
- Candidate Claim 与 Verified Claim；
- 计算及 calculation lineage；
- 比较矩阵和缺失单元格；
- fact/calculation/comparison/inference/recommendation 分类；
- claim-to-evidence verification；
- 分析限制和可交付性判断。

Analysis 的正式输出是版本化 `AnalysisOutputEnvelope`。它不包含 Vue 组件名、CSS、HTML、
Markdown 表格或导出实现，也不能访问数据库、向量库、工具、会话记忆或 Frontend 状态。

### 5. Delivery

负责把已验证 Analysis 输出转为确定的交付结构：

- 阅读顺序和 section 规划；
- Chat、Artifact、Report Preview、Export 等 surface；
- 表格、图表、指标卡、限制、引用和操作入口；
- locale/timezone 下的确定性格式化；
- 大载荷 Artifact 引用和 preview；
- 可选内容不可表达时的显式降级；
- Delivery View Model、Report Snapshot 和受控传输形状。

Delivery 只能引用 Analysis/Evidence 已存在的 Claim、Data View、Calculation、Limitation、
Evidence 和 Citation ID。它不得新增事实、数字、实体、时间范围、权限或 Citation，也不得
触发隐藏检索、SQL、分析计算或补证。

### Frontend（系统边界外消费端）

Frontend 按可判别 block registry 渲染 Delivery View Model。它不得：

- 从 Markdown 猜测表格、图表或引用；
- 重算 KPI 或改变事实值；
- 解释物理数据库字段；
- 重新映射 Evidence/Citation；
- 因刷新而重新执行 Analysis 或 Delivery；
- 执行任意 HTML/JavaScript。

Frontend 是第五层输出的消费端，不拥有主链业务决策。

## 相邻层合同

目标相邻层只通过版本化 DTO/Port 通信：

```text
QueryEnvelope
  -> RoutePlan
  -> ExecutionPlan / ToolResultEnvelope
  -> GovernedEvidenceBundle + EvidenceSufficiencyDecision
  -> AnalysisHandoffResult / AnalysisInput
  -> VerifiedAnalysisSnapshot + AnalysisOutputEnvelope
  -> DeliveryPlanResult / Delivery View Model
```

本决策只冻结方向和职责。具体字段、版本和兼容规则继续由 `docs/api/`、
`packages/shared-types/` 和后续相邻层 ADR 管理。

任何层不得导入相邻层的具体基础设施实现、数据库 Session、容器或全局状态。跨两层修改合同
必须另写 ADR 并由 owner 审批。

## 反馈与终止边

允许的正常控制边：

```text
Evidence.sufficient
    -> Analysis

Evidence.stop_with_limitations
    -> Analysis(limited)

Evidence.delta_required
    -> Execution(bounded delta, scope 不变)

Evidence.refused
    -> terminal refusal

Analysis.deliverable
    -> Delivery

Analysis.deliverable_with_limitations
    -> Delivery(limited)

Analysis.not_ready
    -> orchestrator 的 bounded replan

Analysis.refused
    -> terminal refusal

Delivery.planned
    -> persist / emit

Delivery.planned_degraded
    -> persist / emit with explicit limitation

Delivery.not_deliverable | Delivery.refused
    -> terminal refusal
```

Evidence 的 Delta 仍受既有最大轮次、预算和 ScopeGrant 限制。Analysis 只能返回类型化
`not_ready`，不能直接调用 Execution。Delivery 没有任何返回数据层的边。

## LangGraph-ready 设计

### 稳定领域合同，框架只做适配

长期稳定对象是 DTO、Port、Artifact Ref、hash、outcome、`next_action` 和失败语义，
不是 LangGraph 的 `StateGraph`、`Command` 或 Checkpointer 类型。

领域层禁止导入：

- `langgraph` / `langchain`；
- FastAPI；
- SQLAlchemy；
- Vue/Pinia；
- provider SDK；
- Application/Infrastructure 具体实现。

未来 LangGraph Adapter 只把领域结果映射成局部 state update 和 conditional edge。

### 目标节点

```text
query_routing_node
  -> execution_node
  -> evidence_node
  -> analysis_node
  -> delivery_node
  -> persist_delivery_node
  -> emit_delivery_node
```

`persist_delivery_node` 和 `emit_delivery_node` 是受控副作用节点，不改变 Analysis 或
Delivery 的事实合同。

### Checkpoint-safe State

普通 Graph State 只保存安全投影：

```text
AgentRunStateV2
  request_ref
  route_plan_ref
  execution_result_ref
  evidence_bundle_ref
  analysis_output_ref
  delivery_result_ref
  lifecycle
  next_action
  reason_codes
  safe_errors
```

完整 Query、客户数据行、Evidence 正文、Claim/Data View/表格载荷、Prompt、SQL、凭据和
内部策略细节不得进入普通 checkpoint。节点通过受治理 Artifact Resolver 按 ref/hash 解析
请求级完整对象；Restricted Replay 是否保存完整载荷继续受独立授权、加密、审计和 TTL 控制。

### Reducer 不变量

- Artifact Ref：空值可首次写入；相同 ID+hash 幂等；相同 ID 不同 hash 冲突；
- lifecycle：单调推进，terminal 状态不可回退；
- reason code：稳定去重合并；
- safe error：按 error ID 合并，不保存堆栈、SQL、Prompt 或客户载荷；
- 业务数组不在 reducer 中拼接；
- section/block 顺序只由完整 Delivery Plan 决定。

这些规则保证当前 Service Orchestrator 与未来 LangGraph 共享同一领域语义。

## Citation 与事实单一来源

Citation 仍由 Evidence 建立唯一映射：

```text
Delivery Block
  -> Claim / Data View / Calculation
  -> Evidence ID
  -> Citation ID
  -> Safe Source Locator
```

Analysis 只能引用 Evidence ID；Delivery 只能选择已存在的 Citation ID；Frontend 只展示。
任何一层都不得从回答文本重新解析 `[1]` 或建立第二套 Citation 对应关系。

## 失败语义

| 条件 | 结果 |
|---|---|
| 授权、ScopeGrant 或数据控制失败 | fail closed |
| Artifact ref/hash/version 不一致 | 边界拒绝 |
| Evidence 不充分且仍有预算 | 有界 Delta |
| Evidence 冲突 | 保留冲突并阻止确定 Claim |
| Claim 无 Evidence | Analysis 移除、降级或拒绝 |
| Analysis outcome 不可交付 | Delivery 不运行 |
| Delivery binding 不闭包 | Delivery 拒绝 |
| 可选图表不可表达 | 显式降级到表格 |
| 持久化/发送失败 | 保留已验证 Artifact，输出安全失败状态 |
| 可选模块关闭 | 回到文档化旧路径，不改变数据控制 |

静默 fallback 被禁止。

## 兼容与迁移

迁移保持增量和可回滚：

1. 本批只修订 ADR 和架构文档；
2. 复核并补强 Evidence → Analysis 合同，不接权威答案；
3. 实现 Analysis → Delivery 合同，不接 Frontend/SSE；
4. 增加纯领域兼容性和 checkpoint-safe projection 测试；
5. 未来另行批准 Shadow Runtime Adapter；
6. Owner Gate 通过后再按能力逐步 Primary；
7. 最后单独批准 Legacy 移除。

合同批次不是新运行时能力，因此不新增 Feature Flag。首次接入真实主链的批次必须引入
默认关闭的真实 `FF_V2_*` 边界、完整配置镜像、Shadow、enabled/disabled/rollback 测试和
Owner Gate。Feature Flag 不得绕过控制面。

## 对既有决策的影响

- 本 ADR 在“运行时层级与 Delivery 归属”上取代
  `2026-07-20-four-layer-ragflow-capability-alignment.md`；
- 2026-07-20 ADR 的 Query/Execution/Evidence 决策、RAGFlow 能力取舍、控制面、客户
  Adapter 和失败原则继续有效；
- 本 ADR 将 `2026-07-25-analysis-delivery-frontend-langgraph-ready-v1.md` 中的
  Delivery 从 Analysis 子边界提升为正式第五层；
- 2026-07-25 ADR 的 Analysis Output、Delivery Plan、View Model、Artifact、Citation、
  Frontend 和 LangGraph-safe projection 原则继续有效。

历史日报、学习记录和已完成批次计划保留当时事实，不回写成新决策。

## 备选方案

### 保持四层，把 Delivery 继续放在 Analysis

拒绝。它会把事实判断、叙述组织、媒介适配和传输副作用继续耦合在同一个变化边界中。

### 把 Frontend 设为第六层

拒绝。Frontend 是 Delivery 合同的消费端，不应拥有业务事实、授权或分析决策。

### 让 Delivery 直接读取 Evidence

拒绝。Delivery 可以消费由 Evidence 生成的 Citation Catalog，但事实选择必须通过
Analysis Output 的显式绑定，不能绕过 Claim verification。

### 现在直接迁移 LangGraph

暂缓。先冻结框架中立的相邻层合同和状态投影，再替换编排器，才能隔离合同问题和框架问题。

## 后续审批 Gate

1. Evidence → Analysis 合同批次；
2. Analysis → Delivery 合同批次；
3. 跨边界兼容性与 LangGraph-ready 验收；
4. Shadow Runtime 接线；
5. Primary/Legacy 切换。

每个 Gate 独立审批，前一 Gate 未通过不得进入后一 Gate。

## 参考

- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- `docs/decisions/2026-07-24-evidence-analysis-boundary-v1.md`
- `docs/decisions/2026-07-24-analysis-handoff-runtime-neutral-v1.md`
- `docs/decisions/2026-07-25-analysis-delivery-frontend-langgraph-ready-v1.md`
- `docs/api/analysis_input_v1.md`
- `docs/api/analysis_handoff_v1.md`
- `docs/api/analysis_output_envelope_v1.md`
- `docs/api/delivery_plan_v1.md`
- `docs/api/answer_view_model_v1.md`
