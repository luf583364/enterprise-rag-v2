# Sales & Logistics Analytics V1 执行状态

状态日期：2026-08-25

当前结论：`Sales & Logistics Analytics V1 = COMPLETED`。

V1 已完成五项批准指标、月度趋势、两个完整自然月同口径比较，以及固定销售月报的普通 Chat 生成、`ReportSnapshotV3` 持久化、HTML 预览和 PDF/XLSX/CSV 下载。销售物流双源并列报告不再阻塞 V1，状态固定为 `DEFERRED_MULTI_SOURCE_CONTRACT`。

## CURRENT_PRIMARY

| 能力 | 状态 | 正式来源 |
|---|---|---|
| 销售订单数 | `CURRENT_PRIMARY` | `sales_lf_2024_2025` |
| 销售总额 | `CURRENT_PRIMARY` | `sales_lf_2024_2025` |
| 实际应付金额 | `CURRENT_PRIMARY` | `sales_lf_2024_2025` |
| 物流运单数 | `CURRENT_PRIMARY` | `logistics_lf_2024_2025` |
| 实际出库吨数 | `CURRENT_PRIMARY` | `logistics_lf_2024_2025` |
| 销售、物流月度趋势 | `CURRENT_PRIMARY` | 对应 LF 来源和批准月份维度 |
| 两个完整自然月同口径比较 | `CURRENT_PRIMARY` | 同来源、同指标、同状态桶；内部变化率 4 位，普通展示 2 位 |
| 固定销售月报 `sales_monthly_v1` | `CURRENT_PRIMARY` | 单一销售来源、三个既有单指标节点 |

普通页面只显示安全业务名称和限制说明，不显示内部 limitation code、Citation/Evidence ID、Trace、Artifact/Query hash、`metric_id`、`source_id` 或 Oracle 物理表。管理员 Trace 继续保留完整技术 lineage。

## 固定销售月报执行闭环

一个 `delivery.report_request` 依赖三个 `business.descriptive_analysis` Goal：销售订单数、销售总额和实际应付金额。执行继续遵守 `1 GovernedAnalyticsExecutionInputV2 = 1 metric = 1 QuerySpec`，由现有 `ExecutionPlan`/`PlanExecutor` 形成三个节点；三个节点共享同一 request、actor、ScopeGrant、RuntimeLineage、销售来源和报告期间。

三个节点分别生成现有单指标 Verified Analysis，再由同一请求的三个已发布基础快照冻结一个 `ReportSnapshotV3`。报告组装不重新查询 Oracle、不调用模型、不重新解析时间，也不把单个 Directive 或 ExecutionInput 扩成多指标合同。

## ReportSnapshotV3 持久化与下载

现有 `report_snapshots` 表仅增加两个 nullable 字段：

- `schema_version VARCHAR(64)`；
- `snapshot_payload_json JSON`。

旧记录两字段为 NULL 并继续按旧 `ReportSnapshot` 读取；V3 记录保存完整规范 payload，读取时重新验证 content hash。现有 ownership、下载权限、download audit、`report_export_artifacts` 和 HTML/PDF/XLSX/CSV renderer 继续复用；没有新增报告表、Artifact Store、Outbox、后台恢复或新报告平台。

## 真实验收

普通用户通过现有 session API 和 `/api/chat` 执行“生成2025年6月销售月报”，主链返回 `route=db / governed_lf_analytics` 和 `answer-view-model.v2`，并创建正式 V3 快照。

2025-06 冻结值与 Oracle 对账值一致：

| 指标 | 冻结值 |
|---|---:|
| 销售订单数 | 2,107 |
| 销售总额 | 1,133,068,677.50 |
| 实际应付金额 | 1,133,068,677.50 |

月报包含 2025-05 → 2025-06 同口径比较和销售月度趋势；金额不附加未批准币种。三个指标的普通展示变化分别为：订单数 `+38 / +1.84%`，销售总额和实际应付金额均为 `-106,639,499.50 / -8.60%`。

同一冻结快照完成真实用户交付：

| 交付 | 结果 |
|---|---|
| HTML 预览 | 200，可打开 |
| HTML 导出 | 200，可下载 |
| XLSX | 200，可下载 |
| CSV | 200，可下载 |
| PDF | 202 创建后 ready，200 可下载；真实 Chromium 渲染成功 |

四格式使用相同 snapshot content hash 和相同 render-input hash，期间、`data_as_of=2025-12-31T16:42:29+08:00`、指标值和 limitations 一致。导出文件扫描未发现内部 limitation code、Evidence/Citation ID、Trace/Query/Artifact hash、物理来源或 source/metric ID。

## Oracle 人工 SQL 对账

| 期间 | 销售订单数 | 销售总额 | 实际应付金额 | 物流运单数 | 实际出库吨数 |
|---|---:|---:|---:|---:|---:|
| 2024 全年 | 27,769 | 16,351,300,772.75 | 16,351,300,772.75 | 74,627 | 2,058,617.825 |
| 2025 全年 | 24,378 | 14,204,779,443.75 | 14,204,779,443.75 | 65,522 | 1,890,916.125 |
| 2025-06 | 2,107 | 1,133,068,677.50 | 1,133,068,677.50 | 5,667 | 164,209.05 |

正式 runtime 未回退 `OR_ORDER`、`EP_EXPRESSORDER` 或 SQLite validation snapshot。

## 冻结边界

- `sales_logistics_combined_report = DEFERRED_MULTI_SOURCE_CONTRACT`；V1 不修改多源 ScopeGrant、AuthorizedScopeService、ExecutionControlContext、RuntimeLineage、State、QuerySpec、ExecutionInput、Evidence、Runtime 或 Orchestrator。
- `fulfillment_rate = DISABLED_PENDING_SEMANTICS`。
- `logistics_cost = DISABLED_PENDING_SEMANTICS`。
- `sales_quantity = DISABLED_PENDING_SEMANTICS`。
- `customer_product_analysis = V2_BACKLOG`。
- 产品/牌号销量、产品销售额、未履约量、销售配送差异、贡献度、TopN、价量分解和因果说明均未进入 V1。

本状态不授权继续进入任何 V2 能力开发。
