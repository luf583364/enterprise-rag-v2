# Answer View Model v2

状态：已按 Accepted 主 ADR 实现的后端 Delivery artifact。`answer_view` SSE 和会话历史均支持 v1/v2 视图。

## 目的

`AnswerViewModelV2` 从一个 `DeliveryPlanV2` 确定性投影展示 blocks，保留 Decimal 值、Analysis 内容绑定和
Evidence-owned Citation identity。它不能新增事实、计算、Evidence 或自由叙事。权威实现：
`apps/api/app/domain/agent_run/answer_view_model_v2.py`。

## Schema

```text
AnswerViewModelV2
  schema_version = answer-view-model.v2
  view_model_id
  revision >= 1
  delivery_plan_ref: DeliveryPlanRefV2
  request_id
  trace_id
  status: ready | partial | refused | failed
  locale
  timezone
  data_as_of: AwareDateTime | null
  blocks[]: AnswerBlockV2
  citations[]: EvidenceSafeCitationV2
  artifacts[]: ArtifactDescriptorV1
  capabilities[]: DeliveryCapabilityV1
  reason_codes[]
  created_at: AwareDateTime
  content_hash: Sha256
```

兼容 rollout 期间 `request_id` 必须等于 `trace_id`。`delivery_plan_ref` 必须指向 `delivery-plan.v2`。

## Decimal-safe blocks

V2 复用 v1 的 summary、key findings、limitations、citations、artifact、actions 与 refusal blocks，只版本化
含受治理值的结构：

- `MetricItemV2`：增加 `value_type`，数值使用有限 Decimal，拒绝 float；
- `DataTableCellV2` / `DataTableRowV2` / `DataTableBlockV2`：每个 cell 保留明确 `value_type`；
- `ChartSeriesV2` / `ChartBlockV2`：series values 保留同一受治理类型。

## 内容闭包

- Blocks 必须与 Delivery sections 一一对应，保持 section ID、kind、order 和 binding。
- 所有 block Citation 必须来自同一个 `EvidenceCitationCatalogV2`，并解析到 block 已绑定的 Evidence。
- Finding Claim、Data View、Calculation、Matrix、Limitation 和 Artifact refs 必须存在于 Plan Inventory。
- 表格值、图表值、metric 值与文本只能来自 Analysis Output、VAS、Catalog 或受控模板。
- blocks、citations、artifacts、capabilities 与 reason codes 的标识必须唯一；blocks 按唯一 order 排序。
- refused 状态必须恰有一个 refusal block，其他状态不得携带 refusal block。
- `created_at` 不得早于 Delivery Plan 或 Analysis Output；payload 使用 canonical SHA-256 自校验。

## SSE 兼容边界

当前 `apps/api/app/schemas/events.py`、shared types 与前端 parser 已接受版本化的
V1/V2 `answer_view`，两者依 schema_version 区分。事件字段变更仍需遵守五处同步规则。

2026-10-20 月度聊天解读复用既有 `summary` block 和 `answer_delta`，不增加字段或事件。
受控月度说明必须与同一已验证快照的精确文字投影一致，并完整绑定所使用的 Calculation、
Evidence 和 Citation IDs；不允许任意追加模型归因。文字先分段交付，最终视图保留同一说明，
见 [实施边界](../decisions/2026-10-20-monthly-chat-explanation.md)。
