# Verified Analysis Snapshot v3

状态：已按 Accepted 主 ADR 实现；是 V2 分析切片的后端可验证快照，尚未成为真实 SSE payload。

## 目的

`VerifiedAnalysisSnapshotV3` 冻结 Analysis 的已验证事实、拒绝项、比较、计算、Evidence 引用和限制，
并闭合 `AnalysisInputV2`、请求、计划、授权、运行时、Directive、Bundle、Decision 与 verification result。
权威实现：`apps/api/app/domain/agent_run/claims_v3.py`。

## Schema

```text
VerifiedAnalysisSnapshotV3
  schema_version = verified-analysis-snapshot.v3
  verified_snapshot_id
  revision >= 1
  request_ref: RequestRef
  plan_ref: PlanRef
  scope_grant_ref: ScopeGrantRef
  runtime_lineage_ref: RuntimeLineageRefV1
  analysis_input_ref: VersionedArtifactRefV1
  analysis_input: AnalysisInputV2
  candidate_set: AnalysisCandidateSetV2
  verification_result_ref: VersionedArtifactRefV1
  evidence_bundle_ref: VersionedArtifactRefV1
  sufficiency_decision_ref: VersionedArtifactRefV1
  analysis_directive_ref: VersionedArtifactRefV1
  verified_claims[]: VerifiedClaimV2
  rejected_claims[]: ClaimRejectionV2
  comparison_matrices[]: ComparisonMatrixV3
  calculations[]: CalculationLineageV3
  evidence_refs[]: EvidenceReferenceV2
  limitations[]
  data_as_of: AwareDateTime | null
  content_hash: Sha256
```

## Decimal-safe V3 值对象

- `CalculationLineageV3` 使用 `result_decimal: Decimal`，拒绝 float、NaN 和 Infinity，并保留唯一
  `input_evidence_ids`、`formula_id` 与可选 unit。
- `ComparisonCellV3` 使用 `value_decimal: Decimal | null`。supported 必须有值和 Evidence；missing 不得有值；
  conflicted 至少有两个 Evidence 且不得给出确定值。
- `ComparisonMatrixV3` 必须完整覆盖 `subject_refs × dimension_ids`，不得省略或重复 cell。

## Snapshot closure

- `analysis_input_ref` 必须指向内嵌 `analysis-input.v2`；request、plan、ScopeGrant、runtime lineage 全部一致。
- Candidate Set、verification result、Evidence Bundle、Sufficiency Decision 和 Directive refs 必须闭合。
- Verified/Rejected Claim、Evidence、Calculation、Matrix 和 limitation IDs 必须唯一且引用可解析。
- Claim 只能引用已声明 Evidence；Calculation 和 comparison cell 也只能消费顶层声明的 Evidence。
- verification result 的 claims、rejections、Evidence、limitations 与 `data_as_of` 必须与快照逐值一致。
- `content_hash` 对除 schema/hash 外的完整 payload 计算 canonical SHA-256，并在反序列化时复验。

## 运行与 Delivery 边界

Delivery 只能选择该快照已经批准的内容，不得新建事实、计算或 Citation。当前前端和 SSE 仍消费 v1
Answer View；本合同仅在后端 artifact 主链内生效，不代表 owner 已批准真实流量 cutover。
