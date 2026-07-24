# Evidence Admission v1

状态：EE-07 已实现；当前只作为非权威 Evidence 领域能力存在，尚未切换正式回答主链。

## 主流程

```text
EvidenceProcessingResult v1
  -> ProvenanceAssessment v1
  -> FreshnessAssessment v1
  -> EvidenceAdmissionDecision v1 + payload-free Audit
  -> GovernedEvidenceItem v1（仅 accepted / accepted_with_limitation）
```

EE-07 是“接收门”，不是去重器、覆盖率计算器或充分性判断器。它为每个 `EvidenceCandidate` 生成且只生成一个 decision 和一个 Audit；EE-08 才处理 dedup、conflict、coverage 与 Bundle revision，EE-09 才处理 sufficiency 和 Delta replan。

`EvidenceProcessingResult v1` 除 Batch 引用外，必须保留 request、plan、ScopeGrant 和 runtime 引用。即使 Batch 只有 empty/failed/denied 调用而没有候选项，调用身份和治理上下文也不会因标准化结果为空而丢失。

## Provenance 接收规则

`EvidenceProvenancePolicy` 按 candidate kind 显式配置允许的 `SourceKind`，并声明是否必须有 snapshot 或 index version。默认合同映射为：

| Candidate | 允许来源 | 版本要求 |
|---|---|---|
| `business_record` | governed database/API | snapshot |
| `metric_observation` | analytics snapshot、governed database/API | snapshot |
| `document_support` | knowledge document/vector index | index version |
| `context_reference` | context packet | snapshot |

每条 provenance 的 release、runtime data profile ID/version、来源类型、版本字段和 `retrieved_at` 都要验证。错版本、错 profile、错来源、缺版本或超出允许时钟偏移的未来检索时间均拒绝。Assessment 只记录安全 source ref/hash 和 reason code，不包含 SQL、连接、游标、文档全文或客户原始行。

## Freshness 接收规则

Freshness 使用 candidate-kind-specific rule，不使用一个数据库 cutoff 处理所有来源：

- `known`：如果配置了 `max_age_seconds`，按显式阈值判断；未配置阈值就不擅自发明客户时效语义。未来 `data_as_of` 超出时钟偏移直接拒绝。
- `unknown`：业务记录和指标默认拒绝，不能用当前时间或零值冒充；合法文档摘录默认 `accepted_with_limitation`，必须携带 `FRESHNESS_UNKNOWN_NOT_COVERED`，因此后续不能当成已覆盖。
- `not_applicable`：只有规则显式允许时接收；默认仅 Context Reference 允许。

`FreshnessAssessment` 不含 coverage 字段。unknown 文档能够继续参与后续证据判断，但本阶段不声明 requirement 已覆盖。

## 数据分类与授权

Admission Policy 必须绑定 `required_policy_snapshot_version` 和最大允许数据分类：

- 最大分类只能是 `internal` 或 `confidential`；
- 超过上限的候选拒绝并产生 Audit；
- `restricted` 内联候选始终以 `RESTRICTED_EVIDENCE_REQUIRES_RESTRICTED_PATH` 拒绝，不能通过普通 Evidence DTO 进入下游；
- ScopeGrant 在 admission 时已经过期，或 runtime policy snapshot 与 Admission Policy 不一致时拒绝。

这不是新的授权旁路。Execution 的 ScopeGrant/PolicyProof 仍是数据访问前的权威控制；EE-07 只验证已经进入候选层的数据是否允许进入普通 Evidence 下游。

## Decision 与 Audit

Decision 结果为 `accepted`、`accepted_with_limitation` 或 `rejected`。每个 decision 绑定 candidate hash、policy hash、Provenance/Freshness assessment hash 和 `audit_ref`。

Audit 记录 request/trace/actor/workspace、Batch、Tool Call、Node、Grant、PolicyProof hash、release/data profile、分类、结果和安全 reason code；不记录 candidate content、业务字段值、SQL、文档全文或完整 ScopeGrant。

empty/failed/denied 等没有候选内容的执行结果不会伪造成 Evidence decision，它们的 Tool Call 引用分别保留在 `empty_tool_call_ids` 和 `non_candidate_tool_call_ids`，执行状态及其安全错误仍由 Execution Trace/Audit 负责。

## 数据流与回滚

本批未连接客户生产库、未安装 LangGraph、未新增记忆读取，也未启用第二条执行链。`EvidenceAdmissionGate` 是纯领域对象，只消费 EE-06 合同并返回不可变结果。

本批没有新增 `.env` 开关：权威主链没有接入该 Gate，新增开关只会形成“配置存在但不控制运行行为”的伪开关。正式 rollout 仍在 EE-11 同步 `FeatureFlags`、`.env`、`.env.example` 和两份 YAML，并覆盖启用、关闭与回滚测试。
