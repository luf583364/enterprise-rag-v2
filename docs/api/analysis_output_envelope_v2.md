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
