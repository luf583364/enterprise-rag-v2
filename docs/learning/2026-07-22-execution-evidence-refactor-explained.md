# Execution → Evidence 接口重构：通俗解释与实施说明

日期：2026-07-22

适用对象：产品负责人、架构评审人员、后续开发者、客户试点实施人员
对应正式计划：`docs/plans/2026-07-22-execution-evidence-interface-remediation.md`

## 1. 一句话说明今天确定了什么

可以把今天确定的重构理解成：

> **现在是 Evidence 直接“看懂”每一种执行器内部说的话；整改后，是所有执行器先把结果翻译成一套统一、版本化的标准格式，再交给 Evidence。**

最终希望形成：

```text
经常变化的部分
调度器、数据库、客户 Adapter、MCP 工具、RAG 实现
        ↓ 各自翻译
稳定的层间合同
ExecutionResultBatch + ToolResultEnvelope
        ↓ 唯一入口
EvidenceIngressPort
        ↓
相对稳定的证据底座
Evidence Bundle、Sufficiency Judge、Claim Verifier
```

这次不是简单“统一几个字段名”，而是在 Execution 和 Evidence 之间建立一条正式边界：

- 上游可以替换；
-下游不需要跟着理解每个工具的内部格式；
-不同客户只替换数据 Adapter 和注册表；
-数据权限、来源版本、Trace 和回滚规则仍然强制生效。

## 2. 这次完成的是计划，不是运行时代码

2026-07-22 完成的是第二层和第三层之间的正式整改设计，并拆分为 EE-01～EE-14。

今天没有：

-开始 EE-01；
-修改运行时代码；
-安装 LangGraph；
-连接客户生产数据库；
-让新 Evidence 接管用户答案。

正式实施前，还要先处理或隔离当前工作区已有的 7 月 20～21 日改动，避免两批代码混进同一个提交。

## 3. 当前问题到底是什么

假设执行层现在有三类结果：

```python
# 描述性分析结果
{
    "metrics": [...],
    "charts": [...],
    "data_as_of": "...",
}

# 数据库查询结果
{
    "columns": [...],
    "rows": [...],
}

# RAG 检索结果
{
    "chunks": [...],
    "citations": [...],
}
```

如果 Evidence 直接写成：

```python
analytics = result["metrics"]
records = result["rows"]
documents = result["chunks"]
```

Evidence 就不仅知道“收到了一条证据”，还知道了很多上游内部细节：

- Analytics 用什么字段；
-数据库结果叫 `rows` 还是 `records`；
-RAG 返回 `chunks`、`documents` 还是 `passages`；
-调度器怎样包装 node result；
-客户 Oracle、MySQL 或 API Adapter 的内部结构；
-某个框架怎样表达节点结果。

以后只要上游发生以下变化：

```text
rows → records
chunks → passages
SQLite → Oracle
本地 Service → MCP
当前调度器 → LangGraph
```

Evidence 都可能被迫修改。

这就是：

> **Evidence 依赖具体执行实现。**

问题不在于字段名本身，而在于变化会从上游一直传到 Evidence、Judge、Claim，甚至最终回答和报表。

## 4. 整改后的结构

整改后，各种执行结果先在执行层边缘完成翻译：

```text
Analytics Service Result
→ AnalyticsResultAdapter
→ aggregate_metrics.v1

Database Result
→ DatabaseResultAdapter
→ business_records.v1

RAG EvidencePack
→ KnowledgeResultAdapter
→ document_excerpts.v1

MCP Tool Result
→ McpToolResultAdapter
→ 已注册的标准 payload
```

然后统一进入：

```text
ToolResultEnvelope v1
→ ExecutionResultBatch v1
→ EvidenceIngressPort
→ Evidence 系统
```

Evidence 不再关心结果原来来自：

- SQLite；
-MySQL；
-Oracle；
-客户 ERP/API；
-当前 RetrievalService；
-MCP；
-当前 PlanExecutor；
-未来 LangGraph。

Evidence 只关心：

-合同是否合法；
-结果属于哪个请求和计划；
-是否在 ScopeGrant 授权范围内；
-来源和版本是否可信；
-数据实体、时间和粒度是什么；
-结果能证明哪个 EvidenceRequirement；
-是否新鲜、重复、冲突或不足。

## 5. 用快递仓库理解

### 改造前

不同供应商直接把货送进仓库：

-有人用木箱；
-有人用塑料袋；
-有人散装；
-有人把编号写在包装底部。

仓库员工必须了解每个供应商：

```text
A 的箱子从左侧打开
B 要拆两层包装
C 的编号藏在袋子底部
```

只要供应商换包装，仓库流程就要改。

### 改造后

```text
不同供应商的货
→ 统一收货台
→ 标准托盘、标准标签、标准条码
→ 仓库
```

仓库只认标准托盘，不关心供应商原来怎么包装。

| 类比 | 系统中的含义 |
|---|---|
| 供应商 | Executor、Service、MCP、客户 Adapter、调度器 |
| 供应商包装 | 各工具自己的内部返回结构 |
| 翻译/收货人员 | Tool Result Adapter |
| 标准托盘和条码 | ToolResultEnvelope/标准 payload |
| 收货口 | EvidenceIngressPort |
| 仓库 | Evidence 系统 |
| 入库后的货 | Evidence Item |

## 6. 用户概念里的 EvidenceIngressEnvelope 与正式合同是什么关系

为了通俗理解，可以把所有标准结果称为：

```text
EvidenceIngressEnvelope
```

但正式计划不能再额外建立一套重复 DTO。项目中批准的正式表达是：

```text
ExecutionResultBatch v1
  └─ ToolResultEnvelope v1[]
       └─ typed payload

EvidenceIngressPort
  └─ 接收 ExecutionResultBatch v1
```

也就是说：

```text
“EvidenceIngressEnvelope”
= 对统一入口数据的概念称呼

正式代码合同
= ExecutionResultBatch + ToolResultEnvelope
```

这样可以避免同时出现：

```text
ToolResultEnvelope
EvidenceIngressEnvelope
EvidenceCandidateEnvelope
```

多套字段相似、职责重叠的 DTO。

## 7. 为什么正式合同不使用一个全是可选字段的大对象

通俗示例可以写成：

```python
class EvidenceIngressEnvelope:
    facts: list
    records: list
    text_evidence: list
    citations: list
```

但正式实现不建议让所有字段同时可选，因为会产生新的歧义：

-一个 Envelope 同时有 facts 和 records 时如何解释；
-没有任何字段时是不是合法；
-预测值是否能塞进 facts；
-RAG 文本是否能伪装成数值事实；
-每个工具是否又开始自定义内部 dict。

正式计划采用有鉴别字段的 payload：

```text
payload_kind = business_records.v1
payload = BusinessRecordsPayload

payload_kind = aggregate_metrics.v1
payload = AggregateMetricsPayload

payload_kind = document_excerpts.v1
payload = DocumentExcerptsPayload
```

Evidence 根据：

```text
(payload_kind, payload_schema_version)
```

选择 Normalizer，而不是根据 tool name、客户名称或框架名称选择。

## 8. 三个核心合同分别解决什么

### AgentRunState v1

负责描述：

> 整个编排现在运行到哪里，下一步做什么。

它只保存：

-请求/计划/授权引用；
-当前状态；
-Execution batch 引用；
-Evidence bundle 引用；
-预算；
-NextAction；
-checkpoint 引用；
-安全错误引用。

它不保存完整客户 rows、文档全文或完整 Evidence。

### ExecutionResultBatch v1

负责描述：

> 一轮执行整体发生了什么。

例如：

-初始执行；
-一次受限 Delta 补查；
-从 checkpoint 恢复后的剩余执行；
-部分节点成功、部分节点失败。

### ToolResultEnvelope v1

负责描述：

> 单次能力调用返回了什么，以及它为什么可以被信任。

它必须携带：

-tool call/node/attempt；
-请求和计划引用；
-ScopeGrant 引用；
-capability/adapter 版本；
-状态；
-EvidenceRequirement 候选绑定；
-PolicyProof；
-SourceProvenance；
-时间与 Freshness；
-typed payload；
-安全 warning/error；
-hash 和真实耗时。

## 9. EvidenceIngressPort 是什么

它是 Evidence 的唯一入口：

```python
class EvidenceIngressPort(Protocol):
    def ingest(
        self,
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> EvidenceProcessingResult:
        ...
```

上游不能直接操作 Evidence 内部对象：

```python
# 禁止
evidence_bundle.items.append(
    SomeExecutorSpecificEvidence(...)
)
```

必须通过入口：

```text
ExecutionResultBatch
→ EvidenceIngressPort
```

入口后面的固定流程是：

```text
合同/hash
→ 请求/计划
→ ScopeGrant
→ PolicyProof
→ Provenance
→ Normalizer
→ Requirement Binding
→ 数据分类
→ Freshness
→ 去重
→ 冲突
→ Coverage
→ Bundle 封存
→ Sufficiency
```

插件和客户 Adapter 不能绕过或重排这些控制步骤。

## 10. 版本化中立合同是什么意思

### 中立

合同中不能出现：

```text
oracle_cursor
mcp_raw_content
langgraph_node_output
sqlalchemy_row
chromadb_document
analytics_internal_state
```

应该使用稳定的业务和控制概念：

```text
tool_call_id
capability_id
records
metrics
document excerpts
source/version
entity refs
time scope
freshness
ScopeGrant
PolicyProof
```

### 版本化

每个合同和 payload 都有显式版本：

```text
tool-result.v1
execution-result-batch.v1
business_records.v1
aggregate_metrics.v1
document_excerpts.v1
evidence-bundle.v1
```

以后升级时可以：

```text
v1 旧 Adapter 继续可用
v2 新 Adapter 使用新合同
v1 → v2 Converter 负责迁移
```

不能悄悄把：

```text
rows → records
```

然后要求所有模块同一天一起修改。

## 11. MCP 工具如何接入

假设 MCP 返回：

```json
{
  "content": [
    {
      "type": "text",
      "text": "{\"sales\": 8200000, \"orders\": 84}"
    }
  ]
}
```

错误方式：

```text
Evidence 直接解析 MCP content/type/text
```

正确方式：

```text
MCP Tool Result
→ McpToolResultAdapter
→ aggregate_metrics.v1
→ ToolResultEnvelope
→ EvidenceIngressPort
```

Evidence 最终看到的是：

```text
metric_id = sales_amount_total
value = 8200000
unit = CNY
subject/time/freshness/source/policy proof
```

Evidence 不需要知道 MCP 怎样包装返回值。

如果某 MCP 工具返回的只是文本，Adapter 也不能擅自把它解释为确定性数值事实；必须按注册的 payload 和 evidence kind 转换。

## 12. 不同客户数据库如何接入

当前可能是：

```text
Smoke SQLite
```

客户现场可能是：

```text
Oracle 只读视图
MySQL
客户 ERP API
```

主链不改，变化限制在：

```text
Runtime Data Profile
+ 客户 Connector
+ 字段语义映射
+ Source/Entity Binding
+ Row/Field Policy
+ Result Adapter
```

例如：

```text
OracleSalesAdapter
→ 将客户字段映射为 semantic field IDs
→ 执行行列策略
→ business_records.v1
→ ToolResultEnvelope
```

Evidence 不需要知道物理表名、Oracle cursor 或 SQL。

这里的“客户只改接口”不是跳过业务确认。客户字段到：

-业务实体；
-指标；
-单位；
-粒度；
-聚合方式；
-时间语义；
-权限策略；

仍然必须由 owner/客户确认并进入注册表。

## 13. 未来切换 LangGraph 为什么不需要重写 Evidence

这次计划增加：

```text
OrchestrationRuntime Protocol
├── CurrentOrchestrationRuntime
└── FutureLangGraphRuntimeAdapter
```

领域合同只认识：

```text
AgentRunState
AgentRunStatePatch
NextAction
ExecutionResultBatch
ToolResultEnvelope
```

以后 LangGraph 的节点、分支和 checkpoint 由 Adapter 映射到这些中立概念。

```text
LangGraph Node Result
→ LangGraphRuntimeAdapter
→ AgentRunStatePatch/ToolResultEnvelope
→ EvidenceIngressPort
```

Evidence 不导入 LangGraph `Command`，也不读取 LangGraph 内部 node object。

### LangGraph checkpoint 不能成为第二套记忆

强制规则：

```text
LangGraph thread_id = agent_run_id
LangGraph thread_id != conversation_session_id
```

含义：

-一个请求对应一个执行线程；
-checkpoint 只用于执行暂停、恢复和容错；
-短期会话记忆仍只在最上层 Query Routing 读取一次；
-Execution、Evidence、RAG 不能借 LangGraph 再读一次历史。

Graph State 只保存 ref/hash/status/control，避免 checkpoint 自动把客户原始数据持久化。

## 14. 数据可控是怎样保证的

统一合同不是为了方便传更多数据，而是为了让每一份数据都能被验证。

### 不能再用 role 代替权限

旧样机中的：

```text
permission_scope = analyst
```

不能证明这次请求具体允许访问哪些 source、entity、KB、document、row 和 field。

正式合同使用：

```text
AuthorizedScopeGrant ID/hash
+ PolicyProof
+ SourceProvenance
```

retry、resume、Delta 只能保持或缩小权限。

### 普通存储不保存客户原始内容

```text
请求内 payload：ephemeral
普通 Trace：ref/hash/count/status/reason/duration
Comparison Store：安全摘要
Restricted Replay：加密、TTL、读取授权、每次审计
```

禁止进入普通 Trace、Graph State 和 Comparison 的内容：

-数据库密码、Token、Cookie、连接串；
-原始 SQL；
-未经授权的客户行；
-被字段策略删除的字段；
-完整会话历史；
-LLM system prompt/思维过程；
-异常堆栈；
-本地绝对路径；
-未过滤文档全文；
-完整 ScopeGrant；
-任意 ORM/SDK 对象。

## 15. 为什么需要前端能力对比

只有后台写 Shadow 日志，owner 很难判断功能究竟是否一致。

因此本计划把真实能力对比工作台纳入必交付：

```text
线上 Trace
├── 请求诊断
└── 能力对比
```

前端展示：

-当前 Shadow/权威模式；
-Release 和 Runtime Data Profile；
-DB/RAG/Analytics/Composite 通过率；
-旧链与新链逐维度差异；
-真实 Execution DAG；
-真实节点耗时；
-Evidence 接收/拒收/Freshness/Dedup/Conflict/Coverage；
-Sufficiency 和 Delta；
-性能增量；
-数据控制拦截；
-受限详情审计入口。

重要原则：

-前端只显示真实后端数据；
-接口失败不回退 Mock；
-Span 使用后端真实时间，不按总耗时估算；
-普通页面不展示客户原始 rows 和文档全文；
-受限详情需要权限并记录 Audit。

## 16. Shadow 为什么不能重复查询

错误的 Shadow：

```text
旧执行器查一次客户数据库
新执行器再查一次客户数据库
```

这会造成：

-客户数据被重复访问；
-外部 API 费用增加；
-两次查询可能跨越不同数据快照；
-无法判断差异来自接口还是数据变化；
-客户审计记录被放大。

本计划采用：

```text
同一次已授权结果
├── LegacySafeProjection
└── V1 ToolResult/Evidence Projection
```

另外提供两种验证：

1. **被动 Shadow：** 从旧链已有结果产生 V1 Evidence，不改变执行器。
2. **受控执行验证：** 只对冻结/Smoke/owner 验证请求使用新运行时单次调用，再做双投影。

禁止旧、新执行器同时查询同一个客户源。

## 17. Evidence 如何决定接收、拒收和补查

Evidence 不再无声跳过结果。每个 batch、envelope、candidate 都会产生决定：

```text
accepted
accepted_with_limitation
retained_not_counted
duplicate_merged
rejected
```

Requirement Coverage：

```text
covered
partial
missing
stale
conflicted
denied
```

Sufficiency：

```text
sufficient
delta_required
stop_with_limitations
refused
```

### Delta 的边界

Evidence 只能说明：

> 缺少哪个 requirement 的哪一种证据。

它不能指定：

-调用哪个工具；
-使用哪个 provider；
-执行什么 SQL；
-扩大哪个数据源；
-把时间范围放宽到哪里。

Execution 根据原 ScopeGrant、Capability Registry、依赖和剩余预算构建最小补查计划。客户试点默认整个 AgentRun 最多一次 Delta。

如果补查没有新 EvidenceGain，立即停止，不能形成 LangGraph 无限循环。

## 18. 插拔式能力能解决什么，不能解决什么

### 可以主要隔离的技术变化

```text
当前 Service → LangGraph
本地工具 → MCP
SQLite → Oracle/MySQL/API
当前 RAG → 其他检索引擎
旧 Provider → 新 Provider
```

这些变化通常集中在：

-Adapter；
-Registry；
-Runtime Data Profile；
-编排运行时实现。

### 不能假装零成本的业务变化

如果新增“预测”能力，而现有合同只描述历史事实，就不能把预测值强行塞进 `observed_fact`。

可能需要新增：

```text
forecast
hypothesis
simulation_result
```

这种变化属于业务语义扩展，会影响：

-Evidence type；
-Sufficiency；
-Claim Verifier；
-最终限制说明。

需要新合同版本、ADR 和 owner 审查。

因此准确说法不是“以后任何修改都不影响其他模块”，而是：

> **技术实现变化尽量被限制在 Adapter 和 Runtime；真正的业务语义变化通过版本化合同显式升级，不允许悄悄扩散。**

## 19. 今天批准的 EE-01～EE-14 可以怎样通俗理解

| 阶段 | 批次 | 通俗解释 |
|---|---|---|
| 先拍基线 | EE-01 | 把现有系统答题、查询、引用、记忆和耗时表现固定下来 |
| 定标准箱 | EE-02～EE-05 | 定义标准合同、权限标签、三类结果 Adapter 和中立编排协议 |
| 建统一收货台 | EE-06～EE-07 | Evidence 只有一个入口，所有货物先验合同、授权、来源和时效 |
| 仓库治理 | EE-08～EE-09 | 去重、冲突、Coverage、充分性和最多一次受限补查 |
| 装监控 | EE-10 | 真实记录执行图、Evidence 流和耗时，不保存客户原始内容 |
| 建对比后台 | EE-11 | 保存安全 Comparison，提供真实分页 API 和受限回放 |
| 建可视化控制台 | EE-12 | owner 能在前端比较旧链和新链，而不是只看后台日志 |
| 接 Shadow | EE-13 | 使用同一次数据结果跑旧、新投影，不重复访问数据源 |
| 最终验收 | EE-14 | DB、RAG、Analytics、Composite、隔离、前端、回滚全部过 Gate |

EE-14 通过后只表示：

```text
Execution → Evidence = gate_passed
```

仍然保持：

```text
FF_V2_EXECUTION_EVIDENCE_V1=false
ORCHESTRATION_RUNTIME=current
```

不会自动：

-接管最终答案；
-进入 Evidence → Analysis 实施；
-切到 LangGraph；
-连接客户生产库；
-开启客户流量。

## 20. 最终形成的三条稳定边界

### 第一条：Query Routing → Execution

```text
RoutePlan / AuthorizedScopeGrant
→ ExecutionPlan
```

隔离用户理解、业务目标和实际工具选择。

### 第二条：Execution → Evidence

```text
ExecutionResultBatch / ToolResultEnvelope
→ EvidenceIngressPort
→ EvidenceBundle
```

隔离调度器、工具和客户接口与证据底座。

### 第三条：Evidence → Analysis/Delivery

后续将设计：

```text
EvidenceBundle
→ VerifiedAnalysisSnapshot
→ 回答 / 图表 / 报表 / 导出
```

隔离证据验证和最终交付形式。

完整目标：

```text
各种执行实现
    ↓
ToolResultEnvelope
    ↓
EvidenceIngressPort
    ↓
EvidenceBundleRevision
    ↓
VerifiedAnalysisSnapshot
    ↓
回答 / 表格 / 图表 / 报表 / 导出
```

## 21. 最准确的总结

可以把本次重构总结为：

> **通过统一、版本化、受授权约束的工具结果合同和 Evidence 唯一入口，把执行方式与证据分析底座解耦。以后新增 MCP 工具、迁移 LangGraph、接入不同客户数据库时，主要新增或替换边缘 Adapter 和运行时实现，不要求 Evidence、Judge、Claim 和交付层理解每一种上游内部格式。**

预期效果：

```text
模块可替换
工具可插拔
调度器可升级
客户接口可扩展
数据权限不旁路
执行与证据可追踪
前端可以真实比较
核心分析链尽量稳定
```

但插拔不是零成本。它的真正价值是：

> **把变化成本集中在 Adapter、Registry 和版本合同上，不让一次工具或数据库变化牵动整条系统。**

## 22. EE-05 到底做了什么

EE-05 可以理解为给“统一收货合同”补上了一个稳定的运输调度台：

```text
已授权 ExecutionPlan
→ CurrentOrchestrationRuntime
→ PlanExecutor（单任务 / 复合 DAG / 并行 / 依赖 / 预算 / 超时 / 取消）
→ ExecutionResultBatch v1
→ ExecutionResultValidator
→ 后续 EvidenceIngressPort（EE-06）
```

以前 `PlanExecutor` 主要返回旧链能看懂的结果列表。现在它直接生成正式 Batch，每个结果都绑定 request、plan、ScopeGrant、runtime、节点、能力、来源和安全错误。`CurrentOrchestrationRuntime` 负责同一幂等键只执行一次；网络重试或重复提交只能拿到同一批已校验结果，不能偷偷再查一次数据库或扩大数据范围。

这里的短期 replay 不是新的“记忆机制”。它不理解用户对话，不保存跨会话偏好，也不供 RAG 再读一次记忆；它只是为一次 AgentRun 防止重复执行，并在 TTL、授权到期或 `release(agent_run_id)` 后失效。

未来换成 LangGraph 时，只需要新增另一个 `OrchestrationRuntime` 实现，把节点结果翻译成同一 `ExecutionResultBatch v1`。Evidence 不需要认识 LangGraph 的 Node、Command 或 checkpoint。EE-05 本身没有安装 LangGraph，也没有把新运行时切入权威回答主链。

## 23. 相关文档

- `docs/plans/2026-07-22-execution-evidence-interface-remediation.md`
- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- `docs/api/query_envelope_v1.md`
- `docs/api/route_plan_v1.md`
- `docs/api/trace_lineage_v1.md`
- `docs/architecture/system_operating_guide.md`
- LangGraph Graph API：<https://docs.langchain.com/oss/python/langgraph/graph-api>
- LangGraph Persistence：<https://docs.langchain.com/oss/python/langgraph/persistence>
