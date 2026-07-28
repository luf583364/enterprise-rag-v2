# Analysis Input v1

> Compatibility notice (2026-07-26): Evidence → Analysis Handoff v2 reuses
> `AnalysisInputV1`. The approved change is to Handoff authority and artifact
> lineage, not to this payload. See `analysis_handoff_v2.md`.

状态：Batch 1 contract implemented；Batch 2 Handoff 纯服务已实现；未接入权威聊天主链。

## 1. 目的

`AnalysisInputV1` 是普通数据从 Evidence 进入 Analysis 的唯一目标合同。
它把已经封口的 Evidence revision、授权进入 Analysis 的 Sufficiency
Decision、用户分析意图和本次预算绑定为一个不可变快照。

```text
GovernedEvidenceBundle v1
+ EvidenceSufficiencyDecision v1
+ AnalysisDirective v1
+ AnalysisBudget v1
-> AnalysisInput v1
```

该合同不执行检索、数据库查询、工具调用、Claim 生成或最终答案生成。

## 2. Schema

```text
AnalysisInputV1
  schema_version = analysis-input.v1
  analysis_input_id
  request_ref
  plan_ref
  scope_grant_ref
  runtime_ref
  evidence_bundle_ref
  evidence_bundle_hash
  sufficiency_decision_ref
  sufficiency_decision
  directive
  evidence
  handoff_mode = full | limited
  limitations[]
  budget
  handoff_at
```

所有 DTO 使用 `extra=forbid`、`frozen=True`。

## 3. AnalysisDirective v1

```text
analysis_kind =
  grounded_answer
  | comparison
  | document_analysis
  | descriptive_analysis
  | report

resolved_query
goal_refs[]
subject_refs[]
dimension_ids[]
requested_output_shapes[] = answer | table | chart | report
```

`comparison` 至少需要两个唯一 subject 和一个 dimension。合同不包含客户
名称、物理表、SQL、工具或 Provider。

## 4. AnalysisBudget v1

预算在进入 Analysis 前封口：

- `max_claims`
- `max_comparison_cells`
- `max_output_tokens`
- `max_duration_ms`

后续策略可以使用更少预算，不能扩大这些上限。

## 5. 强校验

输入必须同时满足：

1. `evidence_bundle_ref/hash` 与内嵌 Bundle 精确一致；
2. Sufficiency Decision 指向同一 Bundle revision/hash；
3. Decision ref/hash 与内嵌 Decision 精确一致；
4. Request、Plan、ScopeGrant、Runtime 与 Bundle 一致；
5. 只接收 `sufficient` 或 `stop_with_limitations`；
6. `full` 对应 `sufficient`，`limited` 对应
   `stop_with_limitations`；
7. limited 必须携带至少一个明确限制；
8. handoff 不能早于 Decision，也必须早于 Grant expiry；
9. comparison 的全部 subject 必须已由 Evidence requirement 明确声明；
10. limitations、subject、dimension、goal 和输出形状不得重复。

`delta_required` 必须回到受限补证闭环；`refused` 保持拒绝。两者不能被
Analysis 降级处理。

## 6. 数据控制

合同没有以下字段：

- SQL、DSN、凭据、物理表或数据库连接；
- 向量集合、Embedding Provider 或检索客户端；
- Tool/Executor/Adapter/LangGraph 实例；
- 任意未治理 metadata；
- unrestricted/restricted 原始客户数据；
- 第二份 Citation locator。

Evidence 的 `data_classification`、ScopeGrant、Runtime Data Profile、
provenance 和 policy proof 仍由内嵌 Bundle 约束。

## 7. Hash

`analysis_input_hash = canonical_sha256(AnalysisInputV1)`。

该 hash 可用于 Restricted Replay、Shadow 对比和后续 Snapshot lineage；
普通 Trace 只保存 ref/hash/count/reason，不保存 Evidence 正文。

`AnalysisInputV1` 内含完整 Evidence，因此它是请求生命周期内的领域载荷，
不是普通 LangGraph checkpoint 字段。未来图状态只保存
`analysis_input_ref`、Bundle/Decision ref 和 hash；Analysis 节点通过受治理的
请求级载荷解析器取得完整输入。禁止把该 DTO 的完整 JSON 写入普通 checkpoint、
Trace 或第二套会话记忆。

## 8. 当前运行状态

Batch 1 发布输入合同，Batch 2 已发布纯 Handoff 服务和框架中立状态投影。
以下事项尚未启用：

- Analysis strategy；
- ClaimVerifier v2；
- Analysis Shadow；
- Primary chat cutover；
- 新 SSE 或前端字段。

当前关闭和回滚行为等同于“新合同未被调用”，现有 Legacy 回答不变。
Handoff 结果和 LangGraph 映射规则见 `docs/api/analysis_handoff_v1.md`。
