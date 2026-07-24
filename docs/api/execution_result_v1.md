# ExecutionResultBatch / ToolResultEnvelope v1

状态：EE-02 合同已按 EE-05 标准重新审计；EE-05 当前运行时已产出并校验本合同，EE-06 已通过 `EvidenceIngressPort` 接收并标准化为候选证据。当前权威回答链尚未切换。

## 唯一边界语言

```text
ExecutionResultBatch v1
├─ request / plan / ScopeGrant / runtime refs
├─ revision / parent / idempotency / round / superstep
├─ status / dependency / budget / failure / content summaries
└─ ToolResultEnvelope v1[]
   ├─ node / attempt / capability / requirement bindings
   ├─ PolicyProof / SourceProvenance / Freshness
   ├─ typed payload + PayloadDescriptor
   ├─ warning / limitation / safe error
   └─ execution metrics
```

Execution 与 Evidence 只能通过这套版本化中立合同交接。合同中不得出现 Oracle cursor、SQLAlchemy row、MCP raw content、LangGraph node output、Chroma document、堆栈、SQL、连接信息或执行器私有 DTO。

## Typed payload

| `payload_kind` | 含义 | 允许来源 |
|---|---|---|
| `business_records.v1` | 已执行行列策略的业务记录；精确数值用字符串跨语言传递 | DB、受治理 API |
| `aggregate_metrics.v1` | 已由 Analytics 计算完成的指标 | Analytics snapshot |
| `document_excerpts.v1` | 可追溯且可引用的文档摘录 | RAG retrieval |
| `conversation_context.v1` | 顶层已选 Context Packet 的引用 | Query Routing；不得含完整历史 |

正式边界不接受 `dict[str, Any]`。Payload 通过鉴别字段解析并拒绝未知字段；记录、指标、摘录、引用 ID 必须唯一，浮点值必须有限。业务记录的每一行必须精确匹配已治理列，已返回列不能同时声明为缺失。指标单位优先服从已批准 Metric Registry，固定单位冲突直接拒绝；空值的 `missing_reason` / `previous_missing_reason` 原样保留而不伪造为零。文档摘录保留 `source_type`，使 `table_fact` 与 `chunk` 的 Citation 身份不会在边界丢失。

`PayloadDescriptor` 固定 payload kind、存储方式、数据分类、条数和内容 hash：

- `inline_ephemeral` 必须携带 payload，内容 hash 和 item count 必须精确一致。
- `restricted_ref` 只带受限引用，不把受限数据塞入普通 State/Trace。
- `none` 必须为 0 条并使用 `canonical_sha256(None)`；失败、拒绝、超时、取消、跳过和空结果不得伪装成有载荷结果。

## 授权、策略和来源

- role 不是授权证明。每个结果必须绑定相同的 `ScopeGrantRef` 和 `PolicyProof`。
- capability、entity、source 必须落在 PolicyProof 授权集合内；跨请求、计划、Grant、运行时或轮次混装一律拒绝。
- `SourceProvenance` 必须记录 source/release/snapshot 或 index、connector、data profile、版本和有时区的检索时间。
- 成功或空结果必须有来源；失败结果只携带安全错误码，不得泄漏内部异常。
- `decision=filtered` 时记录过滤/脱敏数量。旧执行器暂时拿不到计数时值为 `null`，并强制输出 `POLICY_FILTER_COUNTS_UNAVAILABLE` limitation；严禁伪造为 0。
- Freshness 区分 `known`、`unknown`、`not_applicable`；未知必须显式保留，不能用当前时间冒充数据时间。

在产生本合同之前，EE-03 `ExecutionScopeBinding` 已完成调用前授权：计划不可重新绑定到其他 Grant；运行时 source/entity/KB/document/attachment 必须同时属于 Grant 和节点范围；计划 hash、精确节点定义和 Grant expiry 在每次调用前复核。当前 connector 无法落实的过滤维度必须明确拒绝，不能静默扩大查询范围。

## Batch 完整性

- Batch 与 ToolResult 均携带 idempotency、attempt、execution round 和 superstep。
- Batch 状态由 ToolResult 状态唯一推导：`completed/partial/denied/failed/cancelled`。
- dependency、budget、failure、content summary 必须和结果逐项一致；调用者不能手填另一套统计。
- revision 1 无父引用；后续 revision 必须引用同一 Batch 的紧邻上一版。
- canonical hash、未知版本、未知字段、重复调用/节点/幂等键、时间逆序、错误摘要或载荷摘要不一致全部 fail closed。

## 当前兼容与未来迁移

当前 Service 调度器只执行一次，各 Legacy 工具结果由 Adapter 转成正式合同；Adapter 不重查数据库、不重读记忆、不重算业务指标。未来 MCP、Oracle、其他 RAG 引擎或 LangGraph 节点也必须先转换成同一合同，Evidence 不直接理解提供方格式。

EE-04 适配器会在纯投影时再次检查返回行宽、KB 身份、注册指标和固定单位。`StructuredAnalysisResult` 有数据行但没有可表达的聚合指标时，不允许从表格或 narrative 二次推算，而是明确拒绝该 `aggregate_metrics.v1` 投影；零行且零指标按空结果处理。DB 与 RAG 的 Legacy/V1 Citation 均进入同一个 canonical mapper，Wire DTO 与 SSE 事件结构未变。

EE-02 没有新增线上能力开关、不连接客户生产库、不安装 LangGraph。真实主链切换仍由后续 owner Gate 和 rollout flag 控制。
