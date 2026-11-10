# Verified Analysis Snapshot v2

状态：Batch 1 contract implemented；Batch 3 Strategy、Verifier 与 Builder
已实现；Shadow 与 Primary cutover 尚未实施。

## 1. 目的

`VerifiedAnalysisSnapshotV2` 是未来 Analysis 层的不可变封口输出，也是
Delivery 层唯一允许消费的目标对象。

它不保存自由生成的“最终答案真相”，而保存已经绑定 Evidence 的 Claims、
calculations、comparison matrices 和 limitations。Answer/Table/Chart/Report
只是该 Snapshot 的渲染结果。

使用 v2 是因为现有 `VerifiedAnalysisSnapshot` 已使用 `vas-v1` 且依赖旧
`EvidenceBundle`；本合同不静默改变旧语义。

## 2. Schema

```text
VerifiedAnalysisSnapshotV2
  schema_version = verified-analysis-snapshot.v2
  verified_snapshot_id
  request_ref
  plan_ref
  evidence_bundle_ref
  sufficiency_decision_ref
  directive_id
  verified_claims[]
  rejected_claims[]
  comparison_matrices[]
  calculations[]
  evidence_refs[]
  limitations[]
  data_as_of
  content_hash
```

`content_hash` 是除 schema/version/hash 外完整 Snapshot payload 的
`canonical_sha256`。构造时计算，反序列化时重新验证。

## 3. Claim 类型

`VerifiedClaimV2.statement_kind`：

- `fact`
- `calculation`
- `comparison`
- `inference`
- `recommendation`

每个 Verified Claim 至少引用一个 `EvidenceReferenceV2`。Calculation Claim
还必须引用一个 `CalculationLineageV2`；Comparison Claim 必须引用 Matrix；
Inference/Recommendation 必须引用已验证 premise。非对应类型不得伪带引用。
前提引用闭合只是必要条件，不能替代正文的独立核验；解释中新加入的事实与关键
数字仍须得到 Evidence 支持。附件新 Delivery 不再接受仅具有旧
`ANALYSIS_INTERPRETATION_PREMISES_VERIFIED` 标记的解释，须重新核验生成；已持久化
的历史 AnswerView 仍按原有展示合同读取，不据此追加或改写事实。

`VerifiedClaimV2.dimension_id` is optional and carries an already approved
document-inventory topic from the Directive through verification to Delivery.
When absent it is omitted from serialization, preserving historical Claim and
Snapshot hashes. Delivery may group verified inventory Claims by this ID; it
must resolve document title, version and locator from the same Citation catalog
and server-side lineage, not from Analysis text.

`EvidenceReferenceV2` 只包含：

- evidence ID；
- Evidence hash；
- requirement ID。

页码、表格、行号、文件名等 Citation locator 不复制进 Analysis；Delivery
以后根据 Evidence ID 从同一 Evidence Bundle 解析，保持 Citation 单一来源。

## 4. Comparison Matrix v2

矩阵必须覆盖完整笛卡尔积：

```text
subject_refs × dimension_ids
```

每个 Cell 的状态：

| 状态 | 约束 |
|---|---|
| `supported` | 必须有值和至少一个 Evidence ID |
| `missing` | 不得伪造值，必须有 reason code |
| `conflicted` | 不得给确定值，至少两个 Evidence ID，并有 reason code |

任何对象或维度都不能因为缺失而被省略。这是防止“只输出第一个型号”的合同
级约束，不依赖具体型号或行业。

## 5. Calculation Lineage v2

```text
calculation_id
formula_id
input_evidence_ids[]
result
unit
```

输入 Evidence ID 必须唯一并在 Snapshot 顶层声明。`formula_id` 是受控公式
标识，不是 SQL、脚本或任意可执行表达式。

## 6. Snapshot closure

Snapshot 构造必须验证：

1. Evidence refs 唯一；
2. verified/rejected Claim ID 唯一且互斥；
3. calculation 和 matrix ID 唯一；
4. 所有 Claim Evidence refs 在顶层声明且 hash 完全一致；
5. 所有 calculation 输入 Evidence 在顶层声明；
6. 所有 comparison cell Evidence 在顶层声明；
7. Calculation Claim 引用的 lineage 存在；
8. 至少存在一个 Verified Claim 或 Comparison Matrix；
9. limitations 唯一；
10. 已知 `data_as_of` 是带时区时间；未知时保持 null 并携带
    `ANALYSIS_DATA_AS_OF_UNKNOWN`；
11. `content_hash` 与 payload 重算结果一致。
12. premise 引用存在且图无环；
13. Comparison Claim 引用已声明 Matrix。

任一引用不闭合时拒绝 Snapshot，不能删除引用后继续生成。

## 7. Facts、推论和建议

- `fact`：Evidence 直接支持；
- `calculation`：Evidence 输入和受控公式可复算；
- `comparison`：来自完整 Comparison Matrix；
- `inference`：必须明确标记，不得伪装为原文事实；
- `recommendation`：必须区分证据依据与管理建议。

具体 ClaimBuilder/Verifier 规则属于后续批次。本合同只冻结必要边界，不在
Batch 1 发明客户业务语义。

## 8. Delivery 与兼容

Batch 1 不修改：

- `AnswerService`；
- `ChatService`；
- `CitationItem`；
- SSE events/shared types；
- 报告渲染器；
- 前端。

后续 Delivery 只能从 Verified Snapshot 和其 Evidence refs 构造现有输出。
在 owner 批准 Primary 前，旧 `vas-v1` 与 Legacy 答案路径继续保留。

## 可选拒绝摘要兼容补充（2026-11-02）

`ClaimRejectionV2` 可携带 `unsupported_summary`。该字段保存同次核验回包预算内的完整缺口诊断，要求非空字符串。Snapshot 将诊断保存在拒绝元数据中。Analysis 只把 `ATTACHMENT_SEMANTIC_NOT_ENTAILED` 的合法诊断交给原候选修订路径。

None 字段在所有序列化模式中省略，旧缺省对象的 canonical JSON/hash 保持不变；有值时摘要属于该新拒绝记录并纳入其正常 hash。共享此值对象的 V3 verification/snapshot 同样保持无值兼容；不修改 V3 的确定性完整性准入。前端、SSE、Evidence/Citation 身份和交付 DTO 不变。
