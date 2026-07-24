# Execution → Evidence v1 兼容台账

状态：EE-01～EE-12 已完成并逐项审计；权威切换尚未批准。

## 目的

本台账记录旧链安全投影与新 `ToolResultEnvelope v1` / Evidence 输入合同之间必须保持的行为。迁移采用“同一次受控结果、双路投影”，禁止旧、新执行器为 Shadow 重复访问客户数据源。

| 能力 | 旧链权威输出 | v1 标准载荷 | 必须保持 | 失败/回滚 |
|---|---|---|---|---|
| 文档 RAG | `EvidencePack.items` | `document_excerpts.v1` | KB/文件/页码/表格/来源跨度、排序和引用对应关系 | 无证据时明确拒绝或限制；关闭 v1 后旧链不变 |
| 业务明细查询 | `DbResultDTO` | `business_records.v1` | 行列策略执行后的字段、行数、顺序、空结果语义 | 授权/字段/来源不匹配在访问前拒绝 |
| 描述性分析 | `StructuredAnalysisResult` | `aggregate_metrics.v1` | 指标 ID、值、单位、期间、数据截止时间、来源查询引用 | 不从表格或 narrative 二次推算指标 |
| 复合执行 | `PlanExecutionResult` | `ExecutionResultBatch v1` | 节点依赖、部分成功、超时/取消、预算和安全错误 | 一个节点失败不能触发越权补查 |
| 短期记忆 | 顶层 Context Packet | `RequestRef.context_packet_*` | 每个请求只在 Query Routing 读取一次 | Execution/RAG/Evidence 不建立第二套记忆读取 |
| Citation | `CitationItem[]` | Canonical Citation Projection | 单一映射、稳定编号、安全预览、来源字段不丢失 | 前端/API 不做第二次业务映射 |
| 权限 | role + 既有策略 | ScopeGrant ref/hash + PolicyProof | actor/workspace/capability/source/entity/KB/document/行列策略 | role 字符串不能作为请求级授权证明 |
| 错误 | 既有安全提示 | safe error code/ref | 不泄漏 SQL、堆栈、连接信息或原始 payload | 可诊断但不可携带敏感内部详情 |
| Evidence 入口 | 旧 `EvidenceAssembler` 直接解析执行器 DTO/字典 | `EvidenceIngressPort` + `EvidenceCandidate v1` | 只按 payload family/version 标准化；完整保留 ref/hash/Grant/来源/freshness/requirement | 上下文不一致 fail closed；候选不提前声明 covered |
| Evidence 接收 | 旧逻辑以统一 `data_as_of` 过滤且静默跳过 | Admission decision + Provenance/Freshness assessment + payload-free Audit | 每个候选可追溯；文档 unknown 保留限制；restricted 不进普通下游 | 权限/版本/分类/过期拒绝必须有 Audit；不在此阶段计算 coverage |
| Evidence Bundle | 旧逻辑直接按 tool 结果填充 bundle/coverage | Dedup + typed Conflict + exact Coverage + immutable Bundle revision | 重复不重复计数；不同 provenance 保留；不可比不误冲突；kind/subject/限制/冲突不虚假覆盖；父 revision 可校验 | 当前只生成非权威快照；关闭/未接入时旧链不变，sufficiency/Delta 留给 EE-09 |
| Sufficiency / Delta | 旧链按具体工具结构判断是否补查 | `EvidenceSufficiencyDecision v1` + `EvidenceRequirementDelta v1` | mismatch 拒绝；Delta 不含执行指令；不扩权最小计划；成功依赖可证明复用；最多一次；无 EvidenceGain 停止 | 当前仅为非权威编排 seam；EE-11 前不接管流量，旧链不变 |
| Trace / Restricted Replay | 旧线性 chat spans + QR lineage + Replay v3 | typed Execution/Evidence DAG + Graph View + Replay v4 control proof | 真实时长、多父依赖、Retry/Resume/Delta 区分；普通 Trace 无 payload；受限读取先审计 | sink 故障不影响答案；Replay 无权限/缺 key/篡改/过期/audit 故障均 fail closed |
| 能力对比工作台 | 无统一 Execution/Evidence 对比可视化 | EE-11 Comparison API + EE-12 `/admin/traces` 工作台 | 真实 Store、服务端分页、真实 DAG、安全 Projection、受限读取审计、无 Mock fallback | 后端关闭显示禁用；无 Shadow 样本显示空态；不改变请求诊断或聊天 |

EE-02 复审后，`ExecutionResultBatch v1` 的 status、dependency、budget、failure、content summary 均由同一组 ToolResult 推导并交叉校验；载荷条数、载荷 hash、授权来源与实际 provenance 也必须一致。旧执行器无法提供过滤/脱敏计数时必须显式记录未知与 limitation，不能以 0 冒充已确认结果。

EE-03 复审后，授权 Gate 不再只看 node ID 或 role。request/actor/workspace、Grant/runtime 版本、计划 hash、精确节点定义、capability/source/entity/KB/document/attachment 与 expiry 必须在数据访问前闭合；运行时资源既不能超过 Grant，也不能超过节点自身的更窄范围。不能落实文档过滤的 connector 直接拒绝，不允许静默回退为全 KB 检索。

EE-04 复审后，三类 Adapter 均为单次、纯安全投影：DB 精确校验行列形状和缺失字段，Analytics 校验注册指标/固定单位并保留缺失原因，RAG 复核返回 KB 并保留 `table_fact/chunk` 来源类型。DB、Legacy RAG 和 typed RAG Citation 统一进入 canonical mapper；`chat_service` 不再拥有第二套 DB Citation 字段拼装。无法由 `aggregate_metrics.v1` 无损表达的“有行但无 KPI”结果明确失败，不允许通过读取表格或 narrative 重算来伪装兼容。

## 冻结评估覆盖

冻结集合位于 `tests/evaluation/execution_evidence_frozen_eval_v1.jsonl`，只保存查询形态、安全期望、数据访问次数上限、控制要求和已有测试 node ID，不保存真实 query、订单号、司机姓名、客户行、文档全文、SQL、会话历史或凭据。它覆盖 RAG、DB、任意/相对时间 Analytics、三类 composite、权限拒绝、空结果、工具失败、脱敏、Citation、追问和 `memory_reads=1` 的顶层单次记忆约束。

当前冻结文件规范化内容 SHA-256（统一 LF，跨 Windows/Linux 稳定）：

```text
d1a39a76f43b00e252d6a6f68f9e658bc6c884b641d187628de6a93b04513746
```

测试会校验该规范化内容 hash；修改基线必须显式更新 hash 并经 owner 审核，不能把运行时漂移伪装成测试修复。

## 可执行基线 Gate

每个 case 的 `guard_nodeids` 都指向现有真实行为测试。统一入口会先验证 catalogue schema、敏感数据、固定 hash、guard 是否真实存在、训练隔离，再运行全部行为守卫：

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
```

该 Gate 不访问客户生产库；守卫使用既有测试 double、临时库或 Smoke 数据边界。当前结果为 `38 passed`。

训练隔离复用生产离线飞轮的唯一判断函数 `assert_isolated`：精确/归一化重合或 literal Jaccard `>= 0.8` 一律阻断。`promote_train_cases.py` 已能读取本清单的安全 `query_shape`，不会因清单不含原始 query 而静默跳过隔离。

## 切换前 Gate

1. 冻结评估可重复，且与训练数据隔离。
2. DB/RAG/Analytics/Citation 的安全投影逐字段一致。
3. Shadow 只消费同一次执行结果，不重复访问数据源。
4. 普通 Trace、Graph State 和 Comparison 不保存客户原始 payload。
5. owner 审核通过前，旧链继续权威；EE-01～EE-12 不新增主链权威流量，也不接客户生产库。
6. EE-06 只生成候选证据；EE-07 只执行 admission/Provenance/Freshness decision；EE-08 只执行 dedup/conflict/coverage/Bundle revision；EE-09 只执行 Sufficiency、NextAction 与最多一次 bounded Delta；EE-10 只记录安全 Trace/Graph 与授权后的受限回放；EE-11 只持久化和读取同次执行的安全 Comparison；EE-12 只展示该控制面，不产生最终回答。
