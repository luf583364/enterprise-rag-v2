# Analysis Verification v3

状态：已实现的后端 Analysis 内部合同；它不查询数据，也不直接进入 SSE。

## 目的

`AnalysisVerificationResultV3` 是 `AnalysisInputV2` 与 `AnalysisCandidateSetV2` 之间唯一的确定性事实验证
结果。其实现位于 `apps/api/app/domain/agent_run/analysis_verification_v3.py`，并由
`VerifiedAnalysisSnapshotV3` 通过版本化引用消费。

## Schema

```text
AnalysisVerificationResultV3
  schema_version = analysis-verification-result.v3
  verification_result_id
  revision >= 1
  analysis_input_ref: VersionedArtifactRefV1
  candidate_set_ref: VersionedArtifactRefV1
  outcome:
    verified
    | verified_with_limitations
    | budget_exceeded
    | refused
  verified_claims[]: VerifiedClaimV2
  rejected_claims[]: ClaimRejectionV2
  evidence_refs[]: EvidenceReferenceV2
  limitations[]
  reason_codes[]
  data_as_of: AwareDateTime | null
```

`to_ref()` 使用完整合同的 canonical SHA-256 作为 artifact hash。

## 验证规则

- Analysis Input ref/hash 与 Candidate Set 声明必须完全一致，且 strategy ref 必须是批准的结构化策略。
- verified/rejected Claim IDs、Evidence IDs、limitations 和 reason codes 各自唯一；verified 与 rejected 不相交。
- Verified Claim 的每个 Evidence reference 必须与顶层声明逐值一致。
- `verified`、`verified_with_limitations` 必须有 Verified Claims 和唯一已知 `data_as_of`。
- `verified` 不得携带 limitation；`verified_with_limitations` 必须携带 limitation。
- Candidate facts 必须与 Evidence 中 present observations 一一对应，成员 hash、metric version、Decimal 值、
  unit status、期间、时区、维度坐标、subject scope 和 requirement coverage 必须逐值一致。
- Claim 文本只允许由确定性 `analytics_fact_text` 生成；float、伪造 Evidence、缺失 observation closure 或
  超出 Analysis budget 均不得验证通过。
- 无法从 Evidence result freshness 解析唯一 `data_as_of` 时返回 `refused`，不能猜测水位。

## 运行边界

这是 Analysis 层内部 artifact，不是新的执行器、查询入口、Citation mapper 或前端 DTO。它不改变现有
`analysis_verification_v2.md` 所描述的兼容合同，也不授权真实聊天切换。
