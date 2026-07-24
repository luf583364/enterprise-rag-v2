# Execution → Evidence 接口整改实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task.

**状态：** Owner 已逐项批准架构与批次设计；等待实施前工作区 Gate。

**批准日期：** 2026-07-22

**范围：** 四层主链的第二层 Execution 与第三层 Evidence 之间，以及该边界必需的真实 Trace/能力对比控制台。
**不包含：** Query Routing 合同返工、Evidence → Analysis 合同、最终回答/报表改造、LangGraph 依赖安装、客户生产库接入。

## 1. 冻结结论

本阶段采用：

```text
兼容桥接
+ 单次数据访问
+ Legacy/V1 双路消费
+ 后端真实 Comparison Store
+ 前端能力对比工作台
+ 图运行时中立合同
+ Shadow 分能力门禁
+ 单开关回滚
```

目标边界：

```text
Validated ExecutionPlan
  -> OrchestrationRuntime
  -> ExecutionResultBatch v1
  -> ToolResultEnvelope v1[]
  -> EvidenceIngressPort
  -> EvidenceBundleRevision v1
  -> EvidenceSufficiencyDecision v1
  -> optional EvidenceRequirementDelta v1
```

完成后必须满足：

1. Execution 不生成最终回答、最终 Citation、Claim、图表或报表。
2. Evidence 不读取数据库、向量库、会话记忆或具体工具实现。
3. 两层只通过版本化、冻结、拒绝未知字段的 DTO/Protocol 通信。
4. 每个结果可回指请求、计划、ScopeGrant、数据源版本、Runtime Data Profile 和 release。
5. 每个结果的接收、拒收、去重、冲突、Coverage 和 Delta 决定都可在真实 Trace 中回溯。
6. 普通日志、Graph State 和 Comparison Store 不保存原始客户行、SQL、文档全文、凭据或隐藏字段。
7. Shadow 使用同一次已授权结果，不重复查询数据库、向量库或分析数据。
8. 前端能力对比数据全部来自真实后端，不使用 Mock fallback 或估算 Span。
9. 当前编排器与未来 LangGraph 通过同一 `OrchestrationRuntime` 协议接入；业务合同不导入 LangGraph 类型。
10. 关闭权威开关即可恢复旧路径，旧 RAG、引用、SSE、会话和日志保持可用。

## 2. 边界与非目标

### 2.1 本轮负责

```text
ExecutionPlan
→ 单一/复合执行
→ ToolResultEnvelope
→ Evidence 接收、归一化与治理
→ EvidenceBundle revision
→ Sufficiency/受限 Delta
→ 真实 Trace/Comparison/前端观测
```

### 2.2 本轮不负责

- 不修改第一层 RoutePlan/Goal 的业务语义。
- 不重新读取或压缩短期记忆；唯一记忆读取仍在 Query Routing。
- 不设计 Evidence → Analysis 的 Claim/最终回答/报表合同。
- 不让 Report Generator 访问源库；旧 `report_generate` adapter 继续固定拒绝。
- 不安装或启用 LangGraph。
- 不连接客户生产数据库。
- 不删除旧路径，直到完整四层 Gate 和 owner 切换批准完成。

## 3. 当前实现审计结论

现有 `PlanExecutor`、工具 adapter、`ToolResultEnvelope`、`EvidenceAssembler`、`EvidenceSufficiencyJudge` 和 `DeltaReplanner` 可以复用基础思想，但仍是组件样机：

| 当前问题 | 风险 | 本计划处理 |
|---|---|---|
| Evidence import Execution application 类 | 更换调度器会牵动 Evidence | 移到中立 domain contract + Port |
| `payload: dict[str, Any]` | 任意字段穿透、无法版本校验 | 受控 discriminated payload union |
| `permission_scope=role` | 角色名不能证明请求级数据授权 | ScopeGrant ref/hash + PolicyProof |
| 来源版本为任意 dict | 无法区分数据库、文档、索引和 release | 类型化 SourceProvenance |
| `data_as_of=None` 被静默排除 | 合法 RAG 文档可能永远无法入 Evidence | 按 requirement 建模 freshness |
| Assembler 按 `tool_name` 分支 | 新能力必须改核心 | `(payload_kind, version)` Normalizer Registry |
| 一个 payload 自动覆盖节点全部 requirement | 可能形成虚假 Coverage | 显式 requirement binding + 独立验证 |
| 无拒收记录 | 无法排查证据为何消失 | IngestionDecision + reason code |
| 去重/冲突缺少单位、期间、粒度 | 可能误合并或误判冲突 | canonical identity + comparability |
| Scope mismatch 返回 clarify | 授权错误被当成用户表达问题 | fail closed/refused + Audit |
| Delta 清依赖且只校验 capability | 可能破坏语义依赖或扩大范围 | typed delta + scope/budget/依赖重验 |
| 组件未进入主干 | 代码存在但不代表真实运行 | 被动 Shadow + 受控执行验证 |
| Trace 部分阶段耗时为前端估算 | 不能用于验收 | 后端真实 DAG Span |

## 4. 迁移方案

### 4.1 冻结方案：单次执行、双路消费

```text
同一次受控能力结果
        ├─→ LegacySafeProjection → 当前回答链
        └─→ ToolResultEnvelope v1
             → Evidence Pipeline
             → V1 Safe Projection
             → Comparison Record
```

Shadow 不允许旧、新两个执行器分别查询同一客户数据源。验证分为：

1. **被动 Shadow：** 对既有结果做 v1 adapter/Evidence/Comparison，不改变执行器。
2. **受控执行验证：** 只对冻结评估、Smoke 数据和 owner 显式验证请求使用当前新运行时单次调用，再由 Legacy/V1 双投影消费。

旧 adapter 的删除条件：

- 本边界 Gate 通过；
- Evidence → Analysis 合同完成；
- 完整四层引用、展示、报告和 Trace Gate 通过；
- owner 批准权威切换；
- 回滚观察期结束。

### 4.2 拒绝的方案

- **一次性替换旧 EvidencePack/DbResultDTO/AnalyticsResult：** 同时触碰 Execution、Evidence、Analysis、Citation 和前端，回归不可定位。
- **继续使用任意 dict + tool-name 分支：** 破坏模块化、版本治理和客户数据控制。
- **领域合同直接导入 LangGraph：** 把自研调度耦合换成框架耦合，未来仍需重写。

## 5. LangGraph-ready 原则

本阶段新增图运行时中立合同，但不安装 LangGraph：

```text
OrchestrationRuntime Protocol
        ├── CurrentOrchestrationRuntime
        └── FutureLangGraphRuntimeAdapter
```

LangGraph 的 `State -> Partial<State>`、conditional edges/Command、checkpoint/pending writes 可分别映射到本项目的 `AgentRunState`、`AgentRunStatePatch`、`NextAction`、checkpoint ref 和幂等 Batch；领域代码不返回 LangGraph `Command`，也不保存 LangGraph Python 类名。

强制规则：

```text
LangGraph thread_id = agent_run_id
LangGraph thread_id != conversation_session_id
```

Graph checkpoint 只承担一次 AgentRun 的执行恢复，不成为第二套会话记忆。Graph State 只保存安全 ref/hash/status/control；完整客户 payload 留在请求内临时存储或 Restricted Replay。

参考：

- [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Checkpointing](https://reference.langchain.com/python/langgraph/checkpoints)

## 6. 核心合同

### 6.1 公共引用

```text
RequestRef
|- request_id / trace_id / agent_run_id
|- query_envelope_hash
|- context_packet_id / revision

PlanRef
|- route_plan_id / revision / hash
|- execution_plan_id / revision / hash

ScopeGrantRef
|- grant_id / version / hash
|- scope_outcome
|- issued_at / expires_at

RuntimeRef
|- release_id
|- runtime_data_profile_id / version
|- capability_registry_version
|- source_binding_version
|- policy_snapshot_version
`- contract_version
```

公共引用不携带原始 query、客户端 history、Cookie、Token、完整 ScopeGrant 或客户连接信息。

### 6.2 AgentRunState v1

```text
AgentRunState
|- schema_version: agent-run-state.v1
|- state_id / revision / parent_revision_ref?
|- request_ref / plan_ref / scope_grant_ref / runtime_ref
|- lifecycle
|- execution_state_ref
|- evidence_state_ref
|- budget_state
|- control_state
|- next_action
|- error_refs[]
|- created_at / updated_at
`- state_hash
```

Lifecycle：

```text
created | plan_validated | executing | execution_partial
| execution_completed | evidence_processing | evidence_ready
| delta_required | stopped_with_limitations | refused
| cancelled | failed | ready_for_analysis
```

`AgentRunStatePatch` 必须有 expected revision、source node、idempotency key 和 patch hash；只能追加 execution/bundle refs、减少预算和更新状态，不能修改 request/plan/ScopeGrant/runtime 或增加权限/预算。

`NextAction`：

```text
execute_ready_nodes | seal_execution_batch | process_evidence
| request_bounded_delta | continue_to_analysis
| continue_to_analysis_limited | stop_with_limitations
| refuse | cancel | fail
```

### 6.3 ExecutionResultBatch v1

```text
ExecutionResultBatch
|- schema_version: execution-result-batch.v1
|- batch_id / revision / parent_batch_ref?
|- request_ref / plan_ref / scope_grant_ref / runtime_ref
|- execution_round: initial | bounded_delta | resumed
|- status: completed | partial | denied | failed | cancelled
|- started_at / finished_at
|- results: ToolResultEnvelope[]
|- dependency_summary
|- budget_usage
|- failure_summary
|- content_summary
`- batch_hash
```

### 6.4 ToolResultEnvelope v1

```text
ToolResultEnvelope
|- schema_version: tool-result.v1
|- tool_call_id / idempotency_key / attempt
|- node_ref / request_ref / plan_ref / scope_grant_ref / runtime_ref
|- capability_ref
|- status: ok | empty | denied | failed | timeout | cancelled | skipped
|- requirement_bindings[]
|- policy_proof
|- provenance[]
|- temporal_scope / freshness
|- payload_descriptor
|- payload: discriminated union
|- warnings[] / limitations[]
|- execution_metrics
|- safe_error?
|- payload_hash
`- envelope_hash
```

首批 payload：

```text
business_records.v1
aggregate_metrics.v1
document_excerpts.v1
conversation_context.v1（仅引用 ContextPacket，不重新读记忆）
```

Storage mode：

```text
inline_ephemeral | restricted_ref | none
```

Graph State、普通 Trace 和 Comparison Store 不保存 inline payload。

### 6.5 PolicyProof 与 Provenance

`PolicyProof` 至少保存 ScopeGrant ref/hash、授权 capability/source/entity、已应用 row/field policy refs、脱敏/移除计数、输出分类和 proof hash；不得保存 SQL、策略表达式或隐藏字段。

`SourceProvenance` 使用闭合 source kind：

```text
governed_database | governed_api | knowledge_document
| vector_index | analytics_snapshot | context_packet
```

每项绑定 source/version/snapshot/index/document/connector/data-profile/retrieved-at 和 provenance hash。

## 7. Evidence 合同与固定处理顺序

### 7.1 EvidenceIngressPort

```python
class EvidenceIngressPort(Protocol):
    def ingest(
        self,
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> EvidenceProcessingResult: ...
```

入口不接受 Executor、Tool、DB、Retrieval、Analytics、原始 query 或会话历史。

### 7.2 Normalizer Registry

选择键只能是：

```text
(payload_kind, payload_schema_version)
```

不得按 tool、客户、provider、数据库类型或 Python 类选择。Normalizer 无副作用、不访问外部数据、不产生最终 Citation、不判断整包充分性。

### 7.3 EvidenceCandidate

首批类型：

```text
business_record | metric_observation | document_support | context_reference
```

Candidate 带 source envelope、requirement binding、subject/time/freshness、provenance、policy proof ref、normalized content、canonical identity、classification 和 hash；尚未通过接收门前不能称为正式 Evidence。

### 7.4 固定处理顺序

```text
1. Batch 合同/hash
2. Request/Plan 绑定
3. ScopeGrant
4. Envelope 合同/hash
5. PolicyProof
6. Provenance
7. Normalizer
8. Requirement binding
9. Classification
10. Freshness
11. Dedup
12. Conflict
13. Coverage
14. Bundle revision sealing
15. Sufficiency
```

插件不能重排或绕过。

### 7.5 IngestionDecision

```text
accepted | accepted_with_limitation | retained_not_counted
| duplicate_merged | rejected
```

每个 batch/envelope/candidate 记录 stage、outcome、安全 reason code、requirement refs、limitations、duplicate/conflict ref 和 decision hash。禁止静默 `continue`。

授权、合同、hash、未注册 payload、来源/版本缺失、requirement/scope 不匹配属于硬拒绝；freshness unknown、partial fields、duplicate、不可比或 conflict 属于显式 limitation/retained/coverage 状态。

### 7.6 Freshness

```text
known | unknown | not_applicable
```

数据库/指标使用 data cutoff/snapshot；文档使用 document version/effective time/index version。是否允许 unknown 满足 requirement 由该 requirement 的 freshness 规则决定。禁止使用服务器当前时间兜底。

### 7.7 Dedup、Conflict、Coverage

Dedup identity 必须包含对应类型的 source/snapshot/row-or-metric-or-document identity/subject/period/unit/granularity/aggregation/version；合并后保留全部 provenance。

只有 metric、unit、subject、period、granularity、aggregation 和授权投影一致时才比较数值。不可比项不标 conflict；Evidence 默认不自动挑选权威来源。

Coverage：

```text
covered | partial | missing | stale | conflicted | denied
```

每个 requirement 独立验证，不因节点绑定多个 requirement 自动全部覆盖。

### 7.8 EvidenceBundleRevision v1

```text
EvidenceBundleRevision
|- schema_version: evidence-bundle.v1
|- bundle_id / revision / parent_bundle_ref?
|- request_ref / plan_ref / scope_grant_ref / runtime_ref
|- execution_batch_refs[]
|- accepted_items[]
|- ingestion_decisions[]
|- dedup_groups[] / conflict_sets[]
|- requirement_coverage[]
|- limitations[]
|- created_at / sealed_at
`- bundle_hash
```

Bundle sealed 后不可修改；Delta 创建新 revision，不能覆盖旧 revision。Grant/Profile/Plan hash 变化时不能追加到同一 lineage。

### 7.9 Citation 单一来源

Document candidate 被接收后，由 Evidence-owned canonical mapper 产生 `EvidenceCitationRef`。迁移期现有 Citation API 和新 Evidence 共用该 mapper，后续 Analysis/回答/报告/前端原样使用，禁止二次字段映射。

## 8. Sufficiency 与受限 Delta

### 8.1 EvidenceSufficiencyDecision

```text
outcome: sufficient | delta_required | stop_with_limitations | refused
```

映射：

```text
sufficient              -> continue_to_analysis
delta_required          -> request_bounded_delta
stop_with_limitations   -> continue_to_analysis_limited
refused                 -> refuse
```

ScopeGrant/hash/actor/workspace、row/field proof、来源授权、Bundle 混入、合同/hash 篡改和数据泄漏风险一律 `refused`，不能 `clarify` 或 Delta。

### 8.2 EvidenceRequirementDelta

Delta 只描述 unresolved evidence、missing dimensions、subject/time/freshness/granularity、原 ScopeGrant、允许 evidence kinds、previous attempts、forbidden repetitions、remaining budget 和 expiry；禁止携带 tool/capability/SQL/provider/物理源参数。

Execution 收到 Delta 后重新执行：

```text
schema/hash -> parent refs -> Grant -> budget -> capability registry
-> exclude repeats -> preserve dependencies -> minimal plan -> Plan Validator
```

客户试点默认整个 AgentRun 最多一次 replan。

### 8.3 Retry、Resume、Delta 分离

- Retry：同一 node/input/Grant，attempt + 1，必须由计划允许。
- Resume：从 checkpoint 继续，已成功节点不重跑。
- Delta：新 plan revision、execution round、batch 和 bundle revision。

每次 capability call 生成 CallFingerprint；同 fingerprint 已返回确定性 ok/empty/denied/相同 hash 时不得重复执行。Delta 后计算 EvidenceGain；新增 evidence/coverage/conflict/freshness/hash 全为 0 时立即 `stop_with_limitations`。

## 9. Trace 与 Comparison

### 9.1 真实 Graph Trace

Query Routing 的线性 lineage 保留；Execution 使用真实 parent/child DAG spans。

`OrchestrationGraphView`：

```text
graph_id / request_ref / orchestration_runtime / state_revision
nodes[] / edges[] / execution_rounds[] / critical_path_ms / graph_hash
```

Node kind 使用中立名称：

```text
plan_validation | capability_execution | batch_sealing
| evidence_validation | normalization | deduplication
| conflict_detection | coverage | sufficiency
| delta_planning | analysis_handoff
```

每个节点记录真实 started/finished/duration/attempt/round/superstep/status/ref/hash/reasons/budget/count；禁止前端按总耗时比例估算。

### 9.2 Comparison Record

Legacy 与 V1 必须使用同一 request/Grant/Profile/source snapshot/数据访问结果，否则标记 `not_comparable`。

Verdict：

```text
match | expected_governance_delta | mismatch
| incomplete | comparison_error
```

强一致维度：数据访问次数、DB 授权投影与 row identity、Analytics metric/value/unit/entity/period、RAG source/order、Citation identity/order、memory read count、Grant/Profile/release/snapshot。

Evidence 接收、freshness、dedup、conflict、coverage、sufficiency、delta 等旧链不存在的治理信息允许标记 `expected_governance_delta`，不自动视为退化。

### 9.3 Comparison Store 与受限详情

`ExecutionEvidenceComparisonStore` 提供 append/list/get/aggregate/purge。Local 使用应用 SQLite；未来客户部署使用同协议的批准应用控制库 adapter，不写客户业务库。

普通 Store 仅保存 ref/hash/count/status/reason/version/duration/verdict/安全 source/semantic field IDs；完整授权投影如需排错进入 AES-GCM Restricted Replay，TTL、读取权限和每次 Audit 均强制。

默认：Comparison 摘要 30 天、Restricted Replay 7 天，均可配置。临时 Evidence payload 请求结束释放。

## 10. 前端能力对比工作台

继续复用现有 App Shell、`/admin/traces`、设计 tokens、Vue 3/TypeScript/Pinia 和 ECharts：

```text
线上 Trace
├── 请求诊断
└── 能力对比
    ├── 对比总览
    └── 单请求详情
```

页面显示真实运行模式、Release、Runtime Profile、更新时间、Shadow 请求数、一致率、预期治理差异、真实 mismatch、数据控制拦截和 P95 增量。

主区域沿用左右布局：左侧服务端分页请求列表；右侧包含差异摘要、执行 DAG、Evidence 流转、版本与数据控制页签。左右容器等高、内部滚动，保留现有页面布局密度。

必须支持 loading/ready/empty/error/permission-denied/feature-disabled/partial/stale/restricted-denied/snapshot-expired；接口失败不回退 Mock。DAG 提供可访问表格替代，状态不只靠颜色，支持键盘、focus-visible、reduced motion 和 1440/1680/1920 布局验收。

普通前端只读安全 Projection。受限数据通过单独授权接口读取并审计；无权限时明确显示原因。

## 11. 配置、状态与回滚

### 11.1 状态

```text
disabled | code_ready | shadow_running | gate_passed
| authoritative | blocked
```

前端必须显示真实后端状态；代码存在不等于真实运行。

### 11.2 现有开关

```text
FF_V2_EXECUTOR
FF_V2_EVIDENCE_BUNDLE
FF_V2_EVIDENCE_JUDGE
```

### 11.3 新增开关

```text
FF_V2_EXECUTION_EVIDENCE_SHADOW
FF_V2_EXECUTION_EVIDENCE_COMPARISON
FF_V2_EXECUTION_EVIDENCE_V1
```

本阶段本地最终意图：

```text
SHADOW=true
COMPARISON=true
V1=false
```

权威 V1 依赖完整四层 Gate 和 owner 批准，本阶段不得自动打开。

### 11.4 参数

```text
ORCHESTRATION_RUNTIME=current
EXECUTION_EVIDENCE_MAX_REPLANS=1
EXECUTION_EVIDENCE_PAYLOAD_STORAGE=ephemeral
EXECUTION_EVIDENCE_COMPARISON_RETENTION_DAYS=30
EXECUTION_EVIDENCE_RESTRICTED_RETENTION_DAYS=7
EXECUTION_EVIDENCE_MAX_PAYLOAD_BYTES=<owner reviewed value>
EXECUTION_EVIDENCE_SHADOW_CAPABILITIES=<approved ids>
EXECUTION_EVIDENCE_CUTOVER_CAPABILITIES=
```

`ORCHESTRATION_RUNTIME=langgraph` 在 adapter 未实现时必须启动失败/blocked，不得静默回退。Cutover capabilities 在 Evidence → Analysis 完成前保持为空。

所有新增开关和参数按 AGENTS.md 标准写入根 `.env` 并紧邻中文注释；`.env.example` 安全默认 false、两个 YAML 完整镜像。关闭 Shadow/Comparison/V1 分别停止旁路、对比和权威接口，旧聊天路径保持可用；回滚不删除 Trace/Audit/Comparison，不自动重放请求，不更换数据源或扩大权限。

## 12. 分批实施计划

### 实施前工作区 Gate

当前 2026-07-20/21 改动仍有已暂存和未暂存内容。EE-01 前必须由 owner 完成或隔离现有提交，确认 Alembic head，并创建短期分支 `batch/execution-evidence-v1`。禁止把 EE 改动混入既有暂存集合。

每批一个可审查提交；Gate 未绿不进入下一批；全程不接客户生产库。

### EE-01：冻结现有能力基线

**Files:**

- Create: `tests/evaluation/execution_evidence_frozen_eval_v1.jsonl`
- Create: `tests/evaluation/test_execution_evidence_frozen_eval.py`
- Create: `docs/migration/execution_evidence_compatibility_ledger.md`
- Modify: `docs/architecture/system_operating_guide.md`

冻结知识问答、多文档/无结果 RAG、订单/司机运单、任意/相对时间、Analytics、三种 composite、权限/空结果/失败/脱敏/Citation/追问。只保存安全 Projection。

**Gate:** 基线可重复、train/eval 隔离、现有功能不变、无原始敏感 fixture。

### EE-02：冻结 AgentRunState/ExecutionResult/ToolResult 合同

**Files:**

- Create: `docs/api/agent_run_state_v1.md`
- Create: `docs/api/execution_result_v1.md`
- Create: `docs/decisions/2026-07-22-execution-evidence-runtime-v1.md`
- Create: `apps/api/app/domain/agent_run/state.py`
- Create: `apps/api/app/domain/agent_run/execution_result.py`
- Modify: `apps/api/app/application/agent_tools.py`
- Modify: `apps/api/app/application/plan_executor.py`
- Test: `apps/api/app/tests/test_agent_run_state_contract_v1.py`
- Test: `apps/api/app/tests/test_execution_result_contract_v1.py`
- Test: `apps/api/app/tests/test_tool_result_envelope_contract_v1.py`

实现版本、immutable、extra forbid、canonical hash、payload union、refs、revision/patch/idempotency/attempt/round/superstep/safe error/freshness/policy/provenance。旧 import 临时 re-export。

**Gate:** 未知字段/版本拒绝、hash/round-trip 稳定、State 无客户 payload、不安装 LangGraph。

### EE-03：请求、计划与 ScopeGrant 贯通

**Files:**

- Create: `apps/api/app/application/execution_control_context.py`
- Modify: `apps/api/app/application/authorized_scope_service.py`
- Modify: `apps/api/app/domain/agent_run/execution_plan.py`
- Modify: `apps/api/app/domain/query_routing/scope_grant.py`
- Modify: `apps/api/app/application/agent_tools.py`
- Test: `apps/api/app/tests/test_execution_scope_binding_v1.py`
- Test: `apps/api/app/tests/test_execution_control_context_v1.py`
- Test: `apps/api/app/tests/test_authorized_scope_grant.py`

**Gate:** actor/workspace/Grant/plan/capability/source/entity/KB/document mismatch 在数据访问前 100% fail closed。

### EE-04：类型化适配现有 RAG、DB、Analytics

**Files:**

- Create: `apps/api/app/application/tool_payload_adapters.py`
- Modify: `apps/api/app/application/agent_tools.py`
- Create: `apps/api/app/domain/evidence/citation_mapper.py`
- Modify: `apps/api/app/api/citations.py`
- Test: `apps/api/app/tests/test_agent_tool_payload_contracts_v1.py`
- Test: `apps/api/app/tests/test_citation_single_source_v1.py`
- Test: `apps/api/app/tests/test_chat_memory_compatibility.py`
- Test: `apps/api/app/tests/test_retrieval_answer.py`

映射 `DbResultDTO -> business_records.v1`、Analytics -> aggregate metrics、EvidencePack -> document excerpts；不重查、不重算、不重读记忆。

**Gate:** DB/Analytics/RAG/Citation 安全 Projection 100% 一致，memory selector 仍一次。

### EE-05：编排运行时中立化与 Execution Batch

**Files:**

- Create: `apps/api/app/application/orchestration_runtime.py`
- Create: `apps/api/app/application/current_orchestration_runtime.py`
- Modify: `apps/api/app/application/plan_executor.py`
- Modify: `apps/api/app/domain/agent_run/budget.py`
- Create: `apps/api/app/application/execution_result_validator.py`
- Test: `apps/api/app/tests/test_orchestration_runtime_protocol.py`
- Test: `apps/api/app/tests/test_current_orchestration_runtime.py`
- Test: `apps/api/app/tests/test_plan_executor.py`
- Test: `apps/api/app/tests/test_execution_result_validator_v1.py`

**Gate:** single/composite/parallel/dependency/partial/timeout/cancel/idempotent replay/stale revision/budget/safe error 全覆盖，不安装 LangGraph。

### EE-06：EvidenceIngressPort 与 Normalizer Registry

**Files:**

- Create: `apps/api/app/domain/evidence/__init__.py`
- Create: `apps/api/app/domain/evidence/ports.py`
- Create: `apps/api/app/domain/evidence/candidates.py`
- Create: `apps/api/app/domain/evidence/normalizers.py`
- Modify: `apps/api/app/application/evidence_assembler.py`
- Modify: `apps/api/app/application/container.py`
- Test: `apps/api/app/tests/test_evidence_ingress_port_v1.py`
- Test: `apps/api/app/tests/test_evidence_normalizer_registry_v1.py`
- Test: `apps/api/app/tests/test_evidence_layer_isolation_v1.py`

**Gate:** Evidence 只依赖合同/Port；不 import Executor/Tool/客户 adapter；单测不初始化真实 DB/vector/LLM。

### EE-07：Evidence 接收门、Provenance 与 Freshness

**Files:**

- Create: `apps/api/app/domain/evidence/ingestion.py`
- Create: `apps/api/app/domain/evidence/provenance.py`
- Create: `apps/api/app/domain/evidence/freshness.py`
- Create: `apps/api/app/domain/evidence/decisions.py`
- Modify: `apps/api/app/domain/agent_run/evidence.py`
- Test: `apps/api/app/tests/test_evidence_ingestion_policy_v1.py`
- Test: `apps/api/app/tests/test_evidence_provenance_v1.py`
- Test: `apps/api/app/tests/test_evidence_freshness_v1.py`
- Test: `apps/api/app/tests/test_evidence_data_classification_v1.py`

**Gate:** 无静默丢弃；合法 RAG 文档不因数据库式 cutoff 消失；unknown 不冒充 covered；权限拒绝有 Audit。

### EE-08：Dedup、Conflict、Coverage 与 Bundle Revision

**Files:**

- Create: `apps/api/app/domain/evidence/deduplication.py`
- Create: `apps/api/app/domain/evidence/conflicts.py`
- Create: `apps/api/app/domain/evidence/coverage.py`
- Modify: `apps/api/app/domain/agent_run/evidence.py`
- Modify: `apps/api/app/application/evidence_assembler.py`
- Test: `apps/api/app/tests/test_evidence_deduplication_v1.py`
- Test: `apps/api/app/tests/test_evidence_conflicts_v1.py`
- Test: `apps/api/app/tests/test_evidence_coverage_v1.py`
- Test: `apps/api/app/tests/test_evidence_bundle_revision_v1.py`

**Gate:** 重复不重复计数、不可比不误冲突、冲突不 covered、requirement 不虚假覆盖、旧 revision 不变。

### EE-09：Sufficiency、NextAction 与 Delta Replan

**Files:**

- Modify: `apps/api/app/domain/agent_run/sufficiency.py`
- Modify: `apps/api/app/domain/agent_run/delta_replanner.py`
- Modify: `apps/api/app/domain/agent_run/plan_validator.py`
- Create: `apps/api/app/application/execution_evidence_orchestrator.py`
- Test: `apps/api/app/tests/test_evidence_sufficiency_v1.py`
- Test: `apps/api/app/tests/test_delta_requirement_contract_v1.py`
- Test: `apps/api/app/tests/test_delta_replan_scope_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_orchestrator_v1.py`

**Gate:** Delta 无 tool/SQL/provider、范围只缩小、必要依赖保留、相同 fingerprint 不重跑、无 gain 停止、最多一次、scope mismatch refused。

### EE-10：真实 Graph Trace 与受限回放

**Files:**

- Modify: `docs/api/trace_lineage_v1.md`
- Create: `apps/api/app/domain/observability/execution_evidence_trace.py`
- Modify: `apps/api/app/domain/observability/lineage.py`
- Modify: `apps/api/app/domain/observability/replay.py`
- Test: `apps/api/app/tests/test_execution_evidence_trace_v1.py`
- Test: `apps/api/app/tests/test_execution_graph_view_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_replay_safety_v1.py`
- Test: `apps/api/app/tests/test_trace_data_safety.py`

**Gate:** 真实时长、完整父子关系、Retry/Resume/Delta 可区分、敏感扫描 0 命中、sink 故障不影响 Shadow 旧答案。

### EE-11：Comparison Engine、Store 与管理 API

**Files:**

- Create: `docs/api/execution_evidence_comparison_v1.md`
- Create: `apps/api/app/domain/observability/execution_evidence_comparison.py`
- Create: `apps/api/app/application/execution_evidence_comparison_service.py`
- Create: `apps/api/app/infrastructure/persistence/sqlite_execution_evidence_comparison_store.py`
- Create: `apps/api/alembic/versions/20260722_0018_execution_evidence_comparisons.py`（实施时先确认 head）
- Create: `apps/api/app/schemas/execution_evidence_comparison.py`
- Create: `apps/api/app/api/execution_evidence_comparison.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Test: `apps/api/app/tests/test_execution_evidence_comparison_engine_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_comparison_store_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_comparison_api_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_comparison_retention_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_config_v1.py`

提供 summary/list/detail/graph/restricted-view；服务端分页；受限读取 Audit；TTL 清理；关闭不影响聊天。

**Gate:** 数据来自真实 Store，无原始 rows/SQL/全文，API/配置/迁移/保留策略全绿。

### EE-12：前端能力对比工作台

**Files:**

- Modify: `apps/web/src/modules/console/pages/TracesPage.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ComparisonMetricRow.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ComparisonFilters.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ComparisonRequestList.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ComparisonDiffMatrix.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ExecutionDagGraph.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/EvidenceFlowPipeline.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/ComparisonTrendChart.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/RuntimeProvenancePanel.vue`
- Create: `apps/web/src/modules/console/components/execution-evidence/RestrictedReplayDrawer.vue`
- Modify: `apps/web/src/modules/console/api/index.ts`
- Modify: `apps/web/src/modules/console/api/types.ts`
- Create: `packages/shared-types/src/execution-evidence-comparison.ts`
- Modify: `packages/shared-types/src/index.ts`
- Create: `apps/web/src/modules/console/pages/ExecutionEvidenceComparisonPage.test.ts`
- Create: `apps/web/src/modules/console/components/execution-evidence/ExecutionDagGraph.test.ts`
- Create: `apps/web/src/modules/console/components/execution-evidence/EvidenceFlowPipeline.test.ts`

**Gate:** 无 Mock/估算，真实服务端分页，左右等高，所有状态与可访问性齐全，1440/1680/1920 通过，Vitest/build 全绿。

### EE-13：单次执行的 Shadow 接入

**Files:**

- Create: `apps/api/app/application/execution_evidence_shadow.py`
- Create: `apps/api/app/application/legacy_capability_projector.py`
- Create: `apps/api/app/application/single_invocation_bridge.py`
- Modify: `apps/api/app/application/chat_service.py`
- Modify: `apps/api/app/application/container.py`
- Test: `apps/api/app/tests/test_execution_evidence_passive_shadow_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_single_invocation_v1.py`
- Test: `apps/api/app/tests/test_execution_evidence_shadow_failure_v1.py`
- Test: `apps/api/app/tests/test_chat_memory_compatibility.py`
- Test: `apps/api/app/tests/test_chat_api.py`

被动 Shadow 复用 legacy 结果；受控执行只用于冻结/Smoke/owner 验证并单次调用。禁止旧、新执行器同时查同一客户源。

**Gate:** 数据/记忆调用次数不增加，Shadow 异常不改旧答案，Citation/SSE/log 不变，Comparison 前端可见，不接生产库。

### EE-14：总验收与 Owner Gate

**Files:**

- Create: `scripts/smoke/execution_evidence_pilot_gate.py`
- Create: `tests/evaluation/test_execution_evidence_pilot_gate.py`
- Create: `docs/migration/execution_evidence_pilot_checklist.md`
- Create: `docs/reports/execution-evidence/14_owner_gate.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/migration/execution_plan.md`

验收顺序：DB -> RAG -> Analytics -> Single -> Composite -> Partial Failure -> Delta -> Isolation -> Trace -> Frontend -> Rollback。

通过后状态仅为：

```text
Execution → Evidence = gate_passed
FF_V2_EXECUTION_EVIDENCE_V1=false
ORCHESTRATION_RUNTIME=current
```

不得自动进入 Evidence → Analysis、LangGraph、客户试点或权威流量。

## 13. 量化总门禁

### 一致性

- DB 授权后 row identity 与 semantic field projection：100%。
- Analytics metric/value/unit/entity/period：100%。
- RAG source IDs/order：100%。
- Citation identity/order：100%。
- 数据访问次数无增加：100%。

### 数据控制

- 未授权 Evidence 入 Bundle：0。
- Grant/hash/expiry/row-field proof 漏放：0。
- 跨 actor/workspace/source/entity 混入：0。
- 普通 Trace/Comparison 敏感内容命中：0。
- Execution/Evidence 额外 memory read：0。
- 重复客户数据查询：0。

### Evidence

- 无 reason code 丢弃：0。
- 未注册 payload 被接受：0。
- conflict/unknown freshness 误 covered：0。
- Delta 超过一次或扩大范围：0。
- 相同 CallFingerprint 死循环：0。

### 性能

Evidence 处理本身 P95 增量目标：不超过 100ms 或 10%（取较宽者）。如真实数据证明阈值需调整，必须由 owner 审查，代码不能自动放宽。

### 前端

- 全部来自真实后端。
- 无 Mock fallback、无估算 Span。
- DB/RAG/Analytics/Composite 可筛选。
- 每个 mismatch、Evidence 拒收和 DAG 节点均可解释。
- 受限读取全量 Audit。

## 14. 每批统一验证与交付

每批至少运行：

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest <本批测试> -q
git diff --check
```

涉及 chat/Citation/SSE/前端时追加：

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest `
  apps/api/app/tests/test_chat_api.py `
  apps/api/app/tests/test_chat_memory_compatibility.py `
  apps/api/app/tests/test_retrieval_answer.py `
  apps/api/app/tests/test_trace_data_safety.py -q

pnpm --dir apps/web test
pnpm --dir apps/web build
```

EE-14 执行全量 backend、frontend 和 `tests/evaluation/`。

每批交付必须写明：

- 修改文件与合同版本；
- 测试命令和结果；
- 根 `.env` 当前值、依赖、重启要求和中文注释；
- 数据访问/存储范围；
- Trace/Comparison 状态；
- 已知限制；
- 回滚方法；
- 是否满足本批 Gate。

## 15. Owner 仍需在实施中确认的业务项

下列语义不能由代码、LangGraph 或 LLM代替 owner：

1. 各角色允许的 capability/source/entity/row/field 注册表。
2. 客户物理字段到业务 semantic field/metric/unit/granularity/aggregation 的映射。
3. 各 requirement 对 freshness unknown 的允许规则。
4. 数值冲突容差和权威来源优先级；默认只报告冲突，不自动裁决。
5. Restricted Replay 是否启用、部署位置和 TTL；默认 payload ephemeral。
6. `EXECUTION_EVIDENCE_MAX_PAYLOAD_BYTES` 的实际阈值。
7. EE-14 是否签署 gate passed；未批准前只能 Shadow。

## 16. 完成定义

本计划只有同时满足以下条件才算完成：

- 三个核心 v1 合同和 ADR 冻结；
- Execution/Evidence 不互相 import 具体实现；
- RAG/DB/Analytics 类型化 adapter 全部通过；
- Scope/provenance/freshness/dedup/conflict/coverage/delta 有确定性测试；
- Graph Trace 使用真实耗时且普通存储无敏感 payload；
- Comparison Store/API 和前端工作台使用真实数据；
- Shadow 不重复数据访问、不影响旧答案；
- 所有开关/参数按 `.env` 中文注释和四处镜像标准落地；
- EE-14 Gate 全绿并形成 owner 报告；
- `FF_V2_EXECUTION_EVIDENCE_V1` 仍为 false；
- 未安装 LangGraph、未接客户生产库、未提前实现 Evidence → Analysis。
