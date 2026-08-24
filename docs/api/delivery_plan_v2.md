# Delivery Plan v2

状态：已按 Accepted 主 ADR 实现；当前仅用于后端受治理销售分析 Delivery，不代表已批准前端或导出 cutover。

## 目的

Delivery v2 消费 `AnalysisOutputEnvelopeV2`、`EvidenceCitationCatalogV2` 与既有 `DeliveryRequestV1`，只决定
确定性展示顺序和形式，不改变事实、数值、scope 或 Citation。权威实现：
`apps/api/app/domain/agent_run/delivery_v2.py`。

## Content Inventory

```text
DeliveryContentInventoryV2
  schema_version = delivery-content-inventory.v2
  verified_snapshot_ref: verified-analysis-snapshot.v3
  evidence_bundle_ref: governed-evidence-bundle.v2
  claim_ids[]
  data_view_ids[]
  comparison_matrix_ids[]
  calculation_ids[]
  limitation_ids[]
  evidence_ids[]
  citation_ids[]
```

Inventory 必须由 VAS、Analysis Output 和同一 Evidence Citation Catalog 推导；所有 ID 唯一。Delivery 只能
从 Inventory 中选择内容，不能补造或重新映射。

## Request 与 Plan

```text
DeliveryPlanRequestV2
  schema_version = delivery-plan-request.v2
  idempotency_key
  analysis_output: AnalysisOutputEnvelopeV2
  analysis_output_ref: AnalysisOutputRefV2
  delivery_request: DeliveryRequestV1
  citation_catalog: EvidenceCitationCatalogV2
  content_inventory: DeliveryContentInventoryV2

DeliveryPlanV2
  schema_version = delivery-plan.v2
  delivery_plan_id
  revision >= 1
  analysis_output_ref: AnalysisOutputRefV2
  analysis_output_hash: Sha256
  request_ref: RequestRef
  content_inventory: DeliveryContentInventoryV2
  surface / format / detail_level / locale / timezone
  sections[]: DeliverySectionSpecV1
  citation_ids[]
  artifact_policy: ArtifactPolicyV1
  created_at: AwareDateTime
  content_hash: Sha256
```

- Analysis Output ref、Request lineage、VAS、Bundle、Catalog 和 Inventory 必须逐值闭合。
- Delivery request 不能早于 Analysis output，且必须处于相同 ScopeGrant 有效期内。
- Sections 必须按唯一 order 排序；所有 binding 与 citation IDs 必须是 Inventory 的子集。
- Plan 的 Analysis output hash 必须等于 typed ref hash；Plan payload 使用 canonical SHA-256 自校验。

## Result 与状态投影

`DeliveryPlanResultV2` 使用 `delivery-plan-result.v2`，outcome 为 `planned`、`planned_degraded`、
`not_deliverable` 或 `refused`；只有前两者携带 `DeliveryPlanV2`。

`DeliveryStateProjectionV2` 使用 `delivery-state-projection.v2`，只保存 result/plan ref、section count、
reason codes 和确定性 next action，不保存完整 Delivery 内容。

## 未授权范围

V2 Plan 复用既有 section/block 语义，但没有改变当前 `answer_view` SSE 的 v1 wire contract。本合同也不批准
DA-8 的 HTML/PDF/XLSX/CSV 导出接线、持久化下载入口或 Report Snapshot 新版本。
