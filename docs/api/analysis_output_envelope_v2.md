# Analysis Output Envelope v2

状态：已按 Accepted 主 ADR 实现；当前是后端 Analysis → Delivery 合同，未直接暴露给真实聊天客户端。

## 目的

`AnalysisOutputEnvelopeV2` 把 `VerifiedAnalysisSnapshotV3` 投影为 Delivery 可消费的确定性输出，同时保留
完整 request、plan、ScopeGrant、runtime、Analysis Input、Evidence 与 limitation closure。权威实现：
`apps/api/app/domain/agent_run/analysis_output_v2.py`。

## 顶层 Schema

```text
AnalysisOutputEnvelopeV2
  schema_version = analysis-output-envelope.v2
  analysis_output_id
  revision >= 1
  request_ref: RequestRef
  plan_ref: PlanRef
  scope_grant_ref: ScopeGrantRef
  runtime_ref: RuntimeLineageRefV1
  analysis_input_ref: VersionedArtifactRefV1 | null
  verified_snapshot_ref: VersionedArtifactRefV1 | null
  verified_snapshot_hash: Sha256 | null
  verified_snapshot: VerifiedAnalysisSnapshotV3 | null
  outcome: deliverable | deliverable_with_limitations | not_ready | refused
  verified_data_views[]: VerifiedDataViewV2
  limitations[]: AnalysisLimitationV1
  reason_codes[]
  data_as_of: AwareDateTime | null
  produced_at: AwareDateTime
  content_hash: Sha256
```

## Verified Data View v2

`VerifiedDataViewV2` 使用 `verified-data-view.v2`，由 columns、矩形 rows 和 `VerifiedDataCellV2` 组成。
数值型 cell 必须是有限 Decimal，拒绝 float；integer、boolean、text/date/status 必须与 `value_type` 一致。

Cell 状态约束：

- `supported`：必须有值和 Evidence，不能有 reason code；
- `missing`：不得有值或 Evidence，必须有 reason code；
- `conflicted`：不得有值，至少两个 Evidence，必须有 reason code；
- `masked`：不得有值，必须有 reason code。

每列只能绑定一个 metric 或 dimension identity，typed label 必须使用 `metric.<id>` 或 `dimension.<id>`；
P0 月度销售视图必须使用批准的列集合、`time_series` kind 和固定 title key。

## Outcome 与内容闭包

- 只有 `deliverable` / `deliverable_with_limitations` 可以携带 Analysis Input、VAS ref/hash、内嵌 VAS 和 Data Views。
- VAS 必须是 `verified-analysis-snapshot.v3`，Analysis Input 必须是 `analysis-input.v2`。
- request、plan、ScopeGrant、runtime、`data_as_of` 与 limitation codes 必须同 VAS 逐值一致。
- Data View 列必须来自 field-policy logical fields 或 Directive 允许的 metric/dimension。
- supported cell 的值必须等于 Evidence observation、批准的 calculation 或完整 comparison matrix 结果。
- non-deliverable outcome 不得携带 Data Views；`deliverable` 不带 limitation，limited deliverable 必须带 limitation。
- `produced_at` 必须处于 ScopeGrant 有效期内；payload 使用 canonical SHA-256 自校验。

`AnalysisOutputProjectionV2` 只保存 ref、计数、outcome、reason codes 与确定性 next action，不保存完整 payload。

## 传输边界

当前 SSE 仍发送兼容文本和 `answer-view-model.v1`。本合同未修改事件 schema、shared types 或前端 parser；
任何真实 V2 传输都必须经过单独 owner gate 并同步更新五处 SSE 合同。
## 2026-10-20 已批准的可选解读扩展

`explanation?: AnalyticsExplanationV1`（`analytics-explanation.v1`）绑定本输出的
`verified_snapshot_hash`。未设置时不序列化该字段，保持旧 V2 哈希及读取兼容。
原精确事实、数据视图和限制不变。

`verified` 状态必须包含 `candidate.paragraphs[]` 与 `verification`。
每段含 `kind`（fact/interpretation/recommendation/limitation）、`text` 和 `fact_ids`。
facts 是本快照的确定性月度摘要与精确 Claim 文本去重投影，按顺序编号 f0…；
数字按该事实集编号为 n0…，正文用 `{{n0}}` 引用。展开时必须确认 token 属于该段引用事实。
Delivery 的 Summary 继续绑定快照原计算及 Evidence/Citation IDs，不从模型文本提取引用。
核验票据含候选规范哈希和与各段一一对应的严格布尔 supported，只有对应 true 的段落可交付。
增量：全部通过时 outcome=verified；部分通过时 outcome=partially_verified、reason_code=EXPLANATION_PARTIAL，
保留原候选及其完整核验票据，但只逐字交付 supported=true 的段落，并追加受控删减说明。
全部未通过仍为 degraded，不交付任何模型候选。Delivery 不得从 rejected 段落抽取正文或数字。
可选 reason_codes 与段数一一对应，仅包含受控核验原因；SUPPORTED 对应 true，其他原因对应 false。
空数组不序列化，保留此前票据哈希形状；日志仅记录阶段、结构错误类型或该原因码，不记录正文。
`degraded` 不保留候选正文，只保留受控原因：
EXPLANATION_TIMEOUT / EXPLANATION_UNAVAILABLE / EXPLANATION_UNVERIFIED / EXPLANATION_EGRESS_DENIED。
Analysis 输出总哈希覆盖该扩展。来源权限撤销、上下文变化和原证据完整性错误继续抛出，
仅解读出网拒绝关闭可选解读而保留已授权的本地结果。

详见 [月度解读 ADR](../decisions/2026-10-20-monthly-chat-explanation.md)；
共享类型为 `packages/shared-types/src/analyticsExplanation.ts`。
