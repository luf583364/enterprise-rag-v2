# Analysis Candidates v1

状态：Batch 3 合同与确定性 Structural Strategy 已实现；尚未接入权威聊天主链。

## 1. 目的

Analysis Strategy 不直接产生“可信答案”，只产生等待验证的候选：

```text
AnalysisInputV1
-> AnalysisStrategyPort
-> AnalysisCandidateSetV1
```

Candidate Set 不能被 Delivery、报告或前端直接消费，必须先经过
`ClaimVerifierV2`。

## 2. Candidate Set

```text
AnalysisCandidateSetV1
  candidate_set_id
  analysis_input_ref/hash
  strategy_ref
  outcome
  claims[]
  comparison_matrices[]
  calculations[]
  budget_usage
  limitations[]
  reason_codes[]
```

Outcome：

- `ready`
- `ready_with_limitations`
- `budget_exceeded`
- `unsupported`

`budget_exceeded` 和 `unsupported` 禁止携带部分 Claim、Matrix 或 Calculation，
防止静默截断后继续生成看似完整的答案。

## 3. Candidate Claim

For the bounded document-inventory intent, `CandidateClaimV1.dimension_id` is an
optional approved topic label from `AnalysisDirective.dimension_ids`. Each
inventory Claim must cite one governed document identity and pass independent
semantic verification. An absent value is omitted on the wire to preserve the
legacy Candidate Claim hash. No source locator is copied into the Claim text.

候选验证模式：

- `exact_scalar`
- `exact_excerpt`
- `comparison_cell`
- `registered_calculation`
- `semantic_entailment`
- `premise_bound_interpretation`

Strategy 只能声明需要哪种验证，不能自行把 Candidate 标记为 Verified。

`premise_bound_interpretation` 不授予正文核验豁免。共同 Verifier 等全部前提
通过后，再独立核验解释/建议正文。其 Evidence 只能来自已验证前提；省略的
Evidence IDs 从前提的已验证支持解析。该模式的事实与数字同样必须有证据支撑。

## 4. Comparison Matrix

对比 Strategy 必须先构造完整：

```text
requested subject_refs × requested dimension_ids
```

Cell 状态：

| 状态 | 含义 |
|---|---|
| `supported` | 一个主体和维度有明确值及 Evidence |
| `missing` | 没有值 |
| `conflicted` | 同一主体和维度存在多个不同值 |
| `ambiguous_subject` | Evidence 同时绑定多个主体，无法证明值属于哪个主体 |

单个值绑定多个主体时，不得把该值复制到所有主体。Verifier 会把
`ambiguous_subject` 转换为带明确原因的 verified missing cell。

## 5. Budget

`AnalysisBudgetUsageV1` 同时记录 required 和 produced 数量。Candidate Set
校验实际 Claim/Cell 数量与 usage 一致。

超过 `AnalysisBudget.max_claims` 或 `max_comparison_cells` 时：

- outcome 为 `budget_exceeded`；
- produced 数量为零；
- 不返回部分结构；
- 后续状态投影返回 Analysis Input，而不是进入 Delivery。

`max_output_tokens` 属于后续 Delivery 预算；本合同不生成最终文本。

`AnalysisBudget.max_duration_ms` 是一次 Analysis 请求的统一墙钟预算，从协调器
接收请求时开始计算，并覆盖候选生成和全部 Claim 验证。语义验证器的每次调用
必须裁剪到该请求的剩余时间；预算耗尽后不得继续调用模型，也不得把未验证的
候选降级为旧式正文摘录交付。

## 6. LangGraph 边界

Candidate Set 包含业务 Claim 和 Matrix，因此是请求生命周期内载荷，不进入普通
checkpoint。普通图状态只保存 Candidate Set ArtifactRef/hash 和安全计数。

领域合同禁止导入 LangGraph、LangChain、FastAPI、SQLAlchemy、Application 或
Infrastructure。
