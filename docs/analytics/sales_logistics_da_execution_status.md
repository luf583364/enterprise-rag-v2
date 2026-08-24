# 销售物流分析 DA-0～DA-9 当前执行状态

状态日期：2026-08-24

代码基线：`0a58194`（`codex/da2-sales-logistics-contracts`）

用途：记录附件执行计划的当前完成证据、真实运行状态和人工门禁。本文是 DA-0
基线矩阵的增量状态页，不替代业务口径、五层 ADR、API 合同或最终 DA-9 测试报告。

## 判定规则

- `COMPLETE`：该 DA 的附件要求已有当前文件、提交和定向验证证据。
- `PARTIAL`：已有可复用合同或实现，但尚不能满足该 DA 的完整业务能力与运行验收。
- `OWNER_GATE`：下一步会改变业务语义、跨层版本或真实切流，必须由 Owner 明确接受。
- `NOT_STARTED`：按附件顺序尚未进入，不得用窄测试或代码符号存在代替完成。

本地 feature flag 为 `true`、类或 DTO 已存在、单层测试通过，都不能单独证明 Primary
可用。Primary 必须由真实 Chat/Container 入口运行同一条五层链，并保留精确授权、数据
画像、SourceBinding、质量门、Evidence、Analysis 和 Delivery 闭包。

## 当前状态矩阵

| 阶段 | 状态 | 已有权威证据 | 尚未满足的附件要求 |
|---|---|---|---|
| DA-0 当前链审计 | `COMPLETE` | `docs/analytics/current_implementation_matrix.md`；`c87f98f` | 该文档是 DA-0 时间点基线，后续状态以本文和实际代码为准。 |
| DA-1 粒度/字段审计 | `COMPLETE` | `docs/analytics/sales_logistics_data_grain_audit.md`；`55a957d`、`25868ab` | 无 Oracle DDL/DML；后续画像必须继续按 exact revision 使用。 |
| DA-2 规范模型 | `PARTIAL` | `8b88036`、`bcdacd6`、`cc7baba`；空粒度 fail-closed 修复 `b73fc82`；SalesOrderItem 候选只读画像 `0a58194`；四实体合同、质量规则与模板 | 四实体合同已建立，SalesOrderItem 已有固定 aggregate observation，但尚未发布 runtime Profile/Binding/Gate；LogisticsShipment、OrderShipmentBridge 也尚无完整发布、逻辑查询和真实行数等价验收。无 allocation 时仍禁止把运单吨数复制到订单/商品。 |
| DA-3 Oracle Connector/权限 | `PARTIAL`（Connector/Execution boundary complete） | `349ca63`、`f4b1cd2`、`89b00c5`；只读事务、固定 Query Catalog、ScopeGrant/Profile/Binding/row/field policy 闭包 | Chat 开启时目前只会 fail closed；尚无 governed primary runner 真实执行。Entity Registry admin/filter 的运行装配仍是 `DenyAllEntityRegistryFields`；已有 P0 销售客户字段目录尚未接入，其他附件字段也未全部获得 exact mapping。 |
| DA-4 指标/维度 | 治理注册 `COMPLETE`；业务可执行性 `PARTIAL` | `7db3dde`；32 metrics、20 dimensions、alias/availability/unit/status/grain closure | `disabled`/`pending_owner_confirmation` 仅完成注册，不等于指标可执行；附件要求的完整分析能力仍未闭环。 |
| DA-5 五层 Primary | `PARTIAL` + `OWNER_GATE` | `21cd3fe` 之后的销售月度首切片提交；exact runtime selection `24748bf`；Chat interlock `3c963b0`、`6980cad`；backend-only V2/V3 API 合同文档 `0714298` | Chat/Container 尚未执行 governed runner；durable persist/emit/completed 等待 DA-5X2；附件要求的销量、均价、Top 客户/产品、同比/环比尚未全部进入 Primary。 |
| DA-6 比较/贡献 | `OWNER_GATE` | DA-6A Proposed ADR `02d6631` | 尚无可运行 PeriodComparison；Top/Bottom、贡献/拖累、ShareChange、新增/流失、PriceVolumeMix、Drilldown 均未实现。接受 DA-6A 也只批准两个完整月份的同指标比较，不代表完整 DA-6 完成。 |
| DA-7 销售物流联动 | `PARTIAL` + `OWNER_GATE` | 物流语义/profile/catalog：`9f22f05`、`ed0bf5a`、`49ce1ef`；安全回归 `b4a4cf3`；DA-7B Proposed ADR `cf9f8b3` | 物流月度吨数尚未接五层；1900 日期未分类；SALE_COUNT 与 tonne 单位未确认，履约率、未履约量和销售配送差异必须保持禁用；无正式分摊规则。 |
| DA-8 报表/图表 | `OWNER_GATE` | ReportSnapshotV3 Proposed ADR `9db801c`；现有 V1/V2 snapshot/render/export 基础 | 尚无三类正式模板、V3 provenance projection、受控 ChartSpec 业务接线和同一治理快照四格式验收；持久化批次还受 `0029` 未落定阻断。 |
| DA-9 统一验收 | `NOT_STARTED` | 仅有既有局部回归模式，不构成 DA-9 | 必须等待 DA-0～DA-8 完成后新增 30～50 条真实问题并统一运行后端、前端、构建、静态检查、四格式、Chromium 和端到端验收。 |

## 已批准且必须保持的 P0 边界

权威口径见 `docs/analytics/sales_logistics_business_semantics_p0.md`。当前实现和后续
验收至少保持：

- `TOTALAMOUNT` 与 `REALTOTALPRICE` 都按订单头 `ORDERID` 去重；后者只能称“实际应付金额”。
- `SALE_COUNT * SALE_PRICE` 仅是明细计算值，不能替代订单头金额。
- 默认销售状态只含 4/5，状态 7 单列；物流实际出库只含 6/7/8 且出库日期非空。
- `SALE_COUNT` 单位未确认前，禁止履约率、未履约量和销售—配送数量差异。
- 销售客户是 `BUYCOMPANYNAME`；物流客户字段不自动等同。
- 订单、明细、运单必须使用源 ID；司机和车辆是子关系，不能放大配送量。
- OrderShipmentBridge 支持 M:N；无分摊规则时不能向多个订单或商品复制吨数。
- `EXPFREIGHT` 只注册为语义/单位未确认的 raw value，不能作为最终物流成本。

## 当前真实数据覆盖门禁

2026-08-24 发布的销售 operational Profile 截止到
`2022-06-06T11:45:43+08:00`，订单头和唯一 `source_order_id` 均为 38,142。附件 DA-9
固定问题以 2025 年为主。因此当前画像不能证明 2025 年销售额、销量、订单数或报表数字；
无观测数据必须返回 limitation/refusal，不能伪装成 0。

DA-9 转绿前必须满足以下之一：

1. 发布覆盖 2025 年的 Owner-approved 销售 DataProfile、SourceBinding 与质量门 exact refs；或
2. Owner 明确修改最终验收年份，并同步冻结问题集与 source snapshot。

## 下一组 Owner 门禁

1. **DA-5X2**：接受 durable effect 的授权到期、取消竞态、最低 360 天保留、`0030`
   等待 `0029`、受控 SSE/outbox 规则。
2. **DA-6A**：接受两个完整自然月、同一已批准指标的比较范围，并固定 Decimal 精度/
   舍入规则。贡献、价量组合等完整 DA-6 仍需各自已批准维度和公式。
3. **DA-7B**：接受通用 ExecutionInput V2 + AgentRunState V4，并为 `1900-01-01`
   选择版本化哨兵、受控窗口或真实日期语义。履约数量类指标仍等待单位/分摊规则。
4. **DA-8**：接受 ReportSnapshotV3 方案、reporting period/creator provenance、持久化/
   retention 和 SSE 兼容策略；数据库迁移必须等待当前 `0029` 正式落定。

接受 Proposed ADR 只授权分批实现与本地验证，不等于 phase gate 通过或真实流量 cutover。

## 最近定向验证证据

- DA-2 空粒度质量门：核心规则 20 passed；Profile 发布、QuerySpec、ExecutionResultV2、
  AnalysisInputV2、运行工件直接消费者 103 passed。
- DA-2 SalesOrderItem 候选画像：新增测试 29 passed；P0 sales catalog、DA-7A logistics
  catalog 与 Oracle logistics profile 干净相关回归 55 passed。
- DA-5 Chat/config/runtime-selection/RoutePlan/Chat compatibility：35 passed；最终新增
  missing-flag 回归后的 gate/config/Chat 聚焦集：12 passed。
- DA-7 M:N、日期质量、物流目录与 disabled/pending 指标门禁：44 passed。
- 相关 Ruff lint、Ruff format 和 `git diff --check` 通过。

按附件要求，DA-0～DA-8 期间不执行全量测试。上述数字不得替代 DA-9 的唯一一次完整
后端、前端、生产构建、导出和端到端验收。
