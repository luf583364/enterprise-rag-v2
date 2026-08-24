# Report Snapshot v2

状态：已按 Accepted 主 ADR 实现的后端不可变快照；当前未接 DA-8 四格式导出或真实下载入口。

## 目的

`ReportSnapshotV2` 冻结一个已经受治理的 `AnswerViewModelV2` 及其完整 Analysis、Evidence、Directive 和
runtime lineage。它只封存内容，不检索、不查询、不重新计算，也不从正文猜测报告元数据。权威实现：
`apps/api/app/domain/reporting/snapshot_v2.py`。

## Schema

```text
ReportSnapshotV2
  schema_version = report-snapshot.v2
  report_snapshot_id
  revision >= 1
  answer_view_ref: AnswerViewRefV2
  analysis_output_ref: AnalysisOutputRefV2
  analysis_input_ref: VersionedArtifactRefV1
  verified_analysis_snapshot_ref: VersionedArtifactRefV1
  citation_catalog_ref: VersionedArtifactRefV1
  analysis_directive_ref: AnalysisDirectiveRefV2
  request_ref: RequestRef
  runtime_ref: RuntimeLineageRefV1
  data_profile_refs[]: VersionedArtifactRefV1
  source_binding_versions[]
  metric_registry_version
  data_as_of: AwareDateTime
  answer_view: AnswerViewModelV2
  frozen_at: AwareDateTime
  content_hash: Sha256
```

## Freeze closure

- Answer View 必须是 `answer-view-model.v2`，且 ref/hash 与内嵌内容一致。
- Analysis Output 必须是 v2；VAS 必须是 `verified-analysis-snapshot.v3`；Analysis Input 必须是 v2；
  Citation Catalog 必须是 `evidence-citation-catalog.v2`。
- Answer View、Delivery Plan、Analysis Output、VAS、Citation Catalog 与 Directive 的 refs 和内嵌内容必须
  形成同一 request、plan、ScopeGrant、runtime、Bundle 与 Directive closure。
- `data_as_of` 必须与 Answer View、Analysis Output 和 VAS 完全一致且带时区。
- DataProfile refs、source binding versions 与 `RuntimeLineageRefV1` 完全一致；metric registry version 来自
  同一 Directive。
- 只允许冻结 `ready` 或 `partial` Answer View；`frozen_at` 不得早于 Answer View 创建时间。
- Freeze 会用同一 Plan、Output、VAS 与 Catalog 重建 Answer View 并逐值比较；Citation 必须仍是 catalog-safe。
- payload 使用 canonical SHA-256 自校验，`to_ref()` 返回包含 schema、revision 与 hash 的版本化引用。

## 当前限制

V2 尚未包含 DA-8 提案中的规范 reporting period、creator provenance 或 render contract。不得从
`data_as_of`、`frozen_at`、Answer View 文本或调用者显示名推断这些字段，也不得把 V2 静默降级给 V1
renderer/parser。HTML、PDF、XLSX、CSV 导出、持久化下载与任何 Report Snapshot 后续版本都需要 owner
另行接受对应 ADR 后实施。

当前 `answer_view` SSE 仍是 v1；冻结 V2 artifact 不等于真实聊天、SSE 或导出 cutover。
