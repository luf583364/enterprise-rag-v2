# Report Snapshot v3

状态：已实现本批批准的纯冻结与投影闭环；未接入持久化、Chat、SSE、下载 API 或外部发送。

## 目的

`ReportSnapshotV3` 在现有 `ReportSnapshotV2` 完整 Artifact 闭包之上，显式冻结固定报告所需的审计事实。它不查询数据源、不重新计算指标、不创建 Evidence/Citation，也不从正文、`data_as_of` 或冻结时间猜测报告期间和创建者角色。

## 固定报告类型

- `fixed_sales_monthly`
  - 必须精确包含：`sales_order_count`、`sales_amount_total`、`sales_actual_payable_total`。
  - 报告期间必须是一个完整自然月。
- `fixed_sales_logistics_parallel`
  - 必须精确包含上述三个销售指标以及 `shipment_count`、`delivery_quantity_total`。
  - 不允许物流成本、履约率、未履约量、销售配送差异或其他任意指标。

## 冻结字段

```text
ReportSnapshotV3
  schema_version = report-snapshot.v3
  report_snapshot_id
  revision
  report_kind
  reporting_period
    period_type = month
    period_start / period_end
    timezone / period_label
    source_refs[] -> AnalysisDirectiveV2
  creator_provenance
    actor_ref
    role_id / role_version
    authorization_ref -> active ScopeGrantRef
    created_at
  base_snapshot_refs[] -> ReportSnapshotV2
  verified_analysis_snapshot_refs[] -> VerifiedAnalysisSnapshotV3
  metric_definition_versions[]
  dimension_definition_versions[]
  data_profile_refs[]
  data_as_of
  limitations[]
  base_snapshots[]
  frozen_at
  content_hash
```

`freeze()` 从一组严格对齐的 `AnalysisOutputEnvelopeV2`、`VerifiedAnalysisSnapshotV3`、`AnalysisDirectiveV2` 和 `ReportSnapshotV2` 自动取得版本、`data_as_of`、limitations 与上游引用。多基底必须共享 request、actor、授权、完整月份以及 release/capability/policy provenance；Metric/Dimension union 必须精确等于固定报告集合。所有 ref/hash/period/provenance 不一致均 fail closed。

销售单域保留源端精确 `data_as_of`。销售物流并列报告按报告时区比较各源本地日期；日期必须相同，V3 顶层统一冻结为该日 `00:00:00`，各 `base_snapshots[]` 继续保留源端原始精确时间。

## 单次投影与四格式

`ReportSnapshotV3RenderModelBuilder` 只把已冻结的 Answer View block 和 provenance 投影为现有 `ReportRenderModel`：

- KPI 保留精确原始值和已有格式化值；
- 表格保留冻结单元格值，不补齐明细；
- 图表只使用冻结 category/series；现有 renderer 不支持的 `stacked_bar`/`donut` 只做显式展示降级，不改变数据；
- limitations 完整复制；
- creator role、期间和业务安全版本进入普通报告 header/lineage；完整 DataProfile/VerifiedAnalysis refs、hash、Citation/Evidence ID 只保留在 V3 合同和管理员 Trace，不进入普通四格式；
- 不生成新的事实、Evidence 或 Citation。

`ReportSnapshotV3ExportService.render_all()` 对每个 V3 snapshot 只构建一次 `ReportRenderModel`，随后复用现有：

- `HtmlReportRenderer`；
- PDF renderer（只消费同一 HTML）；
- `XlsxReportRenderer`；
- `render_business_csv`。

四个结果携带相同的 `snapshot_content_hash` 与 `render_input_hash`。

这些哈希仅作为服务内部返回对象的完整性证明，不写入普通用户取得的 HTML/PDF/XLSX/CSV 正文。V3 普通导出调用现有渲染器的安全模式：不展示报告/查询/指标内部 ID、快照与渲染哈希、Trace/Release ID、Evidence/Citation ID 或指标定义版本；只展示业务名称、统计期间、数据来源、`data_as_of`、创建者角色和友好限制说明。既有渲染器默认模式保持兼容，完整技术 lineage 继续只供管理员 Trace 使用。

## 当前停止边界

本批没有新增数据库表、Alembic migration、Artifact Store、Outbox、后台恢复、外部发送、Runtime、Orchestrator、AgentRunState、Evidence 或 Citation 合同。当前工作树的报告持久化模型无法在不新增 migration 的情况下原生存储 V3；因此本批只提供 Pydantic JSON 可序列化的纯闭环，不宣称正式持久化或下载切流已经完成。
