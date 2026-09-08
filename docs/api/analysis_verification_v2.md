# Analysis Verification v2

状态：deterministic verifier、Snapshot Builder 与状态投影已实现，并被附件主链复用；
其他能力接入状态以 operating guide 为准。2026-09-05 修复解释核验与部分失败传播。

## 1. 主流程

```text
AnalysisInputV1
+ AnalysisCandidateSetV1
-> ClaimVerifierV2
-> AnalysisVerificationResultV2
-> VerifiedSnapshotBuilderV2
-> VerifiedAnalysisSnapshotV2
```

## 2. 验证规则

Verifier 重新读取封存 `GovernedEvidenceBundle`，不能信任 Strategy 声明。

它校验：

1. Candidate Set 的 Analysis Input ref/hash；
2. Evidence ID、hash 和 requirement；
3. subject、entity、period 和 data_as_of scope；
4. 标量值和单位；
5. Comparison Matrix 完整网格；
6. supported/missing/conflicted/ambiguous 状态；
7. Calculation verifier 决策；
8. Semantic verifier 决策；
9. Interpretation premise 闭包及解释正文的独立语义核验；
10. 所有输出引用闭合。

`premise_bound_interpretation` 的全部前提须先 verified；这只决定是否允许开始
核验，不能直接证明新文本。解释所绑定 Evidence 不得超出已验证前提的支持集合，
并必须再次调用既有 `SemanticEntailmentVerifierPort` 核验其中每项事实和关键数字。
合理推断和建议不要求逐字引用，但须由证据支持，不能虚构金额、期限、义务或保证。
两种语义模式共用前提调度和剩余 deadline，不重新分配或扩大模型调用预算。

没有 Semantic Verifier 时，`semantic_entailment` 和 `premise_bound_interpretation` Candidate 使用
`ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE` 拒绝，不能依靠字符串相似度或模型
自证通过。

没有 Calculation Verifier 时，registered calculation 同样 fail closed。

## 3. Verification Result

Outcome：

- `verified`
- `verified_with_limitations`
- `budget_exceeded`
- `refused`

只有前两个 outcome 可以携带 verified output。后两个 outcome 禁止携带部分
Verified Claim 或 Matrix。

Result 自身验证所有 Evidence、Matrix、Calculation 和 premise 引用，Snapshot
Builder 不接收开放引用。

核验服务异常、空/非法响应及预算耗尽不等同于已完成的“不支持”判断。存在仍可
交付的已验证内容时，Verification 保留具体安全原因码，并向 Snapshot 传播
`ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE` 实质限制。真正不被证据支持的候选
保留 `ANALYSIS_CANDIDATE_CLAIMS_REJECTED`；这些内容剔除限制不能被 Delivery 隐藏。
没有可验证输出时仍拒绝交付。Delivery 按内容损失输出 `partial`，仅缺少业务
时效元数据不自动等同于部分内容失败。

## 4. data_as_of

`data_as_of` 只来自实际 Evidence freshness。不得使用检索时间、Bundle 构建时间
或当前系统时间冒充业务数据时间。

当所有已使用 Evidence 都没有已知 `data_as_of` 时：

- 值保持 `null`；
- 必须携带 `ANALYSIS_DATA_AS_OF_UNKNOWN`；
- outcome 必须是 `verified_with_limitations`。

## 5. Snapshot Build

Snapshot Builder 只读取 Analysis Input 和 Verification Result：

- verified → built；
- verified_with_limitations → built；
- budget_exceeded → not_ready；
- refused → refused。

构建过程不读取数据库、向量库、工具、旧 EvidenceBundle 或任意 `dict`
projection。

## 6. Checkpoint-safe Projection

`AnalysisStateProjectionV1` 只包含：

- Analysis Input ref；
- Candidate Set ref；
- Verification Result ref；
- 可选 Snapshot ref；
- outcome/next action；
- Claim、Matrix、limitation 计数；
-安全 reason codes。

它不包含 Evidence、Claim 正文、业务值、完整 Matrix、Prompt 或 Provider 响应。
未来 LangGraph reducer 只消费该投影。
